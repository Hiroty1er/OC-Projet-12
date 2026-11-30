"""Exporte un extrait des données à chaque étape du pipeline, numéroté dans l'ordre de traitement.

Un même panel de 9 salariés est suivi d'une étape à l'autre pour tracer les
transformations. Le script est en lecture seule et se connecte directement aux
services (PostgreSQL, MinIO, Redpanda, Metabase) par le réseau Docker : aucune
commande « docker compose exec », aucune JVM (lecture Delta avec delta-rs).

Service outil du docker compose (script copié dans l'image) :
    docker compose run --rm sample          -> ../data_sample/

ATTENTION : les extraits contiennent des données RH (noms, adresses, salaires) :
ne pas les versionner.
"""
from __future__ import annotations

import csv
import json
import os
import re
import sys
import unicodedata
from pathlib import Path

# Panel suivi : vélo sans sport (12497), vélo + tennis (17027), vélo + course (18941),
# marche (21886), faute « Runing » (25701), adresse sans code postal (84233),
# voiture sans sport (13064), transports + course (19260), voiture + escalade (17036)
PANEL_IDS = [12497, 17027, 18941, 21886, 25701, 84233, 13064, 19260, 17036]
TOPIC = "strava.activites"


# ------------------------------------------------------------------ utilitaires
def write_csv(out: Path, relpath: str, columns, rows) -> int:
    path = Path(out) / relpath
    path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(list(columns))
        for r in rows:
            w.writerow(["" if v is None else v for v in r])
            n += 1
    print(f"  {relpath} ({n} lignes)")
    return n


def export_query(conn, out: Path, relpath: str, sql: str) -> int:
    """Requête paramétrée par %(ids)s (panel) -> CSV."""
    cur = conn.execute(sql, {"ids": PANEL_IDS})
    return write_csv(out, relpath, [d[0] for d in cur.description], cur.fetchall())


def export_df(df, out: Path, relpath: str, limit: int = 40) -> int:
    df = df.head(limit)
    return write_csv(out, relpath, df.columns, df.itertuples(index=False, name=None))


def filter_strava_messages(messages, ids, per_kind: int = 4) -> list:
    """Pour chaque salarié du panel : les `per_kind` événements les plus récents d'activité sportive
    et de trajet domicile-travail (ordre du topic conservé)."""
    groups = {}
    for m in messages:
        v = m["value"]
        if v.get("op") == "d" or not v.get("date_debut"):      # annulation : ni type ni date
            continue
        if v.get("id_salarie") in ids:
            groups.setdefault((v["id_salarie"], bool(v.get("trajet_domicile_travail"))), []).append(m)
    kept = [m for g in groups.values() for m in sorted(g, key=lambda m: m["value"]["date_debut"])[-per_kind:]]
    return sorted(kept, key=lambda m: m["offset"])


def strava_volumetry(messages) -> list:
    """Nombre d'événements par source, type d'activité et indicateur de trajet."""
    counts = {}
    for m in messages:
        v = m["value"]
        kind = "(suppression)" if v.get("op") == "d" else v.get("type") or "(inconnu)"
        key = (v.get("source") or "(inconnue)", kind, bool(v.get("trajet_domicile_travail")))
        counts[key] = counts.get(key, 0) + 1
    return sorted((*k, n) for k, n in counts.items())


