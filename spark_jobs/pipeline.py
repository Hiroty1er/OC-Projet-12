"""Orchestrateur du conteneur Spark : streaming + recalcul automatique et contrôlé de la couche gold.

1. Lance le job de streaming Redpanda -> bronze -> silver (processus séparé).
2. Toutes les PIPELINE_POLL_SECONDS, calcule une signature des sources :
   version des paramètres en vigueur, version Delta de silver et dernière
   publication RH contrôlée (test_referentiels). Si elle change (paramètre modifié, activité
   ajoutée / corrigée / supprimée, fichier RH rechargé), ou si
   GOLD_INTERVAL_SECONDS est dépassé (fenêtre glissante de 12 mois), il lance
   un cycle « étape -> test » :

       test_silver -> spark_gold_avantages -> test_gold_calcul -> gold_staging -> test_gold_staging
                   -> gold_publication -> test_gold_publie

   gold_staging écrit la couche gold dans dwh.gold_staging, invisible des RH ; test_gold_staging
   la contrôle (Soda) ; gold_publication la bascule dans dwh.gold en UNE transaction.

   Le cycle s'arrête au premier échec : une couche gold non conforme n'est
   jamais publiée (write-audit-publish). Chaque étape, son état et ses logs
   sont visibles dans Grafana, qui alerte en cas d'échec d'un test.

Plus aucune commande n'est nécessaire pour recalculer l'historique : il suffit
de modifier la donnée ou le paramètre.
"""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import date, datetime
from typing import Callable, List, Optional

from pyspark.sql import DataFrame
from pyspark.sql import functions as F

from sportdata.pipeline import Step, assert_no_issues

log = logging.getLogger("sportdata.spark.pipeline")


# ------------------------------------------------------------ détection des changements
@dataclass(frozen=True)
class Signature:
    params_version: str
    silver_version: int
    rh_version: int


def should_run(previous: Optional[Signature], current: Signature, last_run_at: Optional[datetime],
               now: datetime, interval_s: int) -> bool:
    if previous is None or last_run_at is None:
        return True
    if current != previous:
        return True
    return (now - last_run_at).total_seconds() > interval_s


# ------------------------------------------------------------------- test_silver
def active_count(bronze: DataFrame) -> int:
    """Nombre d'activités attendues en silver d'après le journal bronze : dernier événement
    de chaque id_activite (emis_le, puis position dans le topic), hors suppressions."""
    from pyspark.sql import Window
    w = Window.partitionBy("id_activite").orderBy(F.col("emis_le").desc(), F.col("kafka_partition").desc(),
                                                  F.col("kafka_offset").desc())
    return (bronze.withColumn("_rn", F.row_number().over(w)).where("_rn = 1")
            .where(F.col("op") != "d").count())


def check_silver(silver: DataFrame, nb_source: int, tolerance: int = 0) -> List[str]:
    """Réconciliation silver / journal des événements (bronze) et intégrité des clés."""
    issues = []
    a = silver.agg(F.count("*").alias("n"), F.countDistinct("id_activite").alias("distinct"),
                   F.sum(F.when(F.col("id_salarie").isNull(), 1).otherwise(0)).alias("sans_salarie")).collect()[0]
    if abs(a["n"] - nb_source) > tolerance:
        issues.append(f"{a['n']} activités en silver, {nb_source} en source (journal bronze, tolérance {tolerance})")
    if a["n"] != a["distinct"]:
        issues.append(f"{a['n'] - a['distinct']} doublon(s) d'id_activite en silver")
    if a["sans_salarie"]:
        issues.append(f"{a['sans_salarie']} activité(s) sans salarié en silver")
    return issues


# ------------------------------------------------------------------- cycle gold
@dataclass
class GoldOps:
    test_silver: Callable
    compute: Callable
    test_compute: Callable
    stage: Callable
    test_staged: Callable
    publish: Callable
    test_published: Callable


