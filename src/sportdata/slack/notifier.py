"""Consommateur Redpanda -> Slack.

Lit le topic strava.activites (alimenté directement par la simulation, l'injection
« live » ou le collecteur de l'API Strava) et publie un message dans Slack pour
chaque nouvelle activité sportive (les trajets domicile-travail ne sont pas publiés). Sans SLACK_WEBHOOK_URL, fonctionne en « dry-run » : le
message est journalisé et tracé dans sport.notification_slack.

Garanties : commit de l'offset Kafka après traitement (au moins une fois) et
contrainte d'unicité en base (au plus un message par activité).
"""
from __future__ import annotations

import logging
import signal
import time
from datetime import datetime, timezone

import requests

from sportdata.slack.messages import build_message, should_notify
from sportdata.strava.events import parse_event
from sportdata.strava.producer import TOPIC

log = logging.getLogger(__name__)


class SlackClient:
    def __init__(self, webhook_url: str | None, retries: int = 3, session: requests.Session | None = None):
        self.webhook_url = (webhook_url or "").strip()
        self.retries = retries
        self.session = session or requests.Session()

    def send(self, text: str) -> str:
        if not self.webhook_url:
            log.info("[dry-run slack] %s", text)
            return "dry_run"
        for attempt in range(1, self.retries + 1):
            try:
                resp = self.session.post(self.webhook_url, json={"text": text}, timeout=10)
                if resp.status_code < 300:
                    return "envoye"
                log.warning("Slack HTTP %s (tentative %s)", resp.status_code, attempt)
            except requests.RequestException as exc:
                log.warning("Slack indisponible (tentative %s) : %s", attempt, exc)
            if attempt < self.retries:
                time.sleep(2 ** attempt)
        return "erreur"


def handle_event(evt: dict, conn, slack: SlackClient, now: datetime | None = None) -> str | None:
    """Traite un événement ; retourne le statut d'envoi ou None si ignoré."""
    now = now or datetime.now(timezone.utc)
    if not should_notify(evt, now):
        return None
    already = conn.execute("SELECT 1 FROM sport.notification_slack WHERE id_activite = %s",
                           (evt["id_activite"],)).fetchone()
    if already:
        return None
    row = conn.execute("SELECT prenom, nom FROM rh.salarie WHERE id_salarie = %s", (evt["id_salarie"],)).fetchone()
    if row is None:
        log.warning("activité %s : salarié %s inconnu", evt["id_activite"], evt["id_salarie"])
        return None
    prenom, nom = row
    duree = int((evt["date_fin"] - evt["date_debut"]).total_seconds())
    text = build_message(prenom, nom, evt["type"], evt.get("distance_m"), duree, evt.get("commentaire"))
    statut = slack.send(text)
    conn.execute(
        "INSERT INTO sport.notification_slack (id_activite, message, statut) VALUES (%s, %s, %s) "
        "ON CONFLICT (id_activite) DO NOTHING", (evt["id_activite"], text, statut))
    conn.commit()
    return statut


def main() -> None:
    import os
    from confluent_kafka import Consumer, KafkaError

    from sportdata.db import connect
    from sportdata.monitoring.runs import PostgresRecorder, RunContext

    running = True

    def stop(*_):
        nonlocal running
        running = False
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    consumer = Consumer({
        "bootstrap.servers": os.environ.get("KAFKA_BOOTSTRAP", "redpanda:9092"),
        "group.id": "slack-notifier",
        "auto.offset.reset": "earliest",
        "enable.auto.commit": False,
    })
    consumer.subscribe([TOPIC])
    slack = SlackClient(os.environ.get("SLACK_WEBHOOK_URL"))
    recorder = PostgresRecorder()
    log.info("slack-notifier démarré (mode %s)", "webhook" if slack.webhook_url else "dry-run")

    with connect("sport_source") as conn:
        stats = {"lus": 0, "envoyes": 0}
        last_report = time.monotonic()
        while running:
            msg = consumer.poll(1.0)
            if msg is not None:
                if msg.error():
                    if msg.error().code() != KafkaError._PARTITION_EOF:
                        log.error("erreur Kafka : %s", msg.error())
                else:
                    stats["lus"] += 1
                    statut = handle_event(parse_event(msg.value()), conn, slack)
                    if statut:
                        stats["envoyes"] += 1
                    consumer.commit(msg, asynchronous=False)
            # Volumétrie remontée au monitoring toutes les minutes (si activité)
            if time.monotonic() - last_report > 60 and stats["lus"]:
                run_id = recorder.start("slack_notifier")
                recorder.finish(run_id, "success",
                                RunContext("slack_notifier", rows_in=stats["lus"], rows_out=stats["envoyes"]))
                stats = {"lus": 0, "envoyes": 0}
                last_report = time.monotonic()
    consumer.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s - %(message)s")
    main()
