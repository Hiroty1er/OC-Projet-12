"""Injection « live » : activités publiées directement dans Redpanda (démonstration Slack / streaming)."""
import random
from datetime import datetime
from zoneinfo import ZoneInfo

from sportdata.generator.live import inject, live_activity
from sportdata.strava.events import validate_event

NOW = datetime(2026, 11, 14, 18, 30, tzinfo=ZoneInfo("Europe/Paris"))
EMPLOYEES = [{"id_salarie": 1, "sport_declare": "Course à pied"}, {"id_salarie": 3, "sport_declare": "Escalade"}]


def test_live_activity_ends_now_and_is_not_a_commute():
    a = live_activity(random.Random(1), EMPLOYEES[0], NOW)
    assert a["date_fin"] == NOW and a["date_debut"] < NOW
    assert a["trajet_domicile_travail"] is False and a["distance_m"] > 0


class Prod:
    def __init__(self):
        self.events = []

    def send(self, evt):
        self.events.append(evt)

    def flush(self, timeout=120):
        return 0


def test_inject_publishes_valid_live_events():
    prod = Prod()
    events = inject(EMPLOYEES, count=3, producer=prod, rng=random.Random(2), now_fn=lambda: NOW, sleep=lambda s: None)
    assert len(events) == len(prod.events) == 3
    assert all(e["source"] == "live" and validate_event(e) == [] for e in prod.events)
    assert len({e["id_activite"] for e in prod.events}) == 3


def test_run_continuous_publishes_until_stopped_with_bounded_pauses():
    from sportdata.generator.live import run_continuous
    prod, pauses, clock = Prod(), [], {"t": 0.0}

    def sleep(s):
        pauses.append(s)
        clock["t"] += s

    stop_after = 3
    events = run_continuous(EMPLOYEES, prod, interval_min=60, interval_max=180, should_stop=lambda: len(prod.events) >= stop_after,
                            rng=random.Random(4), now_fn=lambda: NOW, sleep=sleep)
    assert len(events) == len(prod.events) == stop_after
    assert all(e["source"] == "live" and validate_event(e) == [] for e in events)
    assert not any(e["trajet_domicile_travail"] for e in events)
    # la première activité part tout de suite, puis attente fractionnée (1 s) entre 60 et 180 s
    assert all(p <= 1.0 for p in pauses)
    assert 60 * (stop_after - 1) <= sum(pauses) <= 180 * (stop_after - 1)


def test_run_continuous_stops_quickly_during_a_pause():
    from sportdata.generator.live import run_continuous
    prod, pauses = Prod(), []
    flag = {"stop": False}

    def sleep(s):
        pauses.append(s)
        if len(pauses) == 5:
            flag["stop"] = True

    events = run_continuous(EMPLOYEES, prod, interval_min=60, interval_max=180, should_stop=lambda: flag["stop"],
                            rng=random.Random(5), now_fn=lambda: NOW, sleep=sleep)
    assert len(events) == 1 and len(pauses) == 5


def test_run_continuous_calls_hook_for_each_activity():
    from sportdata.generator.live import run_continuous
    seen = []
    run_continuous(EMPLOYEES, Prod(), interval_min=1, interval_max=1, should_stop=lambda: len(seen) >= 2,
                   rng=random.Random(6), now_fn=lambda: NOW, sleep=lambda s: None, on_event=seen.append)
    assert len(seen) == 2
