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
