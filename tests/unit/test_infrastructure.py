"""Exploitation 100 % docker compose : code copié dans les images, tests intégrés, migrations, .env documenté."""
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SOURCE_DIRS = ("./src", "./spark_jobs", "./tests", "./quality", "./docs/tools", "./docker/")


@pytest.fixture(scope="module")
def compose():
    return yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def services(compose):
    return compose["services"]


def test_no_makefile():
    assert not (ROOT / "Makefile").exists()


def test_no_source_code_mounted_in_containers(services):
    for name, svc in services.items():
        for vol in svc.get("volumes", []):
            src = vol.split(":")[0] if isinstance(vol, str) else vol.get("source", "")
            assert not src.startswith(SOURCE_DIRS), f"{name} monte {src} : le code doit être copié dans l'image"


def test_periodic_quality_service_replaced_by_pipeline_tests(services):
    assert "quality" not in services


def test_tool_services_are_in_tools_profile(services):
    for name in ("live", "test-e2e", "quality-check", "sample", "capture"):
        assert services[name]["profiles"] == ["tools"], name


def test_single_init_container_replaces_former_ones(services):
    init = services["init"]
    assert init["container_name"] == "sportdata-init"
    for old in ("db-migrate", "app-init", "bi-init"):
        assert old not in services, f"{old} doit être remplacé par sportdata-init"
    assert {"postgres", "minio", "redpanda"} <= set(init["depends_on"])


def test_init_stays_up_for_nightly_sync_and_reports_health(services):
    init = services["init"]
    assert init["restart"] == "unless-stopped"
    assert init["entrypoint"] == ["python", "-m", "sportdata.init_pipeline"]
    hc = init["healthcheck"]
    assert "/tmp/sportdata-init.ok" in " ".join(hc["test"])
    # le démarrage couvre l'attente de Metabase (METABASE_WAIT_SECONDS, 900 s par défaut)
    assert _seconds(hc["start_period"].replace("m", "")) * (60 if hc["start_period"].endswith("m") else 1) > 900
    for svc in ("spark", "slack-notifier"):
        assert services[svc]["depends_on"]["init"] == {"condition": "service_healthy"}, svc
    assert init["environment"]["SYNC_TIME"] == "${SYNC_TIME:-04:00}"


def test_no_more_debezium_nor_cdc(services):
    text = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "debezium" not in services and "DEBEZIUM" not in text and "KAFKACONNECT" not in text
    assert "wal_level=logical" not in text
    assert not (ROOT / "docker/debezium").exists()
    assert "docker/debezium" not in (ROOT / "docker/app/Dockerfile").read_text()
    assert "debezium" not in (ROOT / "docker/postgres/init/00_roles_databases.sh").read_text()
    assert "DEBEZIUM" not in (ROOT / ".env.example").read_text()


def test_every_compose_variable_is_documented_in_env_example():
    used = set(re.findall(r"\$\{([A-Z0-9_]+)", (ROOT / "docker-compose.yml").read_text(encoding="utf-8")))
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    documented = set(re.findall(r"^([A-Z0-9_]+)=", example, flags=re.M))
    assert used - {"COMPOSE_PROJECT_NAME"} <= documented, used - documented


def test_env_example_has_no_secret_and_comments_each_variable():
    lines = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines):
        m = re.match(r"^([A-Z0-9_]*(PASSWORD|SECRET|KEY))=(.*)$", line)
        if m:
            assert m.group(3) == "", f"{m.group(1)} doit être vide dans le modèle"
        if re.match(r"^[A-Z0-9_]+=", line):
            assert lines[i - 1].startswith("#"), f"variable sans commentaire : {line}"


@pytest.mark.parametrize("dockerfile, test_cmd", [
    ("docker/app/Dockerfile", "pytest -q tests/unit"),
    ("docker/spark/Dockerfile", "pytest -q tests/spark"),
])
def test_tests_run_at_image_build(dockerfile, test_cmd):
    text = (ROOT / dockerfile).read_text(encoding="utf-8")
    assert re.search(r"^RUN .*" + re.escape(test_cmd), text, flags=re.M)


def test_scripts_are_copied_into_their_images():
    assert "COPY docker/capture/capture_dashboards.py" in (ROOT / "docker/capture/Dockerfile").read_text()
    assert "COPY docker/sample/" in (ROOT / "docker/sample/Dockerfile").read_text()
    assert "COPY docker/postgres/migrations/" in (ROOT / "docker/app/Dockerfile").read_text()
    assert "COPY docker/postgres/migrations" not in (ROOT / "docker/postgres/Dockerfile").read_text()
    assert not (ROOT / "docker/postgres/migrate.sh").exists()


# ------------------------------------------------------------------- migrations
def _migrations(db):
    return "\n".join(p.read_text(encoding="utf-8")
                     for p in sorted((ROOT / "docker/postgres/migrations" / db).glob("*.sql")))


