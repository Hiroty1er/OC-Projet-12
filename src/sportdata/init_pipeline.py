"""Initialisation (idempotente) puis synchronisation nocturne – conteneur unique sportdata-init.

1. Initialisation, au démarrage :

    migrations SQL     (avant le cycle : elles mettent à jour le schéma de monitoring)
                       -> test_migrations    (objets attendus présents)
    rh_loader          -> test_rh            (Soda quality/checks/rh.yml)
                       -> test_referentiels  (Parquet MinIO complets, sans données personnelles)
    strava_topic       -> test_strava_topic  (topic strava.activites présent, rétention illimitée)
    generator_history  -> test_activites     (historique Strava publié et conforme au contrat)
    metabase_provision -> test_metabase      (tableau de bord complet, source en lecture seule)

   Le cycle s'arrête au premier échec. En cas de succès, le fichier INIT_MARKER
   est écrit : le conteneur devient « healthy » et les services qui en dépendent
   (Spark, notifier Slack) démarrent.

2. Puis le conteneur reste actif et synchronise chaque jour à SYNC_TIME (04:00,
   Europe/Paris) les fichiers Excel RH / Sport modifiés par le service RH :

    rh_loader -> test_rh -> test_referentiels      (ajout seul, sans doublon)

   Un échec nocturne n'arrête rien : la base garde son dernier état valide, le test
   en échec est alerté dans Grafana et la synchronisation est retentée la nuit
   suivante. Si l'initialisation avait échoué, c'est elle qui est retentée.

Relances manuelles : « docker compose run --rm init --sync » (synchronisation
immédiate) ou « --once » (initialisation complète, puis sortie).

Chaque étape et ses logs sont visibles dans Grafana (monitoring.pipeline_run /
run_log) ; les logs des migrations sont dans « docker compose logs init ».
"""
from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from datetime import time as dtime
from pathlib import Path
from typing import Callable, Iterable, List, Optional, Tuple

from sportdata.config import TZ
from sportdata.pipeline import Step, assert_no_issues

log = logging.getLogger("sportdata.init")
PERSONAL_COLUMNS = ("adresse_domicile", "date_naissance")
MIGRATIONS_DIR = Path(os.environ.get("MIGRATIONS_DIR", "/app/migrations"))
MIGRATION_DATABASES = ("sport_source", "dwh")
# objet attendu -> (base, requête renvoyant true s'il existe)
REQUIRED_OBJECTS = {
    "monitoring.run_log": ("dwh", "SELECT to_regclass('monitoring.run_log') IS NOT NULL"),
    "monitoring.pipeline_run.id_cycle": ("dwh", "SELECT EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid = "
                                                "'monitoring.pipeline_run'::regclass AND attname = 'id_cycle' "
                                                "AND NOT attisdropped)"),
    "monitoring.dq_result.id_run": ("dwh", "SELECT EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid = "
                                           "'monitoring.dq_result'::regclass AND attname = 'id_run' "
                                           "AND NOT attisdropped)"),
    "rh.salarie_historique": ("sport_source", "SELECT to_regclass('rh.salarie_historique') IS NOT NULL"),
    "gold.trajet_mensuel": ("dwh", "SELECT to_regclass('gold.trajet_mensuel') IS NOT NULL"),
}


# ------------------------------------------------------------------- migrations
def migration_files(root: Path = MIGRATIONS_DIR) -> List[Tuple[str, Path]]:
    """Fichiers NNN_description.sql de chaque base, dans l'ordre d'application."""
    return [(db, f) for db in MIGRATION_DATABASES for f in sorted((root / db).glob("*.sql"))]


def _admin_connect(dbname: str):
    from sportdata.db import connect
    return connect(dbname, user=os.environ["POSTGRES_USER"], password_var="POSTGRES_PASSWORD", autocommit=True)


