"""Messages Slack (exemples de la note de cadrage) et filtrage des événements Strava (Redpanda)."""
from datetime import datetime, timedelta, timezone
import json

import pytest

from sportdata.slack.messages import build_message, format_duree, format_km, should_notify
from sportdata.strava.events import make_event, parse_event, to_json


@pytest.mark.parametrize("m, txt", [(10879, "10,9 km"), (10000, "10 km"), (1304, "1,3 km"), (950, "0,9 km")])
def test_format_km(m, txt):
    assert format_km(m) == txt


@pytest.mark.parametrize("s, txt", [(2760, "46 min"), (4617, "1 h 17"), (3600, "1 h"), (59, "1 min")])
def test_format_duree(s, txt):
    assert format_duree(s) == txt


def test_running_message_like_specification():
    msg = build_message("Juliette", "Mendes", "Course à pied", 10800, 2760, None)
    assert msg.startswith("Bravo Juliette Mendes !")
    assert "courir 10,8 km en 46 min" in msg
    assert "🔥" in msg


def test_hiking_message_contains_comment():
    msg = build_message("Laurence", "Morvan", "Randonnée", 10000, 17546,
                        "Randonnée de St Guilhem le désert, je vous la conseille c'est top")
    assert msg.startswith("Magnifique Laurence Morvan !")
    assert "randonnée de 10 km" in msg
    assert '("Randonnée de St Guilhem le désert, je vous la conseille c\'est top")' in msg


def test_sport_without_distance():
    msg = build_message("Arthur", "Pendragon", "Escalade", None, 5400, None)
    assert "Arthur Pendragon" in msg and "1 h 30" in msg and "km" not in msg


@pytest.mark.parametrize("sport", ["Tennis", "Natation", "Football", "Voile", "Triathlon", "Équitation"])
def test_every_sport_has_a_message(sport):
    assert "Ana Lys" in build_message("Ana", "Lys", sport, 5000, 3600, None)


def test_commute_types_have_a_message():
    assert "25 km" in build_message("Ana", "Lys", "Vélo", 25000, 3600, None)
    assert "5 km" in build_message("Ana", "Lys", "Marche", 5000, 3600, None)


def _event(op="c", start=None, trajet=False):
    start = start or datetime.now(timezone.utc)
    evt = make_event({"id_salarie": 1, "sport": "Course à pied", "date_debut": start,
                      "date_fin": start + timedelta(minutes=46), "distance_m": 10800, "commentaire": None,
                      "trajet_domicile_travail": trajet}, op=op, source="live")
    return to_json(evt)


def test_parse_strava_event():
    evt = parse_event(_event())
    assert evt["op"] == "c" and evt["type"] == "Course à pied"
    assert isinstance(evt["date_debut"], datetime) and evt["date_debut"].tzinfo is not None


def test_should_notify_only_recent_creations():
    now = datetime.now(timezone.utc)
    assert should_notify(parse_event(_event("c")), now)
    assert not should_notify(parse_event(_event("u")), now)
    assert not should_notify(parse_event(_event("d")), now)
    assert not should_notify(parse_event(_event("c", now - timedelta(days=30))), now)  # historique
    assert not should_notify(None, now)


def test_commutes_are_not_posted_on_slack():
    # environ 130 trajets par jour : seules les activités sportives sont publiées
    assert not should_notify(parse_event(_event("c", trajet=True)), datetime.now(timezone.utc))


class FakeConn:
    def __init__(self, known=True, already=False):
        self.known, self.already, self.inserted = known, already, []

    def execute(self, sql, params=()):
        self.last = (sql, params)
        if sql.lstrip().startswith("INSERT"):
            self.inserted.append(params)
        return self

    def fetchone(self):
        sql = self.last[0]
        if "notification_slack" in sql:
            return (1,) if self.already else None
        return ("Juliette", "Mendes") if self.known else None

    def commit(self):
        pass


class FakeSlack:
    def __init__(self):
        self.sent = []

    def send(self, text):
        self.sent.append(text)
        return "dry_run"


def test_handle_event_posts_and_records_once():
    from sportdata.slack.notifier import handle_event
    conn, slack = FakeConn(), FakeSlack()
    evt = parse_event(_event())
    assert handle_event(evt, conn, slack) == "dry_run"
    assert slack.sent[0].startswith("Bravo Juliette Mendes !")
    assert conn.inserted[0][0] == evt["id_activite"]
    assert handle_event(evt, FakeConn(already=True), slack) is None      # au plus un message par activité
    assert handle_event(evt, FakeConn(known=False), slack) is None       # salarié inconnu
