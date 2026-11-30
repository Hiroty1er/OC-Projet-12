"""Contrôles qualité Soda : présence des règles demandées et conversion des résultats."""
from pathlib import Path

import yaml

from sportdata.quality.runner import CHECKS_DIR, results_to_rows

CHECK_FILES = sorted(Path(CHECKS_DIR).glob("*.yml"))


def _all_checks_text():
    return "\n".join(f.read_text(encoding="utf-8") for f in CHECK_FILES)


def test_check_files_are_valid_yaml():
    assert CHECK_FILES
    for f in CHECK_FILES:
        assert yaml.safe_load(f.read_text(encoding="utf-8"))


def test_required_rules_are_covered():
    text = _all_checks_text()
    for rule in ("distance_m < 0", "date_fin <= date_debut", "row_count", "duplicate_count(id_activite)",
                 "missing_count(id_salarie)", "salaire_brut <= 0", "date_debut > current_timestamp()",
                 "trajet_domicile_travail AND distance_m IS NULL"):
        assert rule in text, rule


def test_rh_sync_rules():
    import yaml
    doc = yaml.safe_load((CHECKS_DIR / "rh.yml").read_text(encoding="utf-8"))
    hist = doc["checks for salarie_historique"]
    text = (CHECKS_DIR / "rh.yml").read_text(encoding="utf-8")
    assert "lag(empreinte)" in text                                      # aucune version identique consécutive
    absents = next(c for c in doc["checks for salarie"] if "salaries_absents_fichier" in c)
    assert absents["salaries_absents_fichier"]["warn"] == "when > 0"      # simple avertissement
    assert "fail" not in absents["salaries_absents_fichier"]
    assert hist


def test_manual_runner_only_scans_postgres_datasets():
    # la couche silver (Delta) est contrôlée par Spark : le lancement manuel ne propose que rh et gold
    from sportdata.quality.runner import DATASETS, POSTGRES_DATASETS, TEST_NAMES
    assert set(POSTGRES_DATASETS) == set(TEST_NAMES) == {"rh", "gold"}
    assert DATASETS["sport"] == ("lakehouse", "silver")


def test_results_to_rows():
    scan = {"checks": [
        {"name": "Distances positives", "table": "activite", "outcome": "pass", "diagnostics": {"value": 0}},
        {"name": "Volumétrie", "table": "activite", "outcome": "fail", "diagnostics": {"value": 3}},
        {"name": "x", "table": "salarie", "outcome": None, "diagnostics": {}},
    ]}
    rows = results_to_rows(scan, "sport_source")
    assert rows[0] == {"dataset": "sport_source.activite", "check_name": "Distances positives", "outcome": "pass", "value": "0"}
    assert rows[1]["outcome"] == "fail"
    assert rows[2]["outcome"] == "warn"     # check non évalué -> avertissement


# ------------------------------------------------- test Soda comme étape du pipeline
import pytest  # noqa: E402

from sportdata.monitoring.runs import MemoryRecorder  # noqa: E402
from sportdata.pipeline import ValidationFailed, run_cycle  # noqa: E402
from sportdata.quality.runner import evaluate_rows, quality_step  # noqa: E402

SCAN_OK = {"checks": [
    {"name": "Distances positives", "table": "activite", "outcome": "pass", "diagnostics": {"value": 0}},
    {"name": "Trajets incohérents", "table": "salarie", "outcome": "warn", "diagnostics": {"value": 2}},
]}
SCAN_KO = {"checks": SCAN_OK["checks"] + [
    {"name": "Aucune activité future", "table": "activite", "outcome": "fail", "diagnostics": {"value": 3}},
]}


def _scanner(results, logs="soda: scan terminé", error=False):
    def scan(dataset):
        assert dataset == "sport"
        return results, logs, error
    return scan


def test_evaluate_rows_ignores_warnings():
    evaluate_rows(results_to_rows(SCAN_OK, "sport_source"), "sport")


