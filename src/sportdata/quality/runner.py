"""Contrôles qualité Soda Core, exécutés comme étapes de test du pipeline.

Les règles (SodaCL) sont dans quality/checks/<jeu>.yml. Chaque contrôle est
historisé dans dwh.monitoring.dq_result avec l'identifiant de l'exécution
(`id_run`) du test qui l'a lancé : Grafana relie ainsi une alerte au détail
des contrôles et aux logs Soda.

- `quality_step(...)` : étape de test utilisée par l'initialisation et la
  synchronisation nocturne (rh) et par le cycle gold de Spark (sport sur la
  couche silver Delta via `spark_df_scanner`, gold) ; un contrôle `fail` fait
  échouer l'étape.
- `python -m sportdata.quality.runner [rh gold]` : lancement manuel (jeux PostgreSQL).

Compatible Python 3.8 (utilisé aussi dans l'image Spark).
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from sportdata.pipeline import Step, ValidationFailed

log = logging.getLogger(__name__)

CHECKS_DIR = Path(os.environ.get("QUALITY_CHECKS_DIR",
                                 Path(__file__).resolve().parents[3] / "quality" / "checks"))

# jeu de règles -> (base, schéma). « sport » : activités Strava de la couche silver (Delta, Spark)
DATASETS = {"rh": ("sport_source", "rh"), "sport": ("lakehouse", "silver"), "gold": ("dwh", "gold"),
            # couche gold calculée, contrôlée AVANT sa bascule dans gold (mêmes règles que gold.yml)
            "gold_staging": ("dwh", "gold_staging")}
RULE_FILES = {"gold_staging": "gold"}         # jeu -> fichier de règles, s'il diffère
POSTGRES_DATASETS = ("gold", "rh")

ScanResult = Tuple[dict, str, bool]          # (résultats Soda, logs texte, erreurs d'exécution ?)

# règles chargées seulement avec une source Strava réelle (STRAVA_CLIENT_ID renseigné) :
# en simulation, l'historique est figé et la fraîcheur serait en avertissement permanent
REAL_SOURCE_ONLY = {"sport": ("sport_fraicheur.yml",)}


def sodacl_files(dataset: str, environ: Optional[Dict[str, str]] = None) -> List[Path]:
    """Fichiers SodaCL d'un jeu : <jeu>.yml, plus les règles « source réelle » hors simulation."""
    environ = os.environ if environ is None else environ
    files = [CHECKS_DIR / f"{RULE_FILES.get(dataset, dataset)}.yml"]
    if environ.get("STRAVA_CLIENT_ID", "").strip():
        files += [CHECKS_DIR / name for name in REAL_SOURCE_ONLY.get(dataset, ())]
    return files


def results_to_rows(scan_results: dict, data_source: str) -> List[dict]:
    rows = []
    for c in scan_results.get("checks", []):
        value = (c.get("diagnostics") or {}).get("value")
        rows.append({
            "dataset": f"{data_source}.{c.get('table')}",
            "check_name": c.get("name"),
            "outcome": c.get("outcome") if c.get("outcome") in ("pass", "warn", "fail") else "warn",
            "value": None if value is None else str(value),
        })
    return rows


def evaluate_rows(rows: List[dict], dataset: str) -> None:
    """Journalise chaque contrôle ; lève ValidationFailed si au moins un est en échec."""
    for r in rows:
        level = {"pass": logging.INFO, "warn": logging.WARNING}.get(r["outcome"], logging.ERROR)
        log.log(level, "%-4s %s – %s (valeur : %s)", r["outcome"].upper(), r["dataset"], r["check_name"], r["value"])
    failed = [r for r in rows if r["outcome"] == "fail"]
    if failed:
        raise ValidationFailed(f"qualité {dataset} : {len(failed)} contrôle(s) en échec – " + " ; ".join(
            f"{r['check_name']} (valeur : {r['value']})" for r in failed))


# --------------------------------------------------------------- Soda (réel)
def _config(name: str, db: str, schema: str) -> str:
    user = os.environ.get("QUALITY_DB_USER", "app_writer")
    password_var = os.environ.get("QUALITY_DB_PASSWORD_VAR", "APP_WRITER_PASSWORD")
    return f"""
data_source {name}:
  type: postgres
  host: {os.environ.get('PG_HOST', 'localhost')}
  port: {os.environ.get('PG_PORT', '5432')}
  username: {user}
  password: ${{{password_var}}}
  database: {db}
  schema: {schema}
"""


