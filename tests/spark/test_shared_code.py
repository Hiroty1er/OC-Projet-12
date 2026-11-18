"""Le code Python partagé (monitoring, orchestration, Soda) fonctionne dans l'image Spark (Python 3.8)."""
import importlib

import pytest


def test_shared_modules_import():
    for module in ("sportdata.monitoring.runs", "sportdata.pipeline", "sportdata.quality.runner",
                   "spark_jobs.pipeline", "spark_jobs.common"):
        importlib.import_module(module)


def test_soda_rules_are_shipped_in_the_image():
    from sportdata.quality.runner import CHECKS_DIR
    assert (CHECKS_DIR / "gold.yml").is_file()


def test_soda_and_psycopg_are_installed():
    import psycopg  # noqa: F401
    from soda.scan import Scan  # noqa: F401


@pytest.mark.parametrize("strava_client_id, nb_checks", [("", 13), ("42", 14)])
def test_soda_spark_df_on_silver(spark, monkeypatch, strava_client_id, nb_checks):
    """Les règles quality/checks/sport.yml s'exécutent sur la couche silver (dialecte Spark SQL) ;
    la fraîcheur (sport_fraicheur.yml) n'est contrôlée qu'avec une source Strava réelle."""
    monkeypatch.setenv("STRAVA_CLIENT_ID", strava_client_id)
    from datetime import datetime
    from sportdata.quality.runner import results_to_rows, spark_df_scanner
    silver = spark.createDataFrame(
        [("a1", 1, "Vélo", datetime(2026, 3, 2, 8), datetime(2026, 3, 2, 8, 30), 8000, True, datetime(2026, 3, 2, 9)),
         ("a2", 1, "Vélo", datetime(2026, 3, 2, 18), datetime(2026, 3, 2, 18, 30), 8000, True, datetime(2026, 3, 2, 19)),
         ("a3", 2, "Escalade", datetime(2026, 3, 3, 18), datetime(2026, 3, 3, 20), None, False, datetime(2026, 3, 3, 21)),
         ("a4", 9, "Curling", datetime(2026, 3, 3, 18), datetime(2026, 3, 3, 19), 300, False, datetime(2026, 3, 3, 21))],
        "id_activite string, id_salarie int, type string, date_debut timestamp, date_fin timestamp, distance_m int, "
        "trajet_domicile_travail boolean, ingested_at timestamp")
    salaries = spark.createDataFrame([(1,), (2,)], "id_salarie int")
    sports = spark.createDataFrame([("Vélo", True), ("Escalade", False)], "libelle string, avec_distance boolean")
    results, logs, has_errors = spark_df_scanner(spark, {"activite": silver, "salarie": salaries, "sport": sports})("sport")
    assert not has_errors, logs
    rows = {r["check_name"]: r["outcome"] for r in results_to_rows(results, "lakehouse")}
    assert rows["Unicité des activités"] == "pass"
    assert rows["Trajet domicile-travail avec une distance"] == "pass"
    assert rows["Volumétrie minimale de l'historique (plusieurs milliers de lignes)"] == "fail"
    assert rows["Salarié existant dans le référentiel RH"] == "fail"                     # salarié 9
    assert rows["Type d'activité connu et distance cohérente avec le type de sport"] == "fail"  # Curling
    assert rows["Au plus deux trajets domicile-travail par salarié et par jour (à vérifier si dépassé)"] == "pass"
    assert len(rows) == nb_checks
    assert ("Fraîcheur des données (nouvelles activités)" in rows) == bool(strava_client_id)
