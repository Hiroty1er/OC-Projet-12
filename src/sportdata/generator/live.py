"""Injection d'activités « live » (démonstration Slack / streaming).

Chaque activité se termine maintenant et est publiée directement dans Redpanda
(topic strava.activites, comme le ferait le collecteur Strava) : le
slack-notifier la publie sur Slack et Spark l'intègre aux couches bronze/silver.

Usage : python -m sportdata.generator.live --count 3 --interval 5
"""
from __future__ import annotations

import argparse
import logging
import random
import time
import uuid
from datetime import datetime, timedelta
from typing import Callable

from sportdata.config import TZ
from sportdata.generator.history import SPORT_PROFILES, load_employees
from sportdata.rh.cleaning import SPORTS

log = logging.getLogger(__name__)


def live_activity(rng: random.Random, employee: dict, now: datetime) -> dict:
    sport = employee["sport_declare"] or rng.choice(("Course à pied", "Randonnée"))
    p = SPORT_PROFILES[sport]
    if SPORTS[sport]:
        distance_m = int(rng.uniform(*p.distance_km) * 1000)
        seconds = int(distance_m / 1000 / rng.uniform(*p.speed_kmh) * 3600)
    else:
        distance_m, seconds = None, int(rng.uniform(*p.duration_min) * 60)
    comment = rng.choice(p.comments) if p.comments and rng.random() < 0.4 else None
    return {"id_activite": str(uuid.uuid4()), "id_salarie": employee["id_salarie"], "sport": sport,
            "date_debut": now - timedelta(seconds=seconds), "date_fin": now, "distance_m": distance_m,
            "commentaire": comment, "trajet_domicile_travail": False}


def inject(employees: list[dict], count: int, producer, interval: float = 3.0, rng: random.Random = None,
           now_fn: Callable[[], datetime] = lambda: datetime.now(TZ), sleep: Callable = time.sleep) -> list[dict]:
    """Publie `count` activités de salariés sportifs, une par une (livraison attendue à chaque fois)."""
    from sportdata.strava.events import make_event
    rng = rng or random.Random()
    sporty = [e for e in employees if e["sport_declare"]]
    events = []
    for i in range(count):
        act = live_activity(rng, rng.choice(sporty), now_fn())
        evt = make_event(act, source="live", emis_le=act["date_fin"])
        producer.send(evt)
        if producer.flush():
            raise RuntimeError(f"activité {evt['id_activite']} non livrée à Redpanda")
        events.append(evt)
        log.info("activité %s publiée : salarié %s, %s", evt["id_activite"], evt["id_salarie"], evt["type"])
        if i < count - 1:
            sleep(interval)
    return events


def main() -> None:
    from sportdata.db import connect
    from sportdata.monitoring.runs import PostgresRecorder, track_run
    from sportdata.strava.producer import StravaProducer

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=3)
    parser.add_argument("--interval", type=float, default=3.0, help="secondes entre deux activités")
    args = parser.parse_args()
    with track_run(PostgresRecorder(), "generator_live") as ctx:
        with connect("sport_source") as conn:
            employees = load_employees(conn)
        events = inject(employees, args.count, StravaProducer(), args.interval)
        ctx.rows_out = len(events)
        ctx.details = {"id_activite": [e["id_activite"] for e in events]}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s - %(message)s")
    main()
