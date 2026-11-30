"""Calcul de la couche gold : avantages par salarié, trajets mensuels, pratique mensuelle, KPI.

Prime sportive : moyen de déplacement sportif déclaré, distance cohérente, et
trajets Strava (trajet_domicile_travail) enregistrés sur au moins
taux_min_jours_trajet des jours ouvrés du mois (lundi-vendredi hors fériés) ;
montant = salaire x taux_prime x (mois conformes / 12), sur les 12 mois complets
précédant la date de référence. Les trajets ne comptent pas dans les activités
du bien-être (activité physique « en dehors du travail »).

Le calcul est **complet et idempotent** à chaque exécution : il relit la couche
silver, les référentiels (MinIO) et les paramètres en vigueur (PostgreSQL).
L'orchestrateur (spark_jobs/pipeline.py) relance automatiquement le calcul dès
qu'un paramètre, la couche silver ou les référentiels RH changent : tout
l'historique des indicateurs est recalculé. Le résultat est contrôlé
(`check_gold`), écrit dans dwh.gold_staging et contrôlé par Soda, puis basculé
dans dwh.gold en une seule transaction (jamais de table vide ou partielle côté
Metabase) ; chaque publication ajoute une ligne à
gold.kpi_historique (avec la version des paramètres) et les versions
précédentes des tables Delta restent consultables (time travel).
"""
from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta

from pyspark.sql import DataFrame
from pyspark.sql import functions as F

# Couche gold pseudonymisée : les salariés n'y sont identifiés que par id_salarie (RGPD, minimisation)
AVANTAGE_COLUMNS = [
    "id_salarie", "business_unit", "type_contrat", "moyen_deplacement", "sport_declare",
    "salaire_brut", "distance_km", "seuil_km", "statut_trajet", "eligible_prime", "montant_prime",
    "nb_activites_12m", "eligible_bien_etre", "jours_bien_etre", "cout_bien_etre", "params_version", "computed_at",
    "nb_mois_trajet_conformes", "taux_jours_trajet_moyen",
]
KPI_COLUMNS = [
    "nb_salaries", "nb_salaries_actifs", "nb_activites_12m", "nb_eligibles_prime", "cout_prime",
    "nb_anomalies_trajet", "nb_eligibles_bien_etre", "jours_bien_etre", "cout_bien_etre", "cout_total",
    "masse_salariale", "params_version", "periode_debut", "periode_fin", "computed_at", "nb_trajets_12m",
]
TRAJET_COLUMNS = ["id_salarie", "business_unit", "moyen_deplacement", "mois", "jours_ouvres",
                  "jours_trajet", "taux_jours_trajet", "conforme", "computed_at"]
MENSUEL_COLUMNS = ["mois", "business_unit", "sport", "nb_activites", "nb_salaries", "distance_km", "duree_h",
                   "computed_at"]
# tables de dwh.gold remplacées à chaque publication (kpi_historique : ajout)
GOLD_TABLES = {"avantage_salarie": AVANTAGE_COLUMNS, "kpi_global": KPI_COLUMNS,
               "activite_mensuelle": MENSUEL_COLUMNS, "trajet_mensuel": TRAJET_COLUMNS}


def period_start(reference_date: date) -> date:
    try:
        return reference_date.replace(year=reference_date.year - 1)
    except ValueError:
        return reference_date.replace(year=reference_date.year - 1, day=28)


def params_version(params: dict) -> str:
    return hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()[:12]


def _in_period(activites: DataFrame, reference_date: date) -> DataFrame:
    start = F.lit(period_start(reference_date).isoformat()).cast("timestamp")
    end = F.lit(reference_date.isoformat()).cast("timestamp")
    return activites.where((F.col("date_debut") >= start) & (F.col("date_debut") < end))


def _sport(activites: DataFrame) -> DataFrame:
    return activites.where(~F.coalesce(F.col("trajet_domicile_travail"), F.lit(False)))


def _trajets(activites: DataFrame) -> DataFrame:
    return activites.where(F.coalesce(F.col("trajet_domicile_travail"), F.lit(False)))


def _calendrier(spark, reference_date: date) -> DataFrame:
    """Jours ouvrés (lundi-vendredi hors fériés) des 12 mois complets précédant la date de référence."""
    from sportdata.calendrier import jours_ouvres, mois_complets
    rows = [(m, d) for m in mois_complets(reference_date) for d in jours_ouvres(m.year, m.month)]
    return spark.createDataFrame(rows, "mois date, jour date")