def test_evaluate_rows_raises_on_fail_with_check_name_and_value():
    with pytest.raises(ValidationFailed, match="Aucune activité future.*3"):
        evaluate_rows(results_to_rows(SCAN_KO, "sport_source"), "sport")


def test_quality_step_saves_results_with_run_id_and_passes():
    saved, rec = [], MemoryRecorder()
    step = quality_step("test_activites", "sport", scanner=_scanner(SCAN_OK), saver=saved.extend)
    result = run_cycle(rec, [step])
    assert result.ok and step.name == "test_activites"
    assert {r["id_run"] for r in saved} == {0} and len(saved) == 2
    assert rec.runs[0]["rows_in"] == 2 and rec.runs[0]["details"] == {"pass": 1, "warn": 1, "fail": 0}
    assert any("Trajets incohérents" in l["message"] for l in rec.runs[0]["logs"])


def test_quality_step_fails_and_keeps_soda_logs_for_diagnosis():
    saved, rec = [], MemoryRecorder()
    result = run_cycle(rec, [quality_step("test_activites", "sport", scanner=_scanner(SCAN_KO, "détail soda XYZ"),
                                          saver=saved.extend)])
    assert result.failed_step == "test_activites"
    assert len(saved) == 3                                   # résultats enregistrés même en cas d'échec
    errors = "\n".join(l["message"] for l in rec.runs[0]["logs"] if l["level"] == "ERROR")
    assert "Aucune activité future" in errors and "détail soda XYZ" in errors


def test_quality_step_fails_when_soda_cannot_run():
    rec = MemoryRecorder()
    result = run_cycle(rec, [quality_step("test_activites", "sport",
                                          scanner=_scanner({"checks": []}, "connexion refusée", error=True),
                                          saver=lambda rows: None)])
    assert result.failed_step == "test_activites" and "connexion refusée" in result.error


# ------------------------------------------- fraîcheur : seulement avec une source Strava réelle
def test_freshness_check_is_kept_apart_from_the_sport_rules():
    """En simulation, l'historique Strava est figé (choix fonctionnel) : la fraîcheur ne peut
    jamais être conforme. Le contrôle est isolé pour n'être chargé qu'en mode API Strava."""
    assert "freshness(" not in (CHECKS_DIR / "sport.yml").read_text(encoding="utf-8")
    doc = yaml.safe_load((CHECKS_DIR / "sport_fraicheur.yml").read_text(encoding="utf-8"))
    (check,) = doc["checks for activite"]
    assert check["freshness(ingested_at)"]["warn"] == "when > 1d"


def test_sodacl_files_skip_freshness_in_simulation():
    from sportdata.quality.runner import sodacl_files
    assert sodacl_files("sport", {"STRAVA_CLIENT_ID": " "}) == [CHECKS_DIR / "sport.yml"]
    assert sodacl_files("sport", {}) == [CHECKS_DIR / "sport.yml"]
    assert sodacl_files("sport", {"STRAVA_CLIENT_ID": "42"}) == [CHECKS_DIR / "sport.yml",
                                                                   CHECKS_DIR / "sport_fraicheur.yml"]
    assert sodacl_files("rh", {"STRAVA_CLIENT_ID": "42"}) == [CHECKS_DIR / "rh.yml"]


def test_gold_rules_also_check_the_staging_schema_before_publication():
    from sportdata.quality.runner import DATASETS, sodacl_files
    assert DATASETS["gold_staging"] == ("dwh", "gold_staging")
    assert sodacl_files("gold_staging", {}) == [CHECKS_DIR / "gold.yml"]


def test_gold_rules_forbid_name_columns():
    doc = yaml.safe_load((CHECKS_DIR / "gold.yml").read_text(encoding="utf-8"))
    for table in ("avantage_salarie", "trajet_mensuel"):
        schema_checks = [c["schema"] for c in doc[f"checks for {table}"] if isinstance(c, dict) and "schema" in c]
        assert schema_checks, table
        assert set(schema_checks[0]["fail"]["when forbidden column present"]) == {"nom", "prenom"}