def apply_migrations(root: Path = MIGRATIONS_DIR, connect_fn: Optional[Callable] = None) -> None:
    """Applique les migrations idempotentes (compte administrateur) : une base existante est
    mise à jour sans perte de données. Exécuté avant le cycle, car le schéma de monitoring
    utilisé pour tracer les étapes peut lui-même dépendre de ces migrations."""
    connect_fn = connect_fn or _admin_connect
    for db, f in migration_files(root):
        log.info("migration %s : %s", db, f.name)
        with connect_fn(db) as conn:
            conn.execute(f.read_text(encoding="utf-8"))
    log.info("migrations appliquées")


def check_migrations(present: Iterable[str]) -> List[str]:
    present = set(present)
    return [f"objet absent après migration : {name}" for name in REQUIRED_OBJECTS if name not in present]


def test_migrations(ctx) -> None:
    from sportdata.db import connect
    present = set()
    for name, (db, sql) in REQUIRED_OBJECTS.items():
        with connect(db) as conn:
            if conn.execute(sql).fetchone()[0]:
                present.add(name)
    ctx.rows_out = len(present)
    assert_no_issues(check_migrations(present), "migrations SQL")


# ------------------------------------------------------------------- contrôles
def check_referentiels(salaries, sports, nb_salaries_source: int, nb_sports_source: int) -> List[str]:
    """Référentiels publiés sur MinIO : complets, sans doublon, salaires valides, sans données personnelles."""
    issues = []
    if len(salaries) != nb_salaries_source:
        issues.append(f"{len(salaries)} salariés dans le référentiel, {nb_salaries_source} en source")
    duplicates = int(salaries["id_salarie"].duplicated().sum())
    if duplicates:
        issues.append(f"{duplicates} doublon(s) d'id_salarie dans le référentiel")
    bad_salary = int((salaries["salaire_brut"].isna() | (salaries["salaire_brut"] <= 0)).sum())
    if bad_salary:
        issues.append(f"{bad_salary} salaire(s) brut(s) nul(s) ou manquant(s)")
    personal = [c for c in PERSONAL_COLUMNS if c in salaries.columns]
    if personal:
        issues.append(f"données personnelles présentes dans le référentiel : {', '.join(personal)}")
    if len(sports) != nb_sports_source:
        issues.append(f"{len(sports)} sports dans le référentiel, {nb_sports_source} en source")
    return issues


def check_activites(nb_messages: int, nb_produits: int, contract_issues: List[str], api_mode: bool) -> List[str]:
    """Historique Strava : messages présents dans le topic (au moins ceux publiés à cette exécution)
    et échantillon conforme au contrat des événements."""
    issues = []
    if nb_messages == 0 and not api_mode:
        issues.append("topic strava.activites vide : aucun historique d'activités")
    if nb_messages < nb_produits:
        issues.append(f"{nb_messages} messages dans le topic, {nb_produits} publiés")
    issues += [f"événement hors contrat – {i}" for i in contract_issues[:10]]
    return issues


# ------------------------------------------------------------ opérations réelles
def api_mode() -> bool:
    """Mode API Strava réelle : un client Strava est configuré dans le .env."""
    return bool(os.environ.get("STRAVA_CLIENT_ID", "").strip())


def setup_topic(ctx) -> None:
    """Étape strava_topic : topic des activités Strava (3 partitions, rétention illimitée)."""
    from sportdata.strava.producer import TOPIC, ensure_topic
    ctx.details = {"topic": TOPIC, "cree": ensure_topic()}


def test_topic(ctx) -> None:
    from sportdata.strava.producer import _admin, check_topic, topic_retention
    topics = set(_admin().list_topics(timeout=10).topics)
    retention = topic_retention() if "strava.activites" in topics else None
    ctx.details = {"retention_ms": retention}
    assert_no_issues(check_topic(topics, retention), "topic Strava")


_GENERATION: dict = {}      # transmis de generator_history à test_activites


def _generate_history(ctx) -> None:
    from sportdata.generator import history
    _GENERATION.clear()
    if api_mode():
        ctx.details = {"ignoree": "source API Strava (STRAVA_CLIENT_ID renseigné)"}
        log.info("mode API Strava : pas d'historique simulé")
        return
    _GENERATION["produits"] = history.generate(ctx)