def compute_trajet_mensuel(salaries: DataFrame, activites: DataFrame, params: dict,
                           reference_date: date) -> DataFrame:
    """Une ligne par salarié au moyen sportif et par mois complet : jours ouvrés avec au moins
    un trajet Strava (aller et retour le même jour = 1 jour) et conformité à la règle des 50 %."""
    seuil = float(params["taux_min_jours_trajet"])
    cal = _calendrier(activites.sparkSession, reference_date)
    jours_ouvres = cal.groupBy("mois").agg(F.count("*").cast("int").alias("jours_ouvres"))
    jours_trajet = (_trajets(activites).select("id_salarie", F.to_date("date_debut").alias("jour")).distinct()
                    .join(cal, "jour")
                    .groupBy("id_salarie", "mois").agg(F.count("*").cast("int").alias("jours_trajet")))
    sportifs = salaries.where(F.col("est_sportif")).select("id_salarie", "business_unit",
                                                          "moyen_deplacement")
    return (sportifs.crossJoin(jours_ouvres)
            .join(jours_trajet, ["id_salarie", "mois"], "left")
            .withColumn("jours_trajet", F.coalesce("jours_trajet", F.lit(0)).cast("int"))
            .withColumn("taux_jours_trajet", F.col("jours_trajet") / F.col("jours_ouvres"))
            .withColumn("conforme", F.col("taux_jours_trajet") >= F.lit(seuil))
            .withColumn("computed_at", F.current_timestamp())
            .select(TRAJET_COLUMNS))


def compute_avantage_salarie(salaries: DataFrame, activites: DataFrame, params: dict, reference_date: date,
                             version: str, trajets: DataFrame = None) -> DataFrame:
    taux = float(params["taux_prime"])
    nb_jours = int(params["nb_jours_bien_etre"])
    min_act = int(params["min_activites_bien_etre"])
    jours_ouvres = float(params["jours_ouvres_annuels"])
    exclure = str(params["exclure_anomalies_prime"]).lower() in ("true", "1", "oui", "yes")
    if trajets is None:
        trajets = compute_trajet_mensuel(salaries, activites, params, reference_date)

    counts = _in_period(_sport(activites), reference_date).groupBy("id_salarie").agg(F.count("*").alias("nb"))
    mois = trajets.groupBy("id_salarie").agg(
        F.sum(F.col("conforme").cast("int")).alias("nb_mois"),
        F.avg("taux_jours_trajet").alias("taux_jours_trajet_moyen"))
    seuil = (F.when(F.col("categorie_distance") == "marche", F.lit(float(params["max_km_marche"])))
             .when(F.col("categorie_distance") == "velo", F.lit(float(params["max_km_velo"]))))
    statut = (F.when(~F.col("est_sportif"), "non_concerne")
              .when(F.col("distance_km").isNull(), "erreur")
              .when(F.col("distance_km") <= F.col("seuil_km"), "conforme")
              .otherwise("anomalie"))
    eligible_prime = (F.col("est_sportif") & (F.col("statut_trajet") != "erreur")
                      & (F.col("nb_mois_trajet_conformes") > 0))
    if exclure:
        eligible_prime = eligible_prime & (F.col("statut_trajet") != "anomalie")

    return (salaries.join(counts, "id_salarie", "left").join(mois, "id_salarie", "left")
            .withColumn("nb_activites_12m", F.coalesce("nb", F.lit(0)).cast("int"))
            .withColumn("nb_mois_trajet_conformes", F.coalesce("nb_mois", F.lit(0)).cast("int"))
            .withColumn("seuil_km", seuil)
            .withColumn("statut_trajet", statut)
            .withColumn("eligible_prime", eligible_prime)
            .withColumn("montant_prime", F.when(F.col("eligible_prime"), F.col("salaire_brut") * taux
                                                * F.col("nb_mois_trajet_conformes") / 12.0)
                        .otherwise(F.lit(0.0)))
            .withColumn("eligible_bien_etre", F.col("nb_activites_12m") >= min_act)
            .withColumn("jours_bien_etre", F.when(F.col("eligible_bien_etre"), F.lit(nb_jours)).otherwise(F.lit(0)))
            .withColumn("cout_bien_etre", F.col("salaire_brut") / jours_ouvres * F.col("jours_bien_etre"))
            .withColumn("params_version", F.lit(version))
            .withColumn("computed_at", F.current_timestamp())
            .select(AVANTAGE_COLUMNS))


