"""Outils communs aux jobs Spark : session, accès MinIO/JDBC, monitoring."""
from __future__ import annotations

import logging
import os
from contextlib import contextmanager

log = logging.getLogger("sportdata.spark")

LAKEHOUSE = "s3a://" + os.environ.get("LAKEHOUSE_BUCKET", "lakehouse")
REFERENTIELS = "s3a://" + os.environ.get("REFERENTIEL_BUCKET", "referentiels")
# Activités Strava publiées directement dans Redpanda (les anciens chemins CDC
# bronze/activite_cdc et silver/activite ne sont plus utilisés)
BRONZE_PATH = f"{LAKEHOUSE}/bronze/strava_activite"
SILVER_PATH = f"{LAKEHOUSE}/silver/strava_activite"
GOLD_PATH = f"{LAKEHOUSE}/gold"
CHECKPOINT_PATH = f"{LAKEHOUSE}/_checkpoints/stream_strava"
TOPIC = "strava.activites"


def spark_session(app_name: str):
    from pyspark.sql import SparkSession
    builder = (SparkSession.builder.appName(app_name)
               .config("spark.hadoop.fs.s3a.endpoint", os.environ.get("S3_ENDPOINT", "http://minio:9000"))
               .config("spark.hadoop.fs.s3a.access.key", os.environ.get("S3_ACCESS_KEY", ""))
               .config("spark.hadoop.fs.s3a.secret.key", os.environ.get("S3_SECRET_KEY", "")))
    spark = builder.getOrCreate()
    spark.sparkContext.setLogLevel("WARN")
    return spark


def jdbc_options(dbname: str) -> dict:
    return {
        "url": f"jdbc:postgresql://{os.environ.get('PG_HOST', 'postgres')}:{os.environ.get('PG_PORT', '5432')}/{dbname}",
        "user": "spark_etl",
        "password": os.environ.get("SPARK_ETL_PASSWORD", ""),
        "driver": "org.postgresql.Driver",
    }


def pg_connect(dbname: str = "dwh"):
    """Connexion PostgreSQL du rôle spark_etl (autocommit) – psycopg 3."""
    import psycopg
    return psycopg.connect(host=os.environ.get("PG_HOST", "postgres"), port=int(os.environ.get("PG_PORT", "5432")),
                           dbname=dbname, user="spark_etl", password=os.environ.get("SPARK_ETL_PASSWORD", ""),
                           autocommit=True, application_name="sportdata-spark")


def recorder():
    """Enregistreur des exécutions (dwh.monitoring), partagé avec le code Python du pipeline."""
    from sportdata.monitoring.runs import PostgresRecorder
    return PostgresRecorder(connect_fn=pg_connect)


@contextmanager
def track_run(job_name: str, cycle_id=None):
    """Trace l'exécution et ses logs dans dwh.monitoring (même modèle que le code Python)."""
    from sportdata.monitoring.runs import track_run as _track_run
    rec = recorder()
    try:
        with _track_run(rec, job_name, cycle_id=cycle_id) as run:
            yield run
    finally:
        rec.conn.close()


def record_volumes(volumes: list) -> None:
    """volumes : [(couche, table, nb_lignes), ...] -> dwh.monitoring.table_volume"""
    with pg_connect() as conn, conn.cursor() as cur:
        cur.executemany("INSERT INTO monitoring.table_volume (layer, table_name, row_count) VALUES (%s, %s, %s)",
                        volumes)
