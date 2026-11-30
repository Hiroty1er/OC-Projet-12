"""Publication des activités Strava dans Redpanda (sans base SQL intermédiaire).

Topic strava.activites : clé = id_salarie (ordre conservé par salarié),
rétention illimitée (le topic est le journal de référence des activités, rejouable
vers bronze / silver). Producteur idempotent ; chaque événement est contrôlé
(contrat) avant envoi et les erreurs de livraison sont comptées.
"""
from __future__ import annotations

import logging
import os
from typing import List, Optional

from sportdata.strava.events import to_json, validate_event

log = logging.getLogger(__name__)
TOPIC = "strava.activites"
PARTITIONS = 3
RETENTION = "-1"   # illimitée
# configuration durable du topic : rétention illimitée et écriture sur disque AVANT l'acquittement
# (Redpanda en mode dev-container active write_caching_default : un crash perdrait des activités)
DURABLE_CONFIG = {"retention.ms": RETENTION, "write.caching": "false"}


def _bootstrap() -> str:
    return os.environ.get("KAFKA_BOOTSTRAP", "redpanda:9092")


class StravaProducer:
    def __init__(self, producer=None, topic: str = TOPIC):
        if producer is None:
            from confluent_kafka import Producer
            producer = Producer({"bootstrap.servers": _bootstrap(), "enable.idempotence": True,
                                 "linger.ms": 50, "compression.type": "zstd"})
        self._p, self.topic = producer, topic
        self.sent = self.delivered = self.errors = 0

    def _on_delivery(self, err, _msg) -> None:
        if err:
            self.errors += 1
            log.error("livraison Redpanda en échec : %s", err)
        else:
            self.delivered += 1

    def send(self, evt: dict) -> None:
        issues = validate_event(evt)
        if issues:
            raise ValueError(f"événement hors contrat ({evt.get('id_activite')}) : {' ; '.join(issues)}")
        value = to_json(evt)
        while True:
            try:
                self._p.produce(self.topic, key=str(evt["id_salarie"]), value=value, on_delivery=self._on_delivery)
                break
            except BufferError:          # file d'attente locale pleine : on laisse partir les messages
                self._p.poll(1)
        self._p.poll(0)
        self.sent += 1

    def flush(self, timeout: float = 120) -> int:
        """Attend la livraison de tous les messages ; renvoie le nombre d'erreurs (non livrés compris)."""
        remaining = self._p.flush(timeout)
        return self.errors + (remaining or 0)


# ------------------------------------------------------------------ topic
def _admin():
    from confluent_kafka.admin import AdminClient
    return AdminClient({"bootstrap.servers": _bootstrap()})


def ensure_topic(admin=None) -> bool:
    """Crée le topic s'il n'existe pas (renvoie True) ; sinon lui réapplique la configuration durable."""
    from confluent_kafka.admin import AlterConfigOpType, ConfigEntry, ConfigResource, NewTopic
    admin = admin or _admin()
    if TOPIC in admin.list_topics(timeout=10).topics:
        entries = [ConfigEntry(k, v, incremental_operation=AlterConfigOpType.SET) for k, v in DURABLE_CONFIG.items()]
        res = ConfigResource(ConfigResource.Type.TOPIC, TOPIC, incremental_configs=entries)
        for fut in admin.incremental_alter_configs([res]).values():
            fut.result()
        return False
    for fut in admin.create_topics([NewTopic(TOPIC, num_partitions=PARTITIONS, replication_factor=1,
                                             config=dict(DURABLE_CONFIG))]).values():
        fut.result()
    log.info("topic %s créé (rétention illimitée, écriture disque avant acquittement)", TOPIC)
    return True


def topic_config(name: str, admin=None) -> Optional[str]:
    from confluent_kafka.admin import ConfigResource
    admin = admin or _admin()
    res = ConfigResource(ConfigResource.Type.TOPIC, TOPIC)
    configs = list(admin.describe_configs([res]).values())[0].result()
    entry = configs.get(name)
    return None if entry is None else str(entry.value)


def topic_retention(admin=None) -> Optional[str]:
    return topic_config("retention.ms", admin)


def topic_message_count() -> int:
    """Nombre de messages présents dans le topic (somme des écarts de watermarks)."""
    from confluent_kafka import Consumer, TopicPartition
    consumer = Consumer({"bootstrap.servers": _bootstrap(), "group.id": "sportdata-init-count",
                         "enable.auto.commit": False})
    try:
        meta = consumer.list_topics(TOPIC, timeout=10).topics.get(TOPIC)
        if meta is None or meta.error is not None:
            return 0
        total = 0
        for pid in meta.partitions:
            low, high = consumer.get_watermark_offsets(TopicPartition(TOPIC, pid), timeout=10)
            total += max(0, high - low)
        return total
    finally:
        consumer.close()


def check_topic(topics: set, retention: Optional[str], write_caching: Optional[str] = "false") -> List[str]:
    if TOPIC not in topics:
        return [f"topic {TOPIC} absent de Redpanda"]
    issues = []
    if retention != RETENTION:
        issues.append(f"rétention du topic {TOPIC} = {retention} ms au lieu d'illimitée (-1) : "
                      "l'historique des activités serait perdu")
    if write_caching != "false":
        issues.append(f"write.caching = {write_caching} sur le topic {TOPIC} : des activités acquittées mais pas "
                      "encore écrites sur disque seraient perdues en cas d'arrêt brutal")
    return issues