def compute_kpi_global(avantages: DataFrame, activites: DataFrame, reference_date: date,
                       version: str) -> DataFrame:
    periode = _in_period(activites, reference_date)
    nb_act = _sport(periode).count()
    nb_trajets = _trajets(periode).count()
    return (avantages.agg(
        F.count("*").cast("int").alias("nb_salaries"),
        F.sum(F.when(F.col("nb_activites_12m") > 0, 1).otherwise(0)).cast("int").alias("nb_salaries_actifs"),
        F.sum(F.col("eligible_prime").cast("int")).cast("int").alias("nb_eligibles_prime"),
        F.sum("montant_prime").alias("cout_prime"),
        F.sum(F.when(F.col("statut_trajet") == "anomalie", 1).otherwise(0)).cast("int").alias("nb_anomalies_trajet"),
        F.sum(F.col("eligible_bien_etre").cast("int")).cast("int").alias("nb_eligibles_bien_etre"),
        F.sum("jours_bien_etre").cast("int").alias("jours_bien_etre"),
        F.sum("cout_bien_etre").alias("cout_bien_etre"),
        F.sum("salaire_brut").cast("double").alias("masse_salariale"))
        .withColumn("nb_activites_12m", F.lit(nb_act).cast("int"))
        .withColumn("nb_trajets_12m", F.lit(nb_trajets).cast("int"))
        .withColumn("cout_total", F.col("cout_prime") + F.col("cout_bien_etre"))
        .withColumn("params_version", F.lit(version))
        .withColumn("periode_debut", F.lit(period_start(reference_date).isoformat()).cast("date"))
        .withColumn("periode_fin", F.lit((reference_date - timedelta(days=1)).isoformat()).cast("date"))
        .withColumn("computed_at", F.current_timestamp())
        .select(KPI_COLUMNS))


def compute_activite_mensuelle(activites: DataFrame, salaries: DataFrame, reference_date: date) -> DataFrame:
    """Pratique sportive mensuelle (hors trajets domicile-travail)."""
    a = (_in_period(_sport(activites), reference_date)
         .join(salaries.select("id_salarie", "business_unit"), "id_salarie")
         .withColumnRenamed("type", "sport"))
    return (a.groupBy(F.trunc("date_debut", "month").alias("mois"), "business_unit", "sport")
            .agg(F.count("*").cast("int").alias("nb_activites"),
                 F.countDistinct("id_salarie").cast("int").alias("nb_salaries"),
                 (F.coalesce(F.sum("distance_m"), F.lit(0)) / 1000.0).alias("distance_km"),
                 (F.sum(F.unix_timestamp("date_fin") - F.unix_timestamp("date_debut")) / 3600.0).alias("duree_h"))
            .withColumn("computed_at", F.current_timestamp())
            .select(MENSUEL_COLUMNS))