def slug(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_")


# ------------------------------------------------------------------- étapes
def _pg(dbname: str):
    import psycopg
    return psycopg.connect(host=os.environ.get("PG_HOST", "postgres"), port=int(os.environ.get("PG_PORT", "5432")),
                           dbname=dbname, user="app_writer", password=os.environ["APP_WRITER_PASSWORD"],
                           autocommit=True, application_name="sportdata-sample")


def raw_excel(out: Path) -> None:
    import pandas as pd
    print("01 - Fichiers bruts Excel")
    raw = Path(os.environ.get("RAW_DATA_DIR", "/data/raw"))
    for src, dst in (("donnees_rh.xlsx", "donnees_rh"), ("donnees_sportives.xlsx", "donnees_sportives")):
        df = pd.read_excel(raw / src)
        export_df(df[df["ID salarié"].isin(PANEL_IDS)], out, f"01_raw_excel/{dst}.csv")
    saisie = raw / "saisie_activites_rh.xlsx"           # saisie manuelle RH des activités (en attendant Strava)
    if saisie.exists():
        export_df(pd.read_excel(saisie, sheet_name="Saisie"), out, "01_raw_excel/saisie_activites_rh.csv")


def postgres_source(out: Path) -> None:
    print("02/03/07 - PostgreSQL sport_source")
    with _pg("sport_source") as c:
        export_query(c, out, "02_postgres_rh_nettoye/rh_salarie.csv",
                     "SELECT * FROM rh.salarie WHERE id_salarie = ANY(%(ids)s) ORDER BY id_salarie")
        export_query(c, out, "02_postgres_rh_nettoye/vue_salarie_lisible.csv", """
            SELECT s.id_salarie, s.nom, s.prenom, b.libelle AS business_unit, c.libelle AS type_contrat,
                   m.libelle AS moyen_deplacement, m.est_sportif, sp.libelle AS sport_declare
            FROM rh.salarie s JOIN ref.business_unit b USING (id_bu) JOIN ref.type_contrat c USING (id_contrat)
            JOIN ref.moyen_deplacement m USING (id_moyen) LEFT JOIN ref.sport sp ON sp.id_sport = s.id_sport_declare
            WHERE s.id_salarie = ANY(%(ids)s) ORDER BY s.id_salarie""")
        for t in ("business_unit", "type_contrat", "moyen_deplacement", "sport"):
            export_query(c, out, f"02_postgres_rh_nettoye/ref_{t}.csv", f"SELECT * FROM ref.{t} ORDER BY 1")
        export_query(c, out, "02_postgres_rh_nettoye/rh_salarie_historique.csv",
                     "SELECT * FROM rh.salarie_historique WHERE id_salarie = ANY(%(ids)s) ORDER BY id_salarie, id_version")
        export_query(c, out, "02_postgres_rh_nettoye/param_parametre.csv",
                     "SELECT * FROM param.parametre ORDER BY cle, date_effet")
        export_query(c, out, "02_postgres_rh_nettoye/param_parametre_courant.csv",
                     "SELECT * FROM param.parametre_courant ORDER BY cle")
        export_query(c, out, "03_validation_trajet/rh_validation_trajet.csv",
                     "SELECT * FROM rh.validation_trajet WHERE id_salarie = ANY(%(ids)s) ORDER BY id_salarie")
        export_query(c, out, "07_slack_notification/sport_notification_slack.csv",
                     "SELECT * FROM sport.notification_slack ORDER BY 1")
        rows = c.execute("SELECT date_envoi, statut, message FROM sport.notification_slack "
                         "ORDER BY id_notification DESC LIMIT 20").fetchall()
    path = out / "07_slack_notification/messages_slack.log"
    path.write_text("".join(f"{d:%Y-%m-%d %H:%M:%S} [{s}] {m}\n" for d, s, m in reversed(rows)), encoding="utf-8")
    print(f"  07_slack_notification/messages_slack.log ({len(rows)} lignes)")


def _storage_options() -> dict:
    return {"AWS_ENDPOINT_URL": os.environ.get("S3_ENDPOINT", "http://minio:9000"),
            "AWS_ACCESS_KEY_ID": os.environ["S3_ACCESS_KEY"], "AWS_SECRET_ACCESS_KEY": os.environ["S3_SECRET_KEY"],
            "AWS_REGION": "us-east-1", "AWS_ALLOW_HTTP": "true", "AWS_S3_ALLOW_UNSAFE_RENAME": "true"}


def lakehouse(out: Path) -> None:
    import io

    import boto3
    import pandas as pd
    from deltalake import DeltaTable
    print("04 - Référentiels Parquet (MinIO) + 08/09/10 - Lakehouse Delta")
    s3 = boto3.client("s3", endpoint_url=os.environ.get("S3_ENDPOINT", "http://minio:9000"),
                      aws_access_key_id=os.environ["S3_ACCESS_KEY"],
                      aws_secret_access_key=os.environ["S3_SECRET_KEY"], region_name="us-east-1")

    def parquet(key):
        return pd.read_parquet(io.BytesIO(s3.get_object(Bucket="referentiels", Key=key)["Body"].read()))

    def delta(path):
        return DeltaTable(f"s3://lakehouse/{path}", storage_options=_storage_options())

    def panel(df, order):
        return df[df["id_salarie"].isin(PANEL_IDS)].sort_values(order)

    def latest(df, n=4):
        df = df[df["id_salarie"].isin(PANEL_IDS)].sort_values("date_debut", ascending=False)
        return df.groupby("id_salarie").head(n)

    export_df(panel(parquet("entreprise/salaries.parquet"), ["id_salarie"]), out,
              "04_minio_referentiels/entreprise_salaries.parquet.csv")
    export_df(parquet("sportif/sports.parquet").sort_values("id_sport"), out,
              "04_minio_referentiels/sportif_sports.parquet.csv")
    export_df(panel(parquet("sportif/pratiques_declarees.parquet"), ["id_salarie"]), out,
              "04_minio_referentiels/sportif_pratiques_declarees.parquet.csv")

    bronze = delta("bronze/strava_activite").to_pandas()
    export_df(latest(bronze).sort_values(["id_salarie", "date_debut", "emis_le"]), out,
              "08_delta_bronze/strava_activite.csv")
    export_df(bronze.groupby(["op", "trajet_domicile_travail"]).size().reset_index(name="count"), out,
              "08_delta_bronze/strava_activite_repartition.csv")
    silver = delta("silver/strava_activite").to_pandas()
    for trajet, name in ((False, "activites_sportives"), (True, "trajets_domicile_travail")):
        export_df(latest(silver[silver["trajet_domicile_travail"] == trajet]).sort_values(["id_salarie", "date_debut"]),
                  out, f"09_delta_silver/strava_activite_{name}.csv")
    export_df(panel(delta("gold/avantage_salarie").to_pandas(), ["id_salarie"]), out, "10_delta_gold/avantage_salarie.csv")
    export_df(delta("gold/kpi_global").to_pandas(), out, "10_delta_gold/kpi_global.csv")
    export_df(panel(delta("gold/trajet_mensuel").to_pandas(), ["id_salarie", "mois"]), out,
              "10_delta_gold/trajet_mensuel.csv", limit=120)
    export_df(delta("gold/activite_mensuelle").to_pandas().sort_values(["mois", "business_unit", "sport"]), out,
              "10_delta_gold/activite_mensuelle.csv")
    export_df(delta("gold/kpi_historique").to_pandas().sort_values("computed_at"), out,
              "10_delta_gold/kpi_historique.csv", limit=200)
    hist = pd.DataFrame(delta("gold/kpi_global").history())
    cols = [c for c in ("version", "timestamp", "operation", "operationMetrics") if c in hist.columns]
    export_df(hist[cols].sort_values("version"), out, "10_delta_gold/kpi_global_delta_history.csv", limit=30)


def redpanda(out: Path) -> None:
    from confluent_kafka import Consumer, TopicPartition
    print("05/06 - Redpanda : événements Strava (simulation, live, API)")
    consumer = Consumer({"bootstrap.servers": os.environ.get("KAFKA_BOOTSTRAP", "redpanda:9092"),
                         "group.id": "sportdata-sample", "enable.auto.commit": False,
                         "enable.partition.eof": True, "auto.offset.reset": "earliest"})
    partitions = consumer.list_topics(TOPIC, timeout=10).topics[TOPIC].partitions
    consumer.assign([TopicPartition(TOPIC, p, 0) for p in partitions])
    messages, eof = [], set()
    while len(eof) < len(partitions):
        m = consumer.poll(5)
        if m is None:
            break
        if m.error():
            eof.add(m.partition())
            continue
        if m.value():
            messages.append({"partition": m.partition(), "offset": m.offset(), "timestamp_ms": m.timestamp()[1],
                             "value": json.loads(m.value())})
    consumer.close()
    write_csv(out, "05_simulation_strava/volumetrie_evenements.csv",
              ["source", "type", "trajet_domicile_travail", "nb_evenements"], strava_volumetry(messages))
    kept = filter_strava_messages(messages, set(PANEL_IDS))
    path = out / "06_redpanda_strava/messages_strava.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(kept, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  06_redpanda_strava/messages_strava.json ({len(kept)} messages / {len(messages)} dans le topic)")


