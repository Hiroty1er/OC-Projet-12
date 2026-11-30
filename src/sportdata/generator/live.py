"""Injection d'activités « live » (démonstration Slack / streaming).

Chaque activité se termine maintenant et est publiée directement dans Redpanda
(topic strava.activites, comme le ferait le collecteur Strava) : le
slack-notifier la publie sur Slack et Spark l'intègre aux couches bronze/silver.

Usage : python -m sportdata.generator.live --count 3 --interval 5
Mode démo (en continu jusqu'à l'arrêt, une activité toutes les 60 à 180 s) :
        python -m sportdata.generator.live --continu --interval 60 --interval-max 180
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


def run_continuous(employees: list[dict], producer, interval_min: float, interval_max: float,
                   should_stop: Callable[[], bool], rng: random.Random = None,
                   now_fn: Callable[[], datetime] = lambda: datetime.now(TZ), sleep: Callable = time.sleep,
                   on_event: Callable[[dict], None] = None) -> list[dict]:
    """Mode démo : une activité sportive tout de suite, puis une toutes les `interval_min` à
    `interval_max` secondes, jusqu'à `should_stop()` (vérifié chaque seconde pendant l'attente)."""
    rng = rng or random.Random()
    events = []
    while not should_stop():
        evt = inject(employees, 1, producer, rng=rng, now_fn=now_fn, sleep=sleep)[0]
        events.append(evt)
        if on_event:
            on_event(evt)
        remaining = rng.uniform(interval_min, interval_max)
        while remaining > 0 and not should_stop():
            step = min(1.0, remaining)
            sleep(step)
            remaining -= step
    return events


def main() -> None:
    from sportdata.db import connect
    from sportdata.monitoring.runs import PostgresRecorder, track_run
    from sportdata.strava.producer import StravaProducer

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=3)
    parser.add_argument("--interval", type=float, default=3.0, help="secondes entre deux activités")
    parser.add_argument("--continu", action="store_true", help="mode démo : publie jusqu'à l'arrêt du conteneur")
    parser.add_argument("--interval-max", type=float, default=None,
                        help="mode démo : attente aléatoire entre --interval et --interval-max secondes")
    args = parser.parse_args()
    if args.continu:
        _demo(args.interval, args.interval_max or args.interval)
        return
    with track_run(PostgresRecorder(), "generator_live") as ctx:
        with connect("sport_source") as conn:
            employees = load_employees(conn)
        events = inject(employees, args.count, StravaProducer(), args.interval)
        ctx.rows_out = len(events)
        ctx.details = {"id_activite": [e["id_activite"] for e in events]}


def _demo(interval_min: float, interval_max: float) -> None:
    import signal

    from sportdata.db import connect
    from sportdata.monitoring.runs import PostgresRecorder, RunContext
    from sportdata.strava.producer import StravaProducer

    stopping = {"flag": False}

    def stop(*_):
        stopping["flag"] = True
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    with connect("sport_source") as conn:
        employees = load_employees(conn)
    recorder = PostgresRecorder()

    def trace(evt: dict) -> None:
        # un run par activité : visible en direct dans Grafana
        run_id = recorder.start("generator_demo")
        recorder.finish(run_id, "success", RunContext("generator_demo", rows_out=1,
                                                      details={"id_activite": evt["id_activite"]}))

    log.info("mode démo : une activité toutes les %s à %s s (arrêt : docker compose --profile demo stop demo)",
             interval_min, interval_max)
    events = run_continuous(employees, StravaProducer(), interval_min, interval_max,
                            should_stop=lambda: stopping["flag"], on_event=trace)
    log.info("mode démo arrêté : %s activité(s) publiée(s)", len(events))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s - %(message)s")
    main()
