import math
from datetime import date, datetime, timedelta

import pytest
from pyspark.sql import SparkSession


@pytest.fixture(scope="session")
def spark():
    s = (SparkSession.builder.master("local[1]").appName("tests")
         .config("spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension")
         .config("spark.sql.catalog.spark_catalog", "org.apache.spark.sql.delta.catalog.DeltaCatalog")
         .config("spark.sql.session.timeZone", "Europe/Paris")
         .config("spark.ui.enabled", "false")
         .getOrCreate())
    yield s
    s.stop()


# Jeux de données partagés par les tests du job gold et de ses contrôles
PARAMS = {"taux_prime": "0.05", "nb_jours_bien_etre": "5", "min_activites_bien_etre": "15",
          "max_km_marche": "15", "max_km_velo": "25", "jours_ouvres_annuels": "218",
          "exclure_anomalies_prime": "true", "taux_min_jours_trajet": "0.5"}
REF = date(2026, 11, 4)


@pytest.fixture
def salaries(spark):
    # comme le référentiel publié : pseudonymisé (ni nom ni prénom)
    cols = ("id_salarie int, business_unit string, type_contrat string, "
            "moyen_deplacement string, est_sportif boolean, categorie_distance string, sport_declare string, "
            "salaire_brut int, distance_km double")
    return spark.createDataFrame([
        (1, "R&D", "CDI", "Marche/running", True, "marche", "Course à pied", 43600, 3.0),
        (2, "R&D", "CDI", "Marche/running", True, "marche", None, 30000, 40.0),   # anomalie
        (3, "Ventes", "CDD", "Vélo/Trottinette/Autres", True, "velo", "Tennis", 50000, 20.0),
        (4, "Ventes", "CDI", "Transports en commun", False, None, None, 60000, 12.0),
    ], cols)


ACT_SCHEMA = ("id_activite string, id_salarie int, type string, date_debut timestamp, date_fin timestamp, "
              "distance_m int, trajet_domicile_travail boolean")


def commute_rows():
    """Trajets Strava : salariés 1 et 2 tous les jours ouvrés (aller + retour) des 12 mois ;
    salarié 3 : 50 % des jours ouvrés (arrondi supérieur) les 6 premiers mois, un jour de moins ensuite
    (non conforme), plus des trajets le samedi (non comptés)."""
    from sportdata.calendrier import jours_ouvres, mois_complets
    rows = []
    for k, m in enumerate(mois_complets(REF)):
        days = jours_ouvres(m.year, m.month)
        for d in days:
            for emp in (1, 2):
                for h in (8, 18):
                    rows.append((f"t{emp}-{d}-{h}", emp, "Marche", datetime(d.year, d.month, d.day, h),
                                 datetime(d.year, d.month, d.day, h, 40), 3000, True))
        n3 = math.ceil(len(days) * 0.5) - (0 if k < 6 else 1)
        for d in days[:n3]:
            rows.append((f"t3-{d}", 3, "Vélo", datetime(d.year, d.month, d.day, 8),
                         datetime(d.year, d.month, d.day, 9), 20000, True))
        sat = next(m + timedelta(days=i) for i in range(7) if (m + timedelta(days=i)).weekday() == 5)
        rows.append((f"t3-sat-{sat}", 3, "Vélo", datetime(sat.year, sat.month, sat.day, 8),
                     datetime(sat.year, sat.month, sat.day, 9), 20000, True))
    return rows


@pytest.fixture
def activites(spark):
    rows = [(f"a{i}", 1, "Course à pied", datetime(2026, 1 + i % 10, 1, 8), datetime(2026, 1 + i % 10, 1, 9),
             10000, False) for i in range(16)]
    rows += [(f"b{i}", 3, "Tennis", datetime(2026, 3, 1 + i, 18), datetime(2026, 3, 1 + i, 19), None, False)
             for i in range(5)]
    rows += [("c200", 4, "Course à pied", datetime(2025, 6, 1, 8), datetime(2025, 6, 1, 9), 5000, False)]  # hors période
    rows += commute_rows()
    return spark.createDataFrame(rows, ACT_SCHEMA)