# ------------------------------------------------------- contrôles avant publication
def check_gold(avantages: DataFrame, kpi: DataFrame, nb_salaries_ref: int, params: dict) -> list:
    """Contrôles métier de la couche gold calculée, AVANT sa publication (write-audit-publish).

    Renvoie la liste des anomalies (vide si tout est conforme).
    """
    issues = []
    nb_jours = int(params["nb_jours_bien_etre"])
    taux = float(params["taux_prime"])
    a = avantages.agg(
        F.count("*").alias("n"),
        F.countDistinct("id_salarie").alias("distinct"),
        F.sum(F.when(F.col("montant_prime") < 0, 1).otherwise(0)).alias("prime_neg"),
        F.sum(F.when(F.col("cout_bien_etre") < 0, 1).otherwise(0)).alias("be_neg"),
        F.sum(F.when(F.col("montant_prime") > F.col("salaire_brut") * 0.5, 1).otherwise(0)).alias("prime_haute"),
        F.sum(F.when(F.col("montant_prime") > F.col("salaire_brut") * taux + 0.01, 1).otherwise(0)).alias("prime_taux"),
        F.sum(F.when(~F.col("nb_mois_trajet_conformes").between(0, 12), 1).otherwise(0)).alias("mois_ko"),
        F.sum(F.when(~F.col("jours_bien_etre").isin(0, nb_jours), 1).otherwise(0)).alias("jours_ko"),
        F.sum(F.when(F.col("params_version").isNull(), 1).otherwise(0)).alias("sans_version"),
        F.sum("montant_prime").alias("total_prime"),
        F.sum("cout_bien_etre").alias("total_be"),
    ).collect()[0]
    if a["distinct"] != a["n"]:
        issues.append(f"{a['n'] - a['distinct']} salarié(s) en double")
    if a["n"] != nb_salaries_ref:
        issues.append(f"{a['n']} lignes pour {nb_salaries_ref} salariés au référentiel")
    if a["prime_neg"]:
        issues.append(f"montant de prime négatif ({a['prime_neg']} salarié(s))")
    if a["be_neg"]:
        issues.append(f"coût bien-être négatif ({a['be_neg']} salarié(s))")
    if a["prime_haute"]:
        issues.append(f"{a['prime_haute']} salarié(s) avec une prime > 50 % du salaire "
                      f"(taux_prime = {params.get('taux_prime')})")
    if a["prime_taux"]:
        issues.append(f"{a['prime_taux']} salarié(s) avec une prime supérieure à taux_prime x salaire "
                      f"(prorata des mois incohérent)")
    if a["mois_ko"]:
        issues.append(f"{a['mois_ko']} salarié(s) avec un nombre de mois de trajet conformes hors de 0 à 12")
    if a["jours_ko"]:
        issues.append(f"{a['jours_ko']} salarié(s) avec des jours bien-être différents de 0 ou {nb_jours}")
    if a["sans_version"]:
        issues.append(f"{a['sans_version']} ligne(s) sans version de paramètres")

    rows = kpi.collect()
    if len(rows) != 1:
        issues.append(f"{len(rows)} lignes de KPI (1 attendue)")
    if rows:
        k = rows[0]
        if abs(k["cout_total"] - (k["cout_prime"] + k["cout_bien_etre"])) > 0.01:
            issues.append(f"coût total incohérent : {k['cout_total']:.2f} ≠ prime + bien-être "
                          f"{k['cout_prime'] + k['cout_bien_etre']:.2f}")
        if abs(k["cout_prime"] - (a["total_prime"] or 0)) > 1 or abs(k["cout_bien_etre"] - (a["total_be"] or 0)) > 1:
            issues.append("KPI incohérents avec le détail par salarié (somme des primes ou des coûts bien-être)")
    return issues


# --------------------------------------------------------------- calcul et publication
class GoldResult:
    """Couche gold calculée (en cache), en attente de contrôle puis de publication."""

    def __init__(self, params, version, reference_date, salaries, avantages, kpi, mensuel, n_silver, trajets):
        self.params, self.version, self.reference_date = params, version, reference_date
        self.salaries, self.avantages, self.kpi, self.mensuel = salaries, avantages, kpi, mensuel
        self.n_silver, self.trajets = n_silver, trajets
        self.staged = None          # lignes écrites dans gold_staging (étape gold_staging)

    def unpersist(self) -> None:
        for df in (self.salaries, self.avantages, self.kpi, self.mensuel, self.trajets):
            df.unpersist()


def read_params(spark) -> dict:
    from spark_jobs.common import jdbc_options
    return {r["cle"]: r["valeur"] for r in (
        spark.read.format("jdbc").options(**jdbc_options("sport_source"))
        .option("dbtable", "param.parametre_courant").load().collect())}


def compute(spark, reference_date: date) -> GoldResult:
    """Étape spark_gold_avantages : calcul complet en mémoire (rien n'est encore publié)."""
    from spark_jobs.common import REFERENTIELS, SILVER_PATH
    params = read_params(spark)
    version = params_version(params)
    salaries = spark.read.parquet(f"{REFERENTIELS}/entreprise/salaries.parquet").cache()
    activites = spark.read.format("delta").load(SILVER_PATH).cache()
    trajets = compute_trajet_mensuel(salaries, activites, params, reference_date).cache()
    avantages = compute_avantage_salarie(salaries, activites, params, reference_date, version, trajets).cache()
    kpi = compute_kpi_global(avantages, activites, reference_date, version).cache()
    mensuel = compute_activite_mensuelle(activites, salaries, reference_date).cache()
    n_silver = activites.count()
    avantages.count(), kpi.count(), mensuel.count(), trajets.count()        # matérialise le cache
    activites.unpersist()
    return GoldResult(params, version, reference_date, salaries, avantages, kpi, mensuel, n_silver, trajets)