def postgres_dwh(out: Path) -> None:
    print("11/12/13 - PostgreSQL dwh : gold, qualité, monitoring")
    with _pg("dwh") as c:
        export_query(c, out, "11_postgres_dwh_gold/gold_avantage_salarie.csv",
                     "SELECT * FROM gold.avantage_salarie WHERE id_salarie = ANY(%(ids)s) ORDER BY id_salarie")
        export_query(c, out, "11_postgres_dwh_gold/gold_kpi_global.csv", "SELECT * FROM gold.kpi_global")
        export_query(c, out, "11_postgres_dwh_gold/gold_trajet_mensuel.csv",
                     "SELECT * FROM gold.trajet_mensuel WHERE id_salarie = ANY(%(ids)s) ORDER BY id_salarie, mois")
        export_query(c, out, "11_postgres_dwh_gold/gold_kpi_historique.csv",
                     "SELECT * FROM gold.kpi_historique ORDER BY computed_at DESC LIMIT 30")
        export_query(c, out, "12_soda_qualite/monitoring_dq_result.csv", """
            SELECT * FROM monitoring.dq_result WHERE id_run IN (
              SELECT DISTINCT ON (job_name) id_run FROM monitoring.pipeline_run
              WHERE job_name LIKE 'test\\_%%' ORDER BY job_name, id_run DESC)
            ORDER BY dataset, check_name""")
        export_query(c, out, "13_grafana_monitoring/monitoring_pipeline_run.csv",
                     "SELECT * FROM monitoring.pipeline_run ORDER BY started_at DESC LIMIT 30")
        export_query(c, out, "13_grafana_monitoring/monitoring_run_log.csv", """
            SELECT l.* FROM monitoring.run_log l JOIN monitoring.pipeline_run r USING (id_run)
            WHERE r.id_cycle = (SELECT id_cycle FROM monitoring.pipeline_run WHERE id_cycle IS NOT NULL
                                ORDER BY id_run DESC LIMIT 1) ORDER BY l.id_log""")
        export_query(c, out, "13_grafana_monitoring/monitoring_table_volume.csv", """
            SELECT * FROM monitoring.table_volume
            WHERE measured_at >= (SELECT max(measured_at) - interval '10 seconds' FROM monitoring.table_volume)
            ORDER BY layer, table_name""")


