"""Contrat des événements Strava publiés directement dans Redpanda (topic strava.activites)."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from sportdata.strava.events import make_event, parse_event, to_json, validate_event
from sportdata.strava.producer import StravaProducer, TOPIC, check_topic

PARIS = ZoneInfo("Europe/Paris")
DEBUT = datetime(2026, 3, 2, 8, 5, tzinfo=PARIS)


def activity(**kw):
    a = {"id_salarie": 12, "sport": "Vélo", "date_debut": DEBUT, "date_fin": DEBUT + timedelta(minutes=30),
         "distance_m": 8200, "commentaire": None, "trajet_domicile_travail": True}
    a.update(kw)
    return a


def test_topic_dedie_a_strava():
    assert TOPIC == "strava.activites"


def test_enveloppe_complete():
    evt = make_event(activity(), source="simulation")
    assert set(evt) == {"op", "id_activite", "id_salarie", "type", "date_debut", "date_fin", "distance_m",
                        "commentaire", "trajet_domicile_travail", "source", "emis_le"}
    assert evt["op"] == "c" and evt["type"] == "Vélo" and evt["trajet_domicile_travail"] is True
    assert evt["date_debut"] == "2026-03-02T08:05:00+01:00"
    assert validate_event(evt) == []


def test_identifiant_deterministe_donc_sans_doublon_si_rejoue():
    a = make_event(activity(), source="simulation", emis_le=DEBUT)
    b = make_event(activity(), source="simulation", emis_le=DEBUT + timedelta(days=1))
    c = make_event(activity(date_debut=DEBUT + timedelta(minutes=1)), source="simulation")
    assert a["id_activite"] == b["id_activite"] != c["id_activite"]


def test_identifiant_externe_conserve():
    assert make_event(activity(id_activite="strava-123"))["id_activite"] == "strava-123"


def test_aller_retour_json():
    evt = make_event(activity(commentaire="Vent de face"))
    back = parse_event(to_json(evt))
    assert back["date_debut"] == DEBUT and back["date_fin"] == DEBUT + timedelta(minutes=30)
    assert back["commentaire"] == "Vent de face" and back["id_activite"] == evt["id_activite"]


def test_parse_event_ignore_les_messages_illisibles():
    assert parse_event(None) is None
    assert parse_event(b"pas du json") is None


@pytest.mark.parametrize("change, attendu", [
    ({"date_fin": DEBUT - timedelta(minutes=1)}, "date de fin"),
    ({"distance_m": -5}, "distance"),
    ({"sport": "Curling"}, "type"),
    ({"id_salarie": None}, "id_salarie"),
    ({"distance_m": None}, "distance"),                              # trajet sans distance
    ({"sport": "Escalade", "trajet_domicile_travail": False, "distance_m": 300}, "distance"),
])
def test_contrat_refuse_les_evenements_incoherents(change, attendu):
    issues = validate_event(make_event(activity(**change)))
    assert any(attendu in i for i in issues), issues


def test_sport_sans_distance_valide():
    evt = make_event(activity(sport="Escalade", distance_m=None, trajet_domicile_travail=False))
    assert validate_event(evt) == []


class FakeKafka:
    def __init__(self, fail_ids=()):
        self.messages, self.fail_ids, self._pending = [], set(fail_ids), []

    def produce(self, topic, key, value, on_delivery):
        self.messages.append((topic, key, value))
        self._pending.append((on_delivery, value))

    def poll(self, timeout=0):
        pending, self._pending = self._pending, []
        for cb, value in pending:
            err = "KafkaError" if parse_event(value)["id_salarie"] in self.fail_ids else None
            cb(err, None)
        return 0

    def flush(self, timeout=None):
        self.poll()
        return 0


def test_producteur_cle_par_salarie_et_compte_les_erreurs():
    kafka = FakeKafka(fail_ids={13})
    prod = StravaProducer(producer=kafka)
    prod.send(make_event(activity()))
    prod.send(make_event(activity(id_salarie=13)))
    assert prod.flush() == 1
    assert prod.sent == 2 and prod.delivered == 1
    assert [m[:2] for m in kafka.messages] == [(TOPIC, "12"), (TOPIC, "13")]


def test_producteur_refuse_un_evenement_hors_contrat():
    prod = StravaProducer(producer=FakeKafka())
    with pytest.raises(ValueError, match="contrat"):
        prod.send(make_event(activity(distance_m=-1)))
    assert prod.sent == 0


def test_check_topic():
    assert check_topic({TOPIC}, "-1") == []
    assert any("absent" in i for i in check_topic(set(), None))
    assert any("rétention" in i for i in check_topic({TOPIC}, "604800000"))


def test_topic_must_be_written_to_disk_before_acknowledgement():
    # le topic est le journal de référence des activités : un acquittement sans écriture disque
    # (write.caching, actif par défaut en mode dev-container) perdrait des activités lors d'un crash
    assert check_topic({TOPIC}, "-1", "false") == []
    assert any("write.caching" in i for i in check_topic({TOPIC}, "-1", "true"))


class FakeAdmin:
    def __init__(self, exists):
        self.exists, self.created, self.altered = exists, None, None

    def list_topics(self, timeout=None):
        class Meta:
            topics = {TOPIC: object()} if self.exists else {}
        return Meta()

    def create_topics(self, topics):
        self.created = topics[0]
        return {}

    def incremental_alter_configs(self, resources):
        self.altered = resources[0]

        class Done:
            def result(self):
                return None
        return {resources[0]: Done()}


def test_new_topic_is_created_durable_and_existing_topic_is_fixed():
    from sportdata.strava.producer import DURABLE_CONFIG, ensure_topic
    assert DURABLE_CONFIG == {"retention.ms": "-1", "write.caching": "false"}
    admin = FakeAdmin(exists=False)
    assert ensure_topic(admin) is True and admin.created.config == DURABLE_CONFIG
    admin = FakeAdmin(exists=True)
    assert ensure_topic(admin) is False
    assert {e.name: e.value for e in admin.altered.incremental_configs} == DURABLE_CONFIG