def test_dwh_migration_adds_run_logs_and_links():
    sql = _migrations("dwh")
    assert "CREATE TABLE IF NOT EXISTS monitoring.run_log" in sql
    assert "ADD COLUMN IF NOT EXISTS id_cycle" in sql
    assert "ADD COLUMN IF NOT EXISTS id_run" in sql
    assert re.search(r"GRANT SELECT ON monitoring\.run_log TO grafana_reader", sql)


def test_source_migration_moves_activities_to_redpanda():
    sql = _migrations("sport_source")
    for stmt in ("DROP PUBLICATION IF EXISTS dbz_publication", "pg_drop_replication_slot",
                 "DROP FUNCTION IF EXISTS sport.nb_activites()", "DROP TABLE IF EXISTS sport.activite",
                 "DROP CONSTRAINT IF EXISTS notification_slack_id_activite_fkey",
                 "ALTER COLUMN id_activite TYPE TEXT"):
        assert stmt in sql, stmt
    # la suppression de sport.activite intervient après celle de la clé étrangère
    assert sql.index("DROP CONSTRAINT IF EXISTS notification_slack_id_activite_fkey") < \
        sql.index("DROP TABLE IF EXISTS sport.activite")


def test_source_migration_adds_rh_history_append_only_and_params():
    sql = _migrations("sport_source")
    assert "CREATE TABLE IF NOT EXISTS rh.salarie_historique" in sql
    assert "ADD COLUMN IF NOT EXISTS present_dans_fichier" in sql and "ADD COLUMN IF NOT EXISTS vu_le" in sql
    # ajout seul : le rôle applicatif peut insérer et lire l'historique, jamais le modifier ni le supprimer
    assert "GRANT SELECT, INSERT ON rh.salarie_historique TO app_writer" in sql
    assert "REVOKE UPDATE, DELETE, TRUNCATE ON rh.salarie_historique FROM app_writer" in sql
    assert "'taux_min_jours_trajet'" in sql and "ON CONFLICT DO NOTHING" in sql
    assert "CREATE TABLE IF NOT EXISTS sport.strava_consentement" in sql


def test_fresh_install_schema_matches_migrations():
    init = (ROOT / "docker/postgres/init/sql/sport_source.sql").read_text(encoding="utf-8")
    assert "CREATE TABLE sport.activite" not in init and "PUBLICATION" not in init and "debezium" not in init
    for obj in ("rh.salarie_historique", "present_dans_fichier", "sport.strava_consentement",
                "'taux_min_jours_trajet'"):
        assert obj in init, obj
    dwh = (ROOT / "docker/postgres/init/sql/dwh.sql").read_text(encoding="utf-8")
    for obj in ("gold.trajet_mensuel", "nb_mois_trajet_conformes", "nb_trajets_12m"):
        assert obj in dwh, obj


def test_migrations_are_rerunnable_on_a_fresh_install():
    # appliquées à chaque démarrage, y compris sur un volume créé avec le schéma courant
    sql = _migrations("sport_source")
    assert "sport.activite $$" not in sql          # plus de fonction dépendant de la table supprimée


def test_dwh_migration_adds_commute_gold_tables():
    sql = _migrations("dwh")
    assert "CREATE TABLE IF NOT EXISTS gold.trajet_mensuel" in sql
    assert "ADD COLUMN IF NOT EXISTS nb_mois_trajet_conformes" in sql
    assert "ADD COLUMN IF NOT EXISTS taux_jours_trajet_moyen" in sql
    assert sql.count("ADD COLUMN IF NOT EXISTS nb_trajets_12m") == 2          # kpi_global et kpi_historique
    assert re.search(r"GRANT SELECT ON gold\.trajet_mensuel TO bi_reader", sql)


def test_dwh_migration_adds_gold_staging_for_atomic_publication():
    sql = _migrations("dwh")
    assert "CREATE SCHEMA IF NOT EXISTS gold_staging" in sql
    for table in ("avantage_salarie", "kpi_global", "activite_mensuelle", "trajet_mensuel"):
        assert f"CREATE TABLE IF NOT EXISTS gold_staging.{table} (LIKE gold.{table})" in sql, table
    assert "GRANT USAGE ON SCHEMA gold_staging TO spark_etl" in sql
    # le staging n'est jamais lisible par Metabase
    assert not re.search(r"gold_staging[^;]*TO[^;]*bi_reader", sql)


def test_init_backs_up_postgres_to_a_host_directory(services):
    init = services["init"]
    assert any(v.endswith(":/backups") for v in init["volumes"])
    for var in ("BACKUP_PASSWORD", "BACKUP_DIR", "BACKUP_RETENTION_DAYS"):
        assert var in init["environment"], var
    # pg_dump / pg_restore (client >= serveur PostgreSQL 16) dans l'image du pipeline
    dockerfile = (ROOT / "docker/app/Dockerfile").read_text()
    server = re.search(r"FROM postgres:(\d+)", (ROOT / "docker/postgres/Dockerfile").read_text()).group(1)
    # client de la MÊME version majeure que le serveur : sinon pg_restore du serveur ne lit pas les dumps
    assert f"postgresql-client-{server}" in dockerfile