def sample_contract_issues(max_messages: int = 500, timeout_s: float = 20) -> List[str]:
    """Relit le début du topic (sans valider d'offset) et contrôle le contrat des événements."""
    from confluent_kafka import Consumer
    from sportdata.strava.events import parse_event, validate_event
    from sportdata.strava.producer import TOPIC, _bootstrap
    consumer = Consumer({"bootstrap.servers": _bootstrap(), "group.id": f"sportdata-init-check-{os.getpid()}",
                         "auto.offset.reset": "earliest", "enable.auto.commit": False})
    issues, read = [], 0
    try:
        consumer.subscribe([TOPIC])
        deadline = time.monotonic() + timeout_s
        while read < max_messages and time.monotonic() < deadline:
            msg = consumer.poll(1.0)
            if msg is None or msg.error():
                continue
            read += 1
            evt = parse_event(msg.value())
            if evt is None:
                issues.append(f"message illisible à l'offset {msg.offset()}")
                continue
            issues += [f"{evt.get('id_activite')} : {i}" for i in validate_event(evt)]
    finally:
        consumer.close()
    return issues


def test_activites(ctx) -> None:
    from sportdata.strava.producer import topic_message_count
    nb = topic_message_count()
    produits = int(_GENERATION.get("produits") or 0)
    contract = sample_contract_issues() if nb else []
    ctx.rows_in, ctx.rows_out = produits, nb
    ctx.details = {"messages_topic": nb, "publies": produits, "hors_contrat": len(contract)}
    assert_no_issues(check_activites(nb, produits, contract, api_mode()), "activités Strava (Redpanda)")


def test_referentiels(ctx) -> None:
    from sportdata.db import connect
    from sportdata.storage import get_parquet
    salaries = get_parquet("referentiels", "entreprise/salaries.parquet")
    sports = get_parquet("referentiels", "sportif/sports.parquet")
    with connect("sport_source") as conn:
        nb_sal = conn.execute("SELECT count(*) FROM rh.salarie").fetchone()[0]
        nb_sports = conn.execute("SELECT count(*) FROM ref.sport").fetchone()[0]
    ctx.rows_in, ctx.rows_out = len(salaries), len(sports)
    assert_no_issues(check_referentiels(salaries, sports, nb_sal, nb_sports), "référentiels MinIO")


# --------------------------------------------------------------------- Metabase
def check_metabase(dashboard: dict, database: dict, expected_cards: int) -> List[str]:
    """Tableau de bord complet ; source = schéma gold de dwh, lue avec le rôle bi_reader (lecture seule)."""
    issues = []
    nb = len(dashboard.get("dashcards") or [])
    if nb != expected_cards:
        issues.append(f"{nb} cartes sur le tableau de bord, {expected_cards} attendues")
    details = database.get("details") or {}
    if details.get("dbname") != "dwh":
        issues.append(f"source Metabase sur la base {details.get('dbname')} au lieu de dwh")
    if details.get("user") != "bi_reader":
        issues.append(f"source Metabase connectée avec {details.get('user')} au lieu de bi_reader (lecture seule)")
    if details.get("schema-filters-patterns") != "gold":
        issues.append("source Metabase non restreinte au schéma gold")
    return issues


def _provision_metabase(ctx) -> None:
    from sportdata.bi import metabase_provision
    export = metabase_provision.main()
    ctx.rows_out = len(export["cards"])
    ctx.details = {"url": export["url"]}