def _write_jdbc(df: DataFrame, table: str, mode: str) -> None:
    from spark_jobs.common import jdbc_options
    # lock_timeout : échouer (et alerter) plutôt que rester bloqué derrière un lecteur
    (df.write.format("jdbc").options(**jdbc_options("dwh")).option("dbtable", table)
     .option("truncate", "true").option("sessionInitStatement", "SET lock_timeout = '60s'")
     .mode(mode).save())


def _frames(result: GoldResult) -> dict:
    return {"avantage_salarie": result.avantages, "kpi_global": result.kpi,
            "activite_mensuelle": result.mensuel, "trajet_mensuel": result.trajets}


def stage(result: GoldResult) -> dict:
    """Étape gold_staging : écrit la couche gold calculée dans dwh.gold_staging (invisible de Metabase).
    Renvoie le nombre de lignes attendu par table, revérifié au moment de la bascule."""
    counts = {}
    for name, df in _frames(result).items():
        _write_jdbc(df.select(GOLD_TABLES[name]), f"gold_staging.{name}", "overwrite")
        counts[name] = df.count()
    result.staged = counts
    return counts


def swap_gold(conn, expected: dict) -> None:
    """Bascule gold_staging -> gold en UNE transaction : tout ou rien.

    DELETE (et non TRUNCATE) : les lecteurs (Metabase) continuent de lire l'ancienne version
    sans être bloqués jusqu'au COMMIT. Un staging incomplet (écriture JDBC interrompue)
    n'est jamais publié. kpi_historique reçoit la ligne de KPI dans la même transaction."""
    from sportdata.pipeline import ValidationFailed
    with conn.transaction():
        conn.execute("SET LOCAL lock_timeout = '60s'")
        for table, n in expected.items():
            got = conn.execute(f"SELECT count(*) FROM gold_staging.{table}").fetchone()[0]
            if got != n:
                raise ValidationFailed(f"gold_staging.{table} : {got} lignes au lieu de {n} (écriture incomplète) : "
                                       "publication annulée, la couche gold reste inchangée")
        for table, cols in GOLD_TABLES.items():
            c = ", ".join(cols)
            conn.execute(f"DELETE FROM gold.{table}")
            conn.execute(f"INSERT INTO gold.{table} ({c}) SELECT {c} FROM gold_staging.{table}")
        k = ", ".join(KPI_COLUMNS)
        conn.execute(f"INSERT INTO gold.kpi_historique ({k}) SELECT {k} FROM gold_staging.kpi_global")


def _append_history_delta(spark, kpi: DataFrame, path: str) -> None:
    """Historique Delta des KPI : ajout idempotent (une ligne par calcul, clé computed_at)."""
    from delta.tables import DeltaTable
    if not DeltaTable.isDeltaTable(spark, path):
        kpi.write.format("delta").mode("append").option("mergeSchema", "true").save(path)
        return
    (DeltaTable.forPath(spark, path).alias("h")
     .merge(kpi.alias("k"), "h.computed_at = k.computed_at")
     .whenNotMatchedInsertAll().execute())


def publish(spark, result: GoldResult) -> dict:
    """Étape gold_publication : bascule atomique dans dwh.gold (PostgreSQL), puis copie Delta (MinIO)."""
    from spark_jobs.common import BRONZE_PATH, GOLD_PATH, pg_connect, record_volumes
    if getattr(result, "staged", None) is None:
        raise RuntimeError("couche gold non écrite dans gold_staging : étape gold_staging manquante")
    with pg_connect() as conn:
        swap_gold(conn, result.staged)
    # Delta après PostgreSQL : un échec ici ne touche pas ce que voient les RH (rejoué au cycle suivant)
    for name, df in _frames(result).items():
        df.write.format("delta").mode("overwrite").option("overwriteSchema", "true").save(f"{GOLD_PATH}/{name}")
    _append_history_delta(spark, result.kpi, f"{GOLD_PATH}/kpi_historique")

    n_gold = result.staged["avantage_salarie"]
    n_bronze = spark.read.format("delta").load(BRONZE_PATH).count()
    record_volumes([("bronze", "strava_activite", n_bronze), ("silver", "strava_activite", result.n_silver),
                    ("gold", "avantage_salarie", n_gold), ("gold", "activite_mensuelle", result.staged["activite_mensuelle"]),
                    ("gold", "trajet_mensuel", result.staged["trajet_mensuel"])])
    k = result.kpi.collect()[0].asDict()
    return {"params_version": result.version, "reference_date": result.reference_date.isoformat(),
            "cout_total": round(k["cout_total"], 2), "params": result.params, "rows_out": n_gold}