def build_gold_steps(ops: GoldOps) -> List[Step]:
    return [
        Step("test_silver", ops.test_silver),
        Step("spark_gold_avantages", ops.compute),
        Step("test_gold_calcul", ops.test_compute),
        Step("gold_staging", ops.stage),
        Step("test_gold_staging", ops.test_staged),
        Step("gold_publication", ops.publish),
        Step("test_gold_publie", ops.test_published),
    ]


class GoldCycle:
    """Implémentation réelle des étapes (session Spark partagée, résultat transmis entre étapes)."""

    def __init__(self, spark, reference_date: Callable[[], date]):
        self.spark = spark
        self.reference_date = reference_date
        self.result = None

    def ops(self) -> GoldOps:
        from sportdata.quality.runner import quality_step
        soda_staging = quality_step("test_gold_staging", "gold_staging", saver=save_dq_rows)
        soda_gold = quality_step("test_gold_publie", "gold", saver=save_dq_rows)
        return GoldOps(self.test_silver, self.compute, self.test_compute, self.stage, soda_staging.fn,
                       self.publish, soda_gold.fn)

    def test_silver(self, ctx) -> None:
        """Réconciliation silver / bronze, puis contrôles Soda (quality/checks/sport.yml) sur silver."""
        from spark_jobs.common import BRONZE_PATH, REFERENTIELS, SILVER_PATH
        from sportdata.quality.runner import quality_step, spark_df_scanner
        wait_s = int(os.environ.get("SILVER_WAIT_SECONDS", "90"))
        deadline = time.time() + wait_s
        while True:     # une écriture concurrente du streaming peut décaler les deux lectures
            nb_source = active_count(self.spark.read.format("delta").load(BRONZE_PATH))
            silver = self.spark.read.format("delta").load(SILVER_PATH)
            issues = check_silver(silver, nb_source)
            if not issues or time.time() > deadline:
                break
            log.info("silver pas encore à jour (%s) : nouvel essai dans 10 s", issues[0])
            time.sleep(10)
        assert_no_issues(issues, "couche silver")
        views = {"activite": silver,
                 "salarie": self.spark.read.parquet(f"{REFERENTIELS}/entreprise/salaries.parquet"),
                 "sport": self.spark.read.parquet(f"{REFERENTIELS}/sportif/sports.parquet")}
        quality_step("test_silver", "sport", scanner=spark_df_scanner(self.spark, views),
                     saver=save_dq_rows).fn(ctx)
        ctx.rows_in = nb_source

    def compute(self, ctx) -> None:
        from spark_jobs.gold_avantages import compute
        if self.result is not None:
            self.result.unpersist()
        self.result = compute(self.spark, self.reference_date())
        ctx.rows_in, ctx.rows_out = self.result.n_silver, self.result.avantages.count()
        ctx.details = {"params_version": self.result.version, "params": self.result.params,
                       "reference_date": self.result.reference_date.isoformat()}

    def test_compute(self, ctx) -> None:
        from spark_jobs.gold_avantages import check_gold
        r = self.result
        issues = check_gold(r.avantages, r.kpi, nb_salaries_ref=r.salaries.count(), params=r.params)
        ctx.rows_in = r.avantages.count()
        assert_no_issues(issues, "couche gold (avant publication)")

    def stage(self, ctx) -> None:
        from spark_jobs.gold_avantages import stage
        counts = stage(self.result)
        ctx.rows_out = counts["avantage_salarie"]
        ctx.details = {"lignes": counts}

    def publish(self, ctx) -> None:
        from spark_jobs.gold_avantages import publish
        details = publish(self.spark, self.result)
        ctx.rows_in, ctx.rows_out = self.result.n_silver, details.pop("rows_out")
        ctx.details = details
        log.info("gold publiée : version %s, coût total %.0f €", details["params_version"], details["cout_total"])