def test_metabase(ctx) -> None:
    """Relit dans Metabase (API) le tableau de bord et la source déclarés par metabase_provision."""
    from sportdata.bi.metabase_provision import CARDS, DASHBOARD, DB_NAME, Metabase, _items
    mb = Metabase(os.environ.get("METABASE_URL", "http://metabase:3000"))
    mb.login(os.environ["METABASE_ADMIN_EMAIL"], os.environ["METABASE_ADMIN_PASSWORD"])
    dash_ids = [d["id"] for d in _items(mb.call("GET", "/dashboard"))
                if d.get("name") == DASHBOARD and not d.get("archived")]
    db_ids = [d["id"] for d in _items(mb.call("GET", "/database")) if d.get("name") == DB_NAME]
    if not dash_ids or not db_ids:
        assert_no_issues([f"tableau de bord « {DASHBOARD} » ou source « {DB_NAME} » absent de Metabase"],
                         "tableau de bord Metabase")
    dashboard = mb.call("GET", f"/dashboard/{max(dash_ids)}")
    database = mb.call("GET", f"/database/{db_ids[0]}")
    ctx.rows_out = len(dashboard.get("dashcards") or [])
    assert_no_issues(check_metabase(dashboard, database, len(CARDS)), "tableau de bord Metabase")


def _load_rh(ctx) -> None:
    from sportdata.rh import loader
    loader.load(ctx)


def _soda(dataset: str, name: str) -> Callable:
    def run(ctx) -> None:
        from sportdata.quality.runner import quality_step
        quality_step(name, dataset).fn(ctx)
    return run


@dataclass
class InitOps:
    test_migrations: Callable = test_migrations
    load_rh: Callable = _load_rh
    test_rh: Callable = _soda("rh", "test_rh")
    test_referentiels: Callable = test_referentiels
    setup_topic: Callable = setup_topic
    test_topic: Callable = test_topic
    generate_history: Callable = _generate_history
    test_activites: Callable = test_activites
    provision_metabase: Callable = _provision_metabase
    test_metabase: Callable = test_metabase


def build_steps(ops: InitOps = None) -> List[Step]:
    ops = ops or InitOps()
    return [
        Step("test_migrations", ops.test_migrations),
        Step("rh_loader", ops.load_rh),
        Step("test_rh", ops.test_rh),
        Step("test_referentiels", ops.test_referentiels),
        Step("strava_topic", ops.setup_topic),
        Step("test_strava_topic", ops.test_topic),
        Step("generator_history", ops.generate_history),
        Step("test_activites", ops.test_activites),
        Step("metabase_provision", ops.provision_metabase),
        Step("test_metabase", ops.test_metabase),
    ]


def build_sync_steps(ops: InitOps = None) -> List[Step]:
    """Synchronisation nocturne des fichiers RH / Sport (ajout seul, sans doublon)."""
    ops = ops or InitOps()
    return [
        Step("rh_loader", ops.load_rh),
        Step("test_rh", ops.test_rh),
        Step("test_referentiels", ops.test_referentiels),
    ]


def _marker() -> Path:
    return Path(os.environ.get("INIT_MARKER", "/tmp/sportdata-init.ok"))


def _recorder(recorder):
    if recorder is None:
        from sportdata.monitoring.runs import PostgresRecorder
        recorder = PostgresRecorder()
    return recorder


def main(migrate: Callable = apply_migrations, recorder=None, ops: InitOps = None) -> int:
    """Initialisation complète (migrations puis cycle) ; écrit / retire le marqueur de santé."""
    from sportdata.pipeline import run_cycle
    marker = _marker()
    marker.unlink(missing_ok=True)
    try:
        migrate()
    except Exception:  # noqa: BLE001
        log.exception("migrations SQL en échec : initialisation interrompue")
        return 1
    finally:
        # le mot de passe administrateur ne sert qu'aux migrations : les étapes suivantes
        # (appels externes, Kafka, Metabase…) n'y ont plus accès
        os.environ.pop("POSTGRES_PASSWORD", None)
    result = run_cycle(_recorder(recorder), build_steps(ops))
    if result.ok:
        marker.write_text(datetime.now(TZ).isoformat())
        log.info("initialisation terminée : toutes les étapes et tous les tests sont conformes")
        return 0
    log.error("initialisation interrompue à l'étape %s : %s", result.failed_step, result.error)
    return 1


