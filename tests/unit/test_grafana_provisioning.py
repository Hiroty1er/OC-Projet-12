"""Alertes et tableaux de bord Grafana : un test en échec alerte et renvoie vers ses logs."""
import json
from pathlib import Path

import pytest
import yaml

GRAFANA = Path(__file__).resolve().parents[2] / "docker" / "grafana"
DIAG_LINK = "/d/sportdata-diagnostic?var-id_run={{ $labels.id_run }}"


@pytest.fixture(scope="module")
def rules():
    doc = yaml.safe_load((GRAFANA / "provisioning" / "alerting" / "rules.yml").read_text(encoding="utf-8"))
    return {r["uid"]: r for g in doc["groups"] for r in g["rules"]}


def _sql(rule):
    return next(d["model"]["rawSql"] for d in rule["data"] if d["refId"] == "A")


def _dashboard(name):
    return json.loads((GRAFANA / "dashboards" / name).read_text(encoding="utf-8"))


def _panel_sql(dashboard):
    return {p["title"]: " ".join(t.get("rawSql", "") for t in p.get("targets", [])) for p in dashboard["panels"]}


# ---------------------------------------------------------------------- alertes
def test_alert_on_failed_pipeline_test(rules):
    rule = rules["sportdata-test-failed"]
    sql = _sql(rule)
    assert rule["title"] == "Test du pipeline en échec"
    assert "test\\_%" in sql and "status = 'failed'" in sql
    assert " AS test" in sql and " AS id_run" in sql            # une alerte par test (labels)
    assert rule["labels"]["severity"] == "critical"
    assert "{{ $labels.test }}" in rule["annotations"]["summary"]
    assert DIAG_LINK in rule["annotations"]["diagnostic"]


def test_alert_on_failed_processing_step_excludes_tests(rules):
    rule = rules["sportdata-job-failed"]
    assert "NOT LIKE 'test\\_%'" in _sql(rule)
    assert DIAG_LINK in rule["annotations"]["diagnostic"]


def test_alert_rules_evaluate_latest_run_only(rules):
    for uid in ("sportdata-test-failed", "sportdata-job-failed"):
        assert "DISTINCT ON (job_name)" in _sql(rules[uid])     # repasse à Normal après un succès


def test_failed_alerts_ignore_runs_older_than_24h(rules):
    # sinon l'échec d'un job qui ne tourne plus (live ponctuel, job renommé) alerterait indéfiniment
    import re
    for uid in ("sportdata-test-failed", "sportdata-job-failed"):
        inner = _sql(rules[uid]).split(") dernier")[0]
        assert re.search(r"started_at >= now\(\) - interval '24 hours'", inner), uid


def test_stale_gold_alert_uses_publication_step(rules):
    assert "gold_publication" in _sql(rules["sportdata-gold-stale"])


def test_old_periodic_quality_alert_removed(rules):
    assert "sportdata-dq-fail" not in rules
    # Grafana conserve une règle simplement retirée du fichier : il faut la supprimer explicitement
    doc = yaml.safe_load((GRAFANA / "provisioning" / "alerting" / "rules.yml").read_text(encoding="utf-8"))
    assert {"orgId": 1, "uid": "sportdata-dq-fail"} in doc.get("deleteRules", [])


# ------------------------------------------------------------ dashboard de diagnostic
def test_diagnostic_dashboard():
    d = _dashboard("diagnostic_execution.json")
    assert d["uid"] == "sportdata-diagnostic"
    variables = {v["name"]: v for v in d["templating"]["list"]}
    assert "id_run" in variables and "status = 'failed'" in variables["id_run"]["query"]
    sql = " ".join(_panel_sql(d).values())
    assert "monitoring.run_log" in sql and "monitoring.dq_result" in sql
    assert sql.count("$id_run") >= 3
    assert "id_cycle" in sql                                     # étapes du même cycle


def test_monitoring_dashboard_lists_failed_tests_with_link():
    d = _dashboard("pipeline_monitoring.json")
    panel = next(p for p in d["panels"] if p["title"] == "Derniers tests en échec")
    links = json.dumps(panel)
    assert "/d/sportdata-diagnostic?var-id_run=" in links


def test_dashboards_reference_current_job_names():
    text = json.dumps(_dashboard("pipeline_monitoring.json"))
    assert "quality_soda" not in text
    assert "gold_publication" in text


def test_dashboards_provider_path_matches_image():
    doc = yaml.safe_load((GRAFANA / "provisioning" / "dashboards" / "dashboards.yml").read_text(encoding="utf-8"))
    path = doc["providers"][0]["options"]["path"]
    dockerfile = (GRAFANA / "Dockerfile").read_text(encoding="utf-8")
    assert f"COPY docker/grafana/dashboards/ {path}" in dockerfile


# ------------------------------------------------- synchronisation nocturne des fichiers RH
def test_missing_rh_sync_is_a_simple_warning(rules):
    rule = rules["sportdata-rh-sync-stale"]
    sql = _sql(rule)
    assert rule["title"] == "Synchronisation RH absente"
    # information non bloquante : avertissement, jamais critique
    assert rule["labels"] == {"severity": "warning", "type": "information"}
    assert "non bloquant" in rule["annotations"]["summary"]
    # « n'a pas tourné » : aucune exécution terminée (réussie ou non) de rh_loader depuis 26 h ;
    # une nuit sans modification des fichiers reste une exécution normale
    assert "job_name = 'rh_loader'" in sql and "ended_at IS NOT NULL" in sql
    threshold = next(d for d in rule["data"] if d["refId"] == "C")["model"]["conditions"][0]["evaluator"]
    assert threshold == {"type": "gt", "params": [26]}
    assert rule["noDataState"] == "OK"


def test_alert_when_no_verified_backup_for_26h(rules):
    rule = rules["sportdata-backup-stale"]
    sql = _sql(rule)
    assert rule["title"] == "Sauvegarde PostgreSQL absente"
    # seule une sauvegarde relue avec succès compte ; aucune sauvegarde (pas de ligne) = alerte
    assert "job_name = 'test_sauvegarde'" in sql and "status = 'success'" in sql
    assert rule["labels"]["severity"] == "critical"
    threshold = next(d for d in rule["data"] if d["refId"] == "C")["model"]["conditions"][0]["evaluator"]
    assert threshold == {"type": "gt", "params": [26]}
    assert rule["noDataState"] == "Alerting"


def test_monitoring_dashboard_shows_last_rh_sync_and_strava_events():
    titles = _panel_sql(_dashboard("pipeline_monitoring.json"))
    assert "rh_loader" in titles["Dernière synchronisation RH (h)"]
    assert "Dernier événement Strava traité (min)" in titles
    assert not [t for t in titles if "CDC" in t]