def save_dq_rows(rows: List[dict]) -> None:
    from spark_jobs.common import pg_connect
    with pg_connect() as conn, conn.cursor() as cur:
        cur.executemany("INSERT INTO monitoring.dq_result (dataset, check_name, outcome, value, id_run) "
                        "VALUES (%(dataset)s, %(check_name)s, %(outcome)s, %(value)s, %(id_run)s)", rows)


# ------------------------------------------------------------------- signature réelle
# version RH = dernière publication de référentiels CONTRÔLÉE (et non le simple chargement des
# fichiers : des données refusées par test_rh ne déclenchent pas de recalcul)
RH_VERSION_SQL = ("SELECT coalesce(max(id_run), 0) FROM monitoring.pipeline_run "
                  "WHERE job_name = 'test_referentiels' AND status = 'success'")

def current_signature(spark) -> Optional[Signature]:
    """Signature des sources ; None tant que la couche silver n'existe pas encore."""
    from delta.tables import DeltaTable
    from spark_jobs.common import SILVER_PATH, pg_connect
    from spark_jobs.gold_avantages import params_version
    if not DeltaTable.isDeltaTable(spark, SILVER_PATH):
        return None
    silver_version = DeltaTable.forPath(spark, SILVER_PATH).history(1).collect()[0]["version"]
    with pg_connect("sport_source") as conn:
        params = dict(conn.execute("SELECT cle, valeur FROM param.parametre_courant").fetchall())
    with pg_connect("dwh") as conn:
        rh = conn.execute(RH_VERSION_SQL).fetchone()[0]
    return Signature(params_version(params), int(silver_version), int(rh))


def _reference_date() -> date:
    raw = os.environ.get("SIMULATION_REFERENCE_DATE", "").strip()
    return date.fromisoformat(raw) if raw else date.today()


def _start_streaming() -> subprocess.Popen:
    return subprocess.Popen(["/opt/spark/bin/spark-submit", "--master", "local[2]", "--conf", "spark.ui.port=4040",
                             "spark_jobs/stream_bronze.py"])


def main() -> int:
    from spark_jobs.common import recorder, spark_session
    from sportdata.pipeline import run_cycle

    poll_s = int(os.environ.get("PIPELINE_POLL_SECONDS", "30"))
    interval_s = int(os.environ.get("GOLD_INTERVAL_SECONDS", "3600"))
    streaming = _start_streaming()
    spark = spark_session("gold_pipeline")
    cycle = GoldCycle(spark, _reference_date)
    previous, last_run_at = None, None
    log.info("orchestrateur démarré : contrôle des sources toutes les %s s, recalcul au moins toutes les %s s",
             poll_s, interval_s)
    while streaming.poll() is None:
        try:
            signature = current_signature(spark)
            if signature is None:
                log.info("en attente de la première écriture de la couche silver par le streaming")
            elif should_run(previous, signature, last_run_at, datetime.now(), interval_s):
                log.info("changement détecté (%s -> %s) : recalcul de la couche gold", previous, signature)
                rec = recorder()
                try:
                    result = run_cycle(rec, build_gold_steps(cycle.ops()))
                    rec.purge_logs(days=int(os.environ.get("RUN_LOG_RETENTION_DAYS", "30")))
                finally:
                    rec.conn.close()
                previous, last_run_at = signature, datetime.now()
                if not result.ok:
                    log.error("cycle %s en échec à l'étape %s : nouvel essai au prochain changement ou dans %s s",
                              result.id_cycle, result.failed_step, interval_s)
        except Exception:  # noqa: BLE001 – l'orchestrateur ne doit pas s'arrêter sur une erreur passagère
            log.exception("erreur de l'orchestrateur (nouvel essai dans %s s)", poll_s)
        time.sleep(poll_s)
    log.error("le job de streaming s'est arrêté (code %s) : arrêt du conteneur", streaming.returncode)
    spark.stop()
    return 1


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s - %(message)s")
    logging.getLogger("py4j").setLevel(logging.WARNING)
    sys.exit(main())