def sync_once(recorder=None, ops: InitOps = None) -> int:
    """Synchronisation des fichiers RH / Sport (cycle étape -> test)."""
    from sportdata.pipeline import run_cycle
    os.environ.pop("POSTGRES_PASSWORD", None)
    result = run_cycle(_recorder(recorder), build_sync_steps(ops))
    if result.ok:
        log.info("synchronisation RH / Sport terminée : fichiers pris en compte")
        return 0
    log.error("synchronisation RH / Sport en échec à l'étape %s : %s (la base garde son dernier état valide)",
              result.failed_step, result.error)
    return 1


# ------------------------------------------------------------------ démon nocturne
def next_run(now: datetime, sync_time: str) -> datetime:
    """Prochaine occurrence (strictement après `now`) de l'heure locale HH:MM (Europe/Paris)."""
    hour, minute = (int(x) for x in sync_time.strip().split(":"))
    at = dtime(hour, minute)            # ValueError si l'heure est invalide
    local = now.astimezone(TZ)
    candidate = datetime.combine(local.date(), at, tzinfo=TZ)
    if candidate <= local:
        candidate = datetime.combine(local.date() + timedelta(days=1), at, tzinfo=TZ)
    return candidate


def run_daemon(sync_time: str, init_ok: bool, run_init: Callable[[], bool], run_sync: Callable[[], bool],
               now_fn: Callable[[], datetime] = lambda: datetime.now(TZ), sleep_fn: Callable = time.sleep,
               should_stop: Callable[[], bool] = lambda: False, max_sleep_s: float = 60) -> None:
    """Attend SYNC_TIME chaque jour puis synchronise (ou retente l'initialisation si elle avait échoué).
    Un échec n'arrête pas le démon ; l'attente est découpée pour s'arrêter vite sur SIGTERM."""
    while not should_stop():
        target = next_run(now_fn(), sync_time)
        log.info("prochaine %s : %s", "synchronisation RH / Sport" if init_ok else "tentative d'initialisation",
                 target.isoformat())
        while not should_stop():
            remaining = (target - now_fn()).total_seconds()
            if remaining <= 0:
                break
            sleep_fn(min(remaining, max_sleep_s))
        if should_stop():
            return
        if init_ok:
            run_sync()
        else:
            init_ok = run_init()


def cli(argv: Optional[List[str]] = None, recorder=None, ops: InitOps = None,
        migrate: Callable = apply_migrations) -> int:
    parser = argparse.ArgumentParser(description="Initialisation et synchronisation nocturne de la plateforme")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true", help="initialisation complète puis sortie")
    mode.add_argument("--sync", action="store_true", help="synchronisation RH / Sport immédiate puis sortie")
    args = parser.parse_args(argv)
    if args.sync:
        return sync_once(recorder, ops)

    # Le mot de passe administrateur est retiré de l'environnement dès la fin des migrations ;
    # il n'est gardé (hors environnement) que si elles ont échoué, pour les retenter la nuit suivante.
    admin_password = os.environ.get("POSTGRES_PASSWORD")
    migrated = []

    def migrate_once() -> None:
        if migrated:
            return
        if admin_password is not None:
            os.environ["POSTGRES_PASSWORD"] = admin_password
        migrate()
        migrated.append(True)

    code = main(migrate=migrate_once, recorder=recorder, ops=ops)
    if args.once:
        return code
    if migrated:
        admin_password = None

    stopping = []
    signal.signal(signal.SIGTERM, lambda *_: stopping.append(1))
    signal.signal(signal.SIGINT, lambda *_: stopping.append(1))
    run_daemon(os.environ.get("SYNC_TIME", "04:00"), init_ok=code == 0,
               run_init=lambda: main(migrate=migrate_once, recorder=recorder, ops=ops) == 0,
               run_sync=lambda: sync_once(recorder, ops) == 0, should_stop=lambda: bool(stopping))
    log.info("arrêt demandé : fin du démon de synchronisation")
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s - %(message)s")
    sys.exit(cli())