def soda_scan(dataset: str) -> ScanResult:
    from soda.scan import Scan
    db, schema = DATASETS[dataset]
    name = f"{db}_{schema}"
    scan = Scan()
    scan.set_data_source_name(name)
    scan.add_configuration_yaml_str(_config(name, db, schema))
    for f in sodacl_files(dataset):
        scan.add_sodacl_yaml_file(str(f))
    try:
        scan.execute()
    finally:
        # Soda laisse sinon une transaction ouverte qui bloque les TRUNCATE du job gold
        dsm = getattr(scan, "_data_source_manager", None)
        for data_source in getattr(dsm, "data_sources", {}).values():
            data_source.disconnect()
    return scan.get_scan_results(), scan.get_logs_text(), scan.has_error_logs()


def spark_df_scanner(spark, views: Dict[str, Any]) -> Callable[[str], ScanResult]:
    """Scanner Soda sur des DataFrames Spark (vues temporaires nommées comme les tables des règles)."""
    def scan_fn(dataset: str) -> ScanResult:
        from soda.scan import Scan
        name = "_".join(DATASETS[dataset])
        for view, df in views.items():
            df.createOrReplaceTempView(view)
        scan = Scan()
        scan.set_data_source_name(name)
        scan.add_spark_session(spark, data_source_name=name)
        for f in sodacl_files(dataset):
            scan.add_sodacl_yaml_file(str(f))
        scan.execute()
        return scan.get_scan_results(), scan.get_logs_text(), scan.has_error_logs()
    return scan_fn


def save_rows_postgres(rows: List[dict]) -> None:
    from sportdata.db import connect
    with connect("dwh") as conn:
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO monitoring.dq_result (dataset, check_name, outcome, value, id_run) "
                            "VALUES (%(dataset)s, %(check_name)s, %(outcome)s, %(value)s, %(id_run)s)", rows)
        conn.commit()


# ------------------------------------------------------- étape de test du pipeline
def quality_step(name: str, dataset: str, scanner: Optional[Callable[[str], ScanResult]] = None,
                 saver: Optional[Callable[[List[dict]], None]] = None) -> Step:
    """Étape de test : scan Soda du jeu `dataset`, historisation, échec si un contrôle est `fail`."""
    def run(ctx) -> None:
        results, logs_text, has_errors = (scanner or soda_scan)(dataset)
        rows = results_to_rows(results, DATASETS[dataset][0])
        for r in rows:
            r["id_run"] = ctx.run_id
        if rows:
            (saver or save_rows_postgres)(rows)
        counts = {o: sum(r["outcome"] == o for r in rows) for o in ("pass", "warn", "fail")}
        ctx.rows_in, ctx.rows_out, ctx.details = len(rows), counts["pass"], counts
        if has_errors:
            log.error("logs Soda :\n%s", logs_text)
            raise ValidationFailed(f"qualité {dataset} : le scan Soda n'a pas pu s'exécuter – {logs_text[-500:]}")
        try:
            evaluate_rows(rows, dataset)
        except ValidationFailed:
            log.error("logs Soda :\n%s", logs_text)
            raise
    return Step(name, run)


TEST_NAMES: Dict[str, str] = {"rh": "test_rh", "gold": "test_gold_publie"}


def main(argv: Optional[List[str]] = None) -> int:
    from sportdata.monitoring.runs import PostgresRecorder
    from sportdata.pipeline import run_cycle
    parser = argparse.ArgumentParser(description="Lancement manuel des contrôles qualité Soda")
    # « sport » (couche silver Delta) est contrôlé par Spark à chaque cycle gold (étape test_silver)
    parser.add_argument("datasets", nargs="*", choices=POSTGRES_DATASETS, default=list(POSTGRES_DATASETS))
    args = parser.parse_args(argv)
    result = run_cycle(PostgresRecorder(), [quality_step(TEST_NAMES[d], d) for d in args.datasets])
    return 0 if result.ok else 1


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s - %(message)s")
    sys.exit(main())