def test_backups_are_neither_versioned_nor_copied_into_images():
    if not (ROOT / ".gitignore").exists():
        pytest.skip("fichiers .gitignore / .dockerignore absents de l'image")
    assert "backups/" in (ROOT / ".dockerignore").read_text() and "backups/*" in (ROOT / ".gitignore").read_text()


def test_env_example_no_longer_advises_destroying_volumes_to_change_passwords():
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert "ALTER ROLE" in example
    assert "impose « docker compose down -v »" not in example


def test_gold_tables_are_pseudonymised():
    sql = _migrations("dwh")
    for schema in ("gold", "gold_staging"):
        for table in ("avantage_salarie", "trajet_mensuel"):
            assert re.search(rf"ALTER TABLE {schema}\.{table}\s+DROP COLUMN IF EXISTS nom,\s+DROP COLUMN IF EXISTS prenom", sql), \
                (schema, table)
    # installation neuve : aucune colonne nominative dans les tables gold
    for path in ("docker/postgres/init/sql/dwh.sql", "docker/postgres/migrations/dwh/002_gold_trajets.sql"):
        text = (ROOT / path).read_text(encoding="utf-8")
        assert not re.search(r"^\s+(nom|prenom)\s+TEXT", text, re.M), path


# ------------------------------------------------------- administration PostgreSQL
def test_adminer_administers_postgres_locally(services):
    adm = services["adminer"]
    assert re.fullmatch(r"adminer:\d+\.\d+\.\d+", adm["image"])          # version figée
    assert adm["ports"] == ["127.0.0.1:8082:8080"]                         # exposé en local uniquement
    assert adm["environment"]["ADMINER_DEFAULT_SERVER"] == "postgres"
    assert adm["depends_on"]["postgres"] == {"condition": "service_healthy"}
    assert "profiles" not in adm                                           # démarre avec la plateforme


# ------------------------------------------------- point 1 : attente de Metabase par l'init
def _seconds(value):
    return int(str(value).rstrip("s"))


def test_init_starts_metabase_without_waiting_for_it(services):
    # « run --rm init » démarre Metabase s'il est arrêté, sans bloquer les étapes 0 à 3
    assert services["init"]["depends_on"]["metabase"] == {"condition": "service_started"}


def test_init_waits_longer_for_metabase_than_its_healthcheck(services):
    hc = services["metabase"]["healthcheck"]
    budget = _seconds(hc["interval"]) * hc["retries"]
    default = re.fullmatch(r"\$\{METABASE_WAIT_SECONDS:-(\d+)\}", services["init"]["environment"]["METABASE_WAIT_SECONDS"])
    assert default and int(default.group(1)) > budget


# ------------------------------------------------- mise en production Strava (.env uniquement)
def test_strava_api_mode_only_needs_env_variables(services):
    col = services["strava-collector"]
    assert col["command"] == ["python", "-m", "sportdata.strava.api"]
    assert "profiles" not in col and col["restart"] == "unless-stopped"   # démarre toujours, inactif sans client
    for var in ("STRAVA_CLIENT_ID", "STRAVA_CLIENT_SECRET", "STRAVA_POLL_SECONDS"):
        assert var in col["environment"], var
    assert col["depends_on"]["init"] == {"condition": "service_healthy"}
    enroll = services["strava-enroll"]
    assert enroll["profiles"] == ["tools"]
    assert enroll["entrypoint"] == ["python", "-m", "sportdata.strava.api", "enroll"]
    assert "STRAVA_REDIRECT_URI" in enroll["environment"]
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert "strava-enroll" in example and "consentement" in example


# ------------------------------------------------- correctifs issus de l'analyse des logs
def test_spark_knows_whether_strava_source_is_simulated(services):
    assert services["spark"]["environment"]["STRAVA_CLIENT_ID"] == "${STRAVA_CLIENT_ID:-}"


def test_metabase_sessions_are_signed_and_ai_features_disabled(services):
    env = services["metabase"]["environment"]
    assert env["MB_SESSION_SECRET_KEY"] == "${MB_SESSION_SECRET_KEY:-}"
    assert env["MB_AI_FEATURES_ENABLED"] == "false"     # aucun fournisseur LLM : tâches Metabot en erreur
    assert env["MB_METABOT_ENABLED"] == "false"
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert "MB_SESSION_SECRET_KEY=" in example and "openssl rand" in example


def test_third_party_images_are_pinned(services):
    for name, svc in services.items():
        image = svc.get("image", "")
        if image and "build" not in svc:
            assert not image.endswith(":latest") and (":" in image or "@sha256:" in image), \
                f"{name} : image non figée ({image})"
