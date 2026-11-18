"""Simulation "Strava-like" de 12 mois d'activités (note de cadrage §5 et p.4)."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from sportdata.calendrier import est_jour_ouvre, jours_ouvres
from sportdata.generator.history import (COMMUTE_TYPES, SPORT_PROFILES, commute_period, generate,
                                         generate_activities, period_bounds)
from sportdata.monitoring.runs import RunContext
from sportdata.rh.cleaning import SPORTS

PARIS = ZoneInfo("Europe/Paris")


@pytest.fixture
def activities(employees, reference_date):
    return generate_activities(employees, reference_date, seed=42)


@pytest.fixture
def commuters(employees):
    """Échantillon avec moyens de déplacement : vélo, marche, voiture, vélo en anomalie de distance."""
    extra = {1: ("Vélo/Trottinette/Autres", 8.0, "conforme"), 2: ("Marche/running", 3.0, "conforme"),
             3: ("Véhicule thermique/électrique", None, "non_concerne"), 4: ("Transports en commun", None, "non_concerne"),
             5: ("Vélo/Trottinette/Autres", 48.0, "anomalie"), 6: ("Vélo/Trottinette/Autres", None, "erreur")}
    return [dict(e, moyen_deplacement=extra[e["id_salarie"]][0], distance_km=extra[e["id_salarie"]][1],
                 statut_trajet=extra[e["id_salarie"]][2], nb_jours_cp=25) for e in employees]


@pytest.fixture
def all_acts(commuters, reference_date):
    return generate_activities(commuters, reference_date, seed=42)


def _trajets(acts, emp=None):
    return [a for a in acts if a["trajet_domicile_travail"] and (emp is None or a["id_salarie"] == emp)]


def test_every_sport_of_reference_has_a_profile():
    assert set(SPORTS) <= set(SPORT_PROFILES)


def test_metadata_fields(activities):
    assert activities
    assert set(activities[0]) == {"id_salarie", "sport", "date_debut", "date_fin", "distance_m", "commentaire",
                                  "trajet_domicile_travail"}


def test_period_is_last_12_months(activities, reference_date):
    start, end = period_bounds(reference_date)
    assert end == datetime(2026, 11, 4, tzinfo=PARIS)
    assert start == datetime(2025, 11, 4, tzinfo=PARIS)
    assert all(start <= a["date_debut"] < end for a in activities)


def test_dates_are_coherent(activities):
    for a in activities:
        assert a["date_debut"].tzinfo is not None
        assert a["date_fin"] > a["date_debut"]
        assert a["date_fin"] - a["date_debut"] < timedelta(hours=12)


def test_distance_null_for_sports_without_distance(activities):
    for a in activities:
        if SPORTS[a["sport"]]:
            assert a["distance_m"] is not None and a["distance_m"] > 0
        else:
            assert a["distance_m"] is None


def test_realistic_speeds(all_acts):
    for a in all_acts:
        if a["distance_m"] and not a["trajet_domicile_travail"]:
            hours = (a["date_fin"] - a["date_debut"]).total_seconds() / 3600
            kmh = a["distance_m"] / 1000 / hours
            lo, hi = SPORT_PROFILES[a["sport"]].speed_kmh
            assert lo * 0.99 <= kmh <= hi * 1.01, a


def test_mostly_declared_sport(activities, employees):
    declared = {e["id_salarie"]: e["sport_declare"] for e in employees}
    for emp_id in (1, 2, 3, 5, 6):
        own = [a for a in activities if a["id_salarie"] == emp_id]
        assert own, emp_id
        share = sum(a["sport"] == declared[emp_id] for a in own) / len(own)
        assert share >= 0.7


def test_non_sporty_employees_are_occasional(activities):
    assert sum(a["id_salarie"] == 4 for a in activities) < 15


def test_only_known_employees(activities, employees):
    assert {a["id_salarie"] for a in activities} <= {e["id_salarie"] for e in employees}


def test_reproducible_with_seed(employees, reference_date):
    assert generate_activities(employees, reference_date, seed=7) == generate_activities(employees, reference_date, seed=7)
    assert generate_activities(employees, reference_date, seed=7) != generate_activities(employees, reference_date, seed=8)


def test_some_comments(activities):
    assert any(a["commentaire"] for a in activities)
    assert not all(a["commentaire"] for a in activities)


def test_several_thousand_rows_for_real_population(raw_dir, reference_date):
    import pandas as pd
    from sportdata.rh.cleaning import clean_rh
    df = clean_rh(pd.read_excel(raw_dir / "donnees_rh.xlsx"), pd.read_excel(raw_dir / "donnees_sportives.xlsx"))
    emps = df.astype(object).where(df.notna(), None).to_dict("records")
    acts = [a for a in generate_activities(emps, reference_date, seed=42) if not a["trajet_domicile_travail"]]
    assert len(acts) >= 3000
    counts = {}
    for a in acts:
        counts[a["id_salarie"]] = counts.get(a["id_salarie"], 0) + 1
    eligible = sum(c >= 15 for c in counts.values())
    assert 30 <= eligible <= 95      # une part réaliste des 95 sportifs déclarés


# ------------------------------------------------------- trajets domicile-travail
def test_no_commute_without_declared_sporting_mode(activities):
    assert not _trajets(activities)            # aucun moyen de déplacement connu


def test_commutes_only_for_sporting_modes(all_acts):
    assert {a["id_salarie"] for a in _trajets(all_acts)} == {1, 2, 5, 6}


def test_commute_period_covers_12_complete_months(reference_date):
    start, end = commute_period(reference_date)
    assert start == datetime(2025, 11, 1, tzinfo=PARIS) and end == datetime(2026, 11, 4, tzinfo=PARIS)


def test_commutes_on_working_days_at_most_two_per_day(all_acts, reference_date):
    start, end = commute_period(reference_date)
    per_day = {}
    for a in _trajets(all_acts):
        assert start <= a["date_debut"] < end
        assert est_jour_ouvre(a["date_debut"].date()), a
        key = (a["id_salarie"], a["date_debut"].date())
        per_day[key] = per_day.get(key, 0) + 1
    assert max(per_day.values()) == 2


def test_commute_distance_close_to_validated_distance(all_acts):
    for a in _trajets(all_acts, 1):
        assert 7600 <= a["distance_m"] <= 8400
    for a in _trajets(all_acts, 2):
        assert 2850 <= a["distance_m"] <= 3150


def test_commute_distance_drawn_under_threshold_when_unknown(all_acts):
    assert all(0 < a["distance_m"] <= 25000 for a in _trajets(all_acts, 6))


def test_commute_types_and_speeds(all_acts):
    for a in _trajets(all_acts):
        moyen = "velo" if a["id_salarie"] in (1, 5, 6) else "marche"
        speeds = dict(COMMUTE_TYPES[moyen])
        assert a["sport"] in speeds
        lo, hi = speeds[a["sport"]]
        kmh = a["distance_m"] / 1000 / ((a["date_fin"] - a["date_debut"]).total_seconds() / 3600)
        assert lo * 0.99 <= kmh <= hi * 1.01
        assert a["commentaire"] is None


def _monthly_rates(acts, emp, reference_date):
    from sportdata.calendrier import mois_complets
    days = {a["date_debut"].date() for a in _trajets(acts, emp)}
    return [sum(d in days for d in jours_ouvres(m.year, m.month)) / len(jours_ouvres(m.year, m.month))
            for m in mois_complets(reference_date)]


def test_distance_anomaly_means_rare_sporting_commute(all_acts, reference_date):
    assert max(_monthly_rates(all_acts, 5, reference_date)) < 0.5


def test_paid_leave_reduces_commute_days(all_acts, reference_date):
    from sportdata.calendrier import mois_complets
    workdays = sum(len(jours_ouvres(m.year, m.month)) for m in mois_complets(reference_date))
    for emp in (1, 2, 6):
        assert len({a["date_debut"].date() for a in _trajets(all_acts, emp)}) <= workdays - 25


def test_commutes_reproducible(commuters, reference_date):
    assert _trajets(generate_activities(commuters, reference_date, seed=3)) == \
        _trajets(generate_activities(commuters, reference_date, seed=3))


def test_realistic_mix_of_regular_and_irregular_commuters(raw_dir, reference_date):
    import pandas as pd
    from sportdata.rh.cleaning import MOYENS, clean_rh
    df = clean_rh(pd.read_excel(raw_dir / "donnees_rh.xlsx"), pd.read_excel(raw_dir / "donnees_sportives.xlsx"))
    emps = df.astype(object).where(df.notna(), None).to_dict("records")
    for e in emps:
        e.update(distance_km=None, statut_trajet="conforme")
    acts = generate_activities(emps, reference_date, seed=42)
    sporting = [e["id_salarie"] for e in emps if MOYENS[e["moyen_deplacement"]][0]]
    conformes = [sum(r >= 0.5 for r in _monthly_rates(acts, i, reference_date)) for i in sporting]
    assert sum(c >= 10 for c in conformes) >= 0.5 * len(sporting)     # majorité d'assidus
    assert sum(c <= 6 for c in conformes) >= 5                       # quelques irréguliers / rares
    assert 15000 <= len(_trajets(acts)) <= 40000


# --------------------------------------------------------- publication Redpanda
class FakeProducer:
    def __init__(self, errors=0):
        self.events, self._errors = [], errors

    def send(self, evt):
        self.events.append(evt)

    def flush(self, timeout=120):
        return self._errors

    @property
    def delivered(self):
        return len(self.events) - self._errors


def test_generate_publishes_events_to_redpanda(commuters, monkeypatch):
    monkeypatch.setenv("SIMULATION_REFERENCE_DATE", "2026-11-04")
    ctx, prod = RunContext("generator_history"), FakeProducer()
    n = generate(ctx, producer=prod, existing_fn=lambda: 0, employees_fn=lambda: commuters)
    assert n == len(prod.events) > 300
    assert all(e["source"] == "simulation" and e["op"] == "c" for e in prod.events)
    assert len({e["id_activite"] for e in prod.events}) == n
    assert ctx.details["trajets"] == sum(e["trajet_domicile_travail"] for e in prod.events) > 0
    assert ctx.rows_out == n


def test_generate_does_nothing_if_topic_already_filled(commuters):
    ctx, prod = RunContext("generator_history"), FakeProducer()
    assert generate(ctx, producer=prod, existing_fn=lambda: 12, employees_fn=lambda: commuters) == 0
    assert prod.events == [] and ctx.details["existing"] == 12


def test_generate_fails_on_delivery_errors(commuters):
    with pytest.raises(RuntimeError, match="livr"):
        generate(RunContext("generator_history"), producer=FakeProducer(errors=3), existing_fn=lambda: 0,
                 employees_fn=lambda: commuters)