def metabase(out: Path) -> None:
    import requests
    print("14 - Metabase : résultats des questions du tableau de bord (API)")
    mb = os.environ.get("METABASE_URL", "http://metabase:3000") + "/api"
    token = requests.post(f"{mb}/session", json={"username": os.environ["METABASE_ADMIN_EMAIL"],
                                                 "password": os.environ["METABASE_ADMIN_PASSWORD"]},
                          timeout=30).json()["id"]
    headers = {"X-Metabase-Session": token}
    try:
        cards = [c for c in requests.get(f"{mb}/card", headers=headers, timeout=30).json()
                 if (c.get("collection") or {}).get("name") == "POC Avantages sportifs" and not c.get("archived")]
        for num, card in enumerate(sorted(cards, key=lambda c: c["id"]), start=1):
            rel = f"14_metabase/{num:02d}_{slug(card['name'])}.csv"
            (out / "14_metabase").mkdir(parents=True, exist_ok=True)
            (out / rel).write_bytes(requests.post(f"{mb}/card/{card['id']}/query/csv", headers=headers,
                                                  timeout=60).content)
            print(f"  {rel}")
    finally:
        requests.delete(f"{mb}/session", headers=headers, timeout=10)


def main() -> int:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "/out")
    failures = []
    for step in (raw_excel, postgres_source, lakehouse, redpanda, postgres_dwh, metabase):
        try:
            step(out)
        except Exception as exc:  # noqa: BLE001 – un export en échec n'empêche pas les autres
            failures.append(f"{step.__name__} : {exc}")
            print(f"  ÉCHEC {step.__name__} : {exc}")
    print(f"Extraits écrits dans {out}" + (f" ({len(failures)} export(s) en échec)" if failures else ""))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
