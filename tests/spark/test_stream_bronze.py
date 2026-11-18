"""Job de streaming : décodage des événements Strava (Redpanda) et MERGE dans la couche silver."""
from datetime import datetime, timedelta, timezone

from sportdata.strava.events import make_event, to_json
from spark_jobs.stream_bronze import SILVER_COLUMNS, parse_strava, upsert_silver

T0 = datetime(2026, 10, 1, 8, 0, tzinfo=timezone.utc)


def _evt(op, id_, dist=1000, emis=0, trajet=False):
    a = {"id_activite": id_, "id_salarie": 10, "sport": "Vélo", "date_debut": T0,
         "date_fin": T0 + timedelta(hours=1), "distance_m": dist, "commentaire": None,
         "trajet_domicile_travail": trajet}
    return to_json(make_event(a, op=op, emis_le=T0 + timedelta(hours=2, seconds=emis)))


def _kafka_df(spark, values):
    rows = [(v, i, 0) for i, v in enumerate(values)]
    return spark.createDataFrame(rows, "value binary, offset long, partition int")


def test_parse_strava(spark):
    df = parse_strava(_kafka_df(spark, [_evt("c", "a1", trajet=True), b"illisible"]))
    rows = df.collect()
    assert len(rows) == 1                                            # message illisible ignoré
    r = rows[0]
    assert r["op"] == "c" and r["id_activite"] == "a1" and r["type"] == "Vélo" and r["distance_m"] == 1000
    assert r["trajet_domicile_travail"] is True
    assert str(r["date_debut"]) == "2026-10-01 10:00:00"             # converti en Europe/Paris
    assert {"ingested_at", "kafka_offset", "emis_le"} <= set(df.columns)


def test_upsert_silver_dedup_update_delete(spark, tmp_path):
    path = str(tmp_path / "silver")
    upsert_silver(spark, parse_strava(_kafka_df(spark, [_evt("c", "a1"), _evt("c", "a2"), _evt("c", "a3")])), path)
    # même lot : 2 versions de l'activité a1 -> la plus récente gagne ; suppression de a3 ; rejeu de a2
    upsert_silver(spark, parse_strava(_kafka_df(spark, [
        _evt("u", "a1", dist=5000, emis=5), _evt("u", "a1", dist=4000, emis=3),
        _evt("d", "a3", emis=6), _evt("c", "a2")])), path)
    df = spark.read.format("delta").load(path)
    out = {r["id_activite"]: r for r in df.collect()}
    assert set(out) == {"a1", "a2"}
    assert out["a1"]["distance_m"] == 5000
    assert df.columns == SILVER_COLUMNS
