"""Streaming Redpanda -> Delta Lake (bronze puis silver).

Source : topic strava.activites, alimenté directement (sans base SQL
intermédiaire) par la simulation, l'injection « live » ou le collecteur de l'API
Strava, au format sportdata.strava.events.

- bronze : événements bruts (append, historisés, partitionnés par jour d'ingestion) ;
- silver : état courant de chaque activité (MERGE : insert / update / delete),
  dédoublonné sur id_activite en gardant l'événement le plus récent (emis_le,
  puis position dans le topic). Rejouer un événement ne crée donc pas de doublon.
"""
from __future__ import annotations

from pyspark.sql import DataFrame, SparkSession, Window
from pyspark.sql import functions as F
from pyspark.sql.types import BooleanType, IntegerType, StringType, StructField, StructType

EVENT_SCHEMA = StructType([
    StructField("op", StringType()), StructField("id_activite", StringType()),
    StructField("id_salarie", IntegerType()), StructField("type", StringType()),
    StructField("date_debut", StringType()), StructField("date_fin", StringType()),
    StructField("distance_m", IntegerType()), StructField("commentaire", StringType()),
    StructField("trajet_domicile_travail", BooleanType()), StructField("source", StringType()),
    StructField("emis_le", StringType()),
])
SILVER_COLUMNS = ["id_activite", "id_salarie", "type", "date_debut", "date_fin", "distance_m", "commentaire",
                  "trajet_domicile_travail", "source", "emis_le", "ingested_at"]


def parse_strava(kafka_df: DataFrame) -> DataFrame:
    e = F.from_json(F.col("value").cast("string"), EVENT_SCHEMA).alias("e")
    return (kafka_df.select(e, F.col("offset").alias("kafka_offset"), F.col("partition").alias("kafka_partition"))
            .where(F.col("e.id_activite").isNotNull() & F.col("e.op").isin("c", "u", "d"))
            .select(
                F.col("e.op").alias("op"),
                F.col("e.id_activite").alias("id_activite"),
                F.col("e.id_salarie").alias("id_salarie"),
                F.col("e.type").alias("type"),
                F.to_timestamp("e.date_debut").alias("date_debut"),
                F.to_timestamp("e.date_fin").alias("date_fin"),
                F.col("e.distance_m").alias("distance_m"),
                F.col("e.commentaire").alias("commentaire"),
                F.coalesce(F.col("e.trajet_domicile_travail"), F.lit(False)).alias("trajet_domicile_travail"),
                F.col("e.source").alias("source"),
                F.to_timestamp("e.emis_le").alias("emis_le"),
                "kafka_offset", "kafka_partition",
                F.current_timestamp().alias("ingested_at")))


def upsert_silver(spark: SparkSession, events: DataFrame, path: str) -> None:
    from delta.tables import DeltaTable
    w = Window.partitionBy("id_activite").orderBy(F.col("emis_le").desc(), F.col("kafka_partition").desc(),
                                                  F.col("kafka_offset").desc())
    latest = events.withColumn("_rn", F.row_number().over(w)).where("_rn = 1").drop("_rn")
    if not DeltaTable.isDeltaTable(spark, path):
        latest.where("op != 'd'").select(SILVER_COLUMNS).write.format("delta").save(path)
        return
    values = {c: f"u.{c}" for c in SILVER_COLUMNS}
    (DeltaTable.forPath(spark, path).alias("s")
     .merge(latest.alias("u"), "s.id_activite = u.id_activite")
     .whenMatchedDelete(condition="u.op = 'd'")
     .whenMatchedUpdate(condition="u.op != 'd' AND u.emis_le >= s.emis_le", set=values)
     .whenNotMatchedInsert(condition="u.op != 'd'", values=values)
     .execute())


def main() -> None:
    from spark_jobs.common import (BRONZE_PATH, CHECKPOINT_PATH, SILVER_PATH, TOPIC, log, spark_session, track_run)
    import os
    spark = spark_session("stream_bronze")

    def process(batch_df: DataFrame, batch_id: int) -> None:
        if batch_df.isEmpty():
            return
        with track_run("spark_stream_bronze") as run:
            events = parse_strava(batch_df).persist()
            n = events.count()
            (events.withColumn("ingest_date", F.to_date("ingested_at"))
             .write.format("delta").mode("append").partitionBy("ingest_date").save(BRONZE_PATH))
            upsert_silver(spark, events, SILVER_PATH)
            run.rows_in = run.rows_out = n
            run.details = {"batch_id": batch_id,
                           "ops": {r["op"]: r["count"] for r in events.groupBy("op").count().collect()}}
            events.unpersist()
            log.info("batch %s : %s événements Strava", batch_id, n)

    stream = (spark.readStream.format("kafka")
              .option("kafka.bootstrap.servers", os.environ.get("KAFKA_BOOTSTRAP", "redpanda:9092"))
              .option("subscribe", TOPIC)
              .option("startingOffsets", "earliest")
              .option("failOnDataLoss", "false")
              .option("maxOffsetsPerTrigger", 20000)
              .load())
    (stream.writeStream.foreachBatch(process)
     .option("checkpointLocation", CHECKPOINT_PATH)
     .trigger(processingTime="10 seconds")
     .start()
     .awaitTermination())


if __name__ == "__main__":
    import logging
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s - %(message)s")
    logging.getLogger("py4j").setLevel(logging.WARNING)
    main()
