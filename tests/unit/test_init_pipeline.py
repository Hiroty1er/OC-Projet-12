"""Initialisation de la plateforme : chaque étape est suivie de son test, arrêt au premier échec."""
import pandas as pd
import pytest

from sportdata.init_pipeline import InitOps, build_steps, build_sync_steps, check_activites, check_referentiels
from sportdata.monitoring.runs import MemoryRecorder
from sportdata.pipeline import CycleFailed, ValidationFailed, run_cycle

EXPECTED_ORDER = ["test_migrations", "rh_loader", "test_rh", "publication_referentiels", "test_referentiels",
                  "strava_topic",
                  "test_strava_topic", "generator_history", "test_activites", "saisie_activites", "test_saisie_activites",
                  "metabase_provision", "test_metabase"]
SYNC_ORDER = ["rh_loader", "test_rh", "publication_referentiels", "test_referentiels", "saisie_activites",
              "test_saisie_activites"]


def _ops(calls, fail_on=None):
    def op(name):
        def fn(*args, **kwargs):
            calls.append(name)
            if name == fail_on:
                raise ValidationFailed(f"{name} non conforme")
        return fn
    return InitOps(test_migrations=op("test_migrations"),
                   load_rh=op("rh_loader"), test_rh=op("test_rh"),
                   publish_referentiels=op("publication_referentiels"), test_referentiels=op("test_referentiels"),
                   setup_topic=op("strava_topic"), test_topic=op("test_strava_topic"),
                   generate_history=op("generator_history"), test_activites=op("test_activites"),
                   load_saisie=op("saisie_activites"), test_saisie=op("test_saisie_activites"),
                   provision_metabase=op("metabase_provision"), test_metabase=op("test_metabase"))


def test_each_step_is_followed_by_its_test():
    calls, rec = [], MemoryRecorder()
    result = run_cycle(rec, build_steps(_ops(calls)))
    assert result.ok
    assert calls == EXPECTED_ORDER
    assert [r["job_name"] for r in rec.runs] == EXPECTED_ORDER
    assert len({r["id_cycle"] for r in rec.runs}) == 1


def test_failed_test_stops_initialisation():
    calls, rec = [], MemoryRecorder()
    result = run_cycle(rec, build_steps(_ops(calls, fail_on="test_rh")))
    assert calls == ["test_migrations", "rh_loader", "test_rh"]   # l'historique n'est pas généré
    assert rec.runs[-1]["status"] == "failed"
    with pytest.raises(CycleFailed):
        result.raise_for_failure()


# --------------------------------------------------------------- test_referentiels
def _salaries(n=3):
    return pd.DataFrame({"id_salarie": range(1, n + 1), "salaire_brut": [30000] * n,
                         "business_unit": ["R&D"] * n})


def _sports():
    return pd.DataFrame({"id_sport": [1, 2], "libelle": ["Course à pied", "Tennis"], "avec_distance": [True, False]})


def test_referentiels_conformes():
    assert check_referentiels(_salaries(), _sports(), nb_salaries_source=3, nb_sports_source=2) == []


def test_referentiels_incomplets_ou_incoherents():
    sal = pd.concat([_salaries(), _salaries(1)])                 # doublon
    sal.loc[0, "salaire_brut"] = 0
    issues = check_referentiels(sal, _sports().iloc[:1], nb_salaries_source=5, nb_sports_source=2)
    text = " | ".join(issues)
    assert "4 salariés dans le référentiel, 5 en source" in text
    assert "doublon" in text
    assert "salaire" in text
    assert "1 sports dans le référentiel, 2 en source" in text


def test_referentiel_sans_donnees_personnelles():
    sal = _salaries().assign(adresse_domicile="1 rue X", date_naissance="1990-01-01")
    issues = check_referentiels(sal, _sports(), nb_salaries_source=3, nb_sports_source=2)
    assert any("données personnelles" in i for i in issues)


# ------------------------------------------------------------------ test_activites
def test_activites_conformes():
    assert check_activites(nb_messages=30000, nb_produits=30000, contract_issues=[], api_mode=False) == []
    assert check_activites(nb_messages=30500, nb_produits=0, contract_issues=[], api_mode=False) == []   # rejeu


def test_activites_manquantes_ou_hors_contrat():
    issues = " | ".join(check_activites(nb_messages=10, nb_produits=12, contract_issues=["a1 : distance invalide"],
                                        api_mode=False))
    assert "10 messages dans le topic, 12 publiés" in issues and "a1 : distance invalide" in issues
    assert any("vide" in i for i in check_activites(0, 0, [], api_mode=False))


def test_topic_vide_accepte_en_mode_api_strava():
    # mode API réelle : le collecteur alimente le topic au fil des consentements
    assert check_activites(0, 0, [], api_mode=True) == []


# --------------------------------------------- synchronisation nocturne RH / Sport
def test_sync_cycle_reloads_rh_files_then_tests():
    calls, rec = [], MemoryRecorder()
    assert run_cycle(rec, build_sync_steps(_ops(calls))).ok
    assert calls == SYNC_ORDER          # fichiers RH / Sport, puis saisie manuelle des activités


def test_failed_sync_stops_at_the_failing_test():
    calls = []
    result = run_cycle(MemoryRecorder(), build_sync_steps(_ops(calls, fail_on="test_rh")))
    assert calls == ["rh_loader", "test_rh"] and not result.ok
    # des données RH refusées par test_rh ne sont jamais publiées pour Spark (référentiels MinIO)
    assert "publication_referentiels" not in calls


def test_referentiel_compare_aux_seuls_salaries_presents_dans_le_fichier():
    from sportdata.init_pipeline import NB_SALARIES_PRESENTS_SQL
    assert "WHERE present_dans_fichier" in NB_SALARIES_PRESENTS_SQL


# ------------------------------------------------------- migrations (avant le cycle)
def test_migration_files_are_ordered_per_database(tmp_path):
    from sportdata.init_pipeline import migration_files
    for db, names in {"sport_source": ["002_b.sql", "001_a.sql"], "dwh": ["001_x.sql"]}.items():
        (tmp_path / db).mkdir()
        for n in names:
            (tmp_path / db / n).write_text("SELECT 1;")
    (tmp_path / "dwh" / "notes.txt").write_text("ignoré")
    assert [(db, f.name) for db, f in migration_files(tmp_path)] == [
        ("sport_source", "001_a.sql"), ("sport_source", "002_b.sql"), ("dwh", "001_x.sql")]


def test_apply_migrations_runs_each_file_in_its_database(tmp_path):
    from sportdata.init_pipeline import apply_migrations
    (tmp_path / "dwh").mkdir()
    (tmp_path / "dwh" / "001_x.sql").write_text("CREATE TABLE t();")
    executed = []

    class Conn:
        def __init__(self, db): self.db = db
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def execute(self, sql): executed.append((self.db, sql))

    apply_migrations(tmp_path, connect_fn=Conn)
    assert executed == [("dwh", "CREATE TABLE t();")]


def test_check_migrations_reports_missing_objects():
    from sportdata.init_pipeline import REQUIRED_OBJECTS, check_migrations
    assert check_migrations(set(REQUIRED_OBJECTS)) == []
    issues = check_migrations(set(REQUIRED_OBJECTS) - {"monitoring.run_log"})
    assert issues == ["objet absent après migration : monitoring.run_log"]


def test_failed_migration_stops_before_any_step():
    from sportdata.init_pipeline import main
    calls, rec = [], MemoryRecorder()

    def broken():
        raise RuntimeError("syntax error at or near")
    assert main(migrate=broken, recorder=rec, ops=_ops(calls)) == 1
    assert calls == [] and rec.runs == []


def test_main_runs_migrations_then_cycle():
    from sportdata.init_pipeline import main
    calls, rec = [], MemoryRecorder()
    assert main(migrate=lambda: calls.append("migrations"), recorder=rec, ops=_ops(calls)) == 0
    assert calls == ["migrations"] + EXPECTED_ORDER


# ------------------------------------------------------------------- test_metabase
DATABASE_OK = {"engine": "postgres", "details": {"dbname": "dwh", "user": "bi_reader",
                                                 "schema-filters-patterns": "gold"}}


def _dashboard(n):
    return {"name": "Avantages sportifs", "dashcards": [{"card_id": i} for i in range(n)]}


def test_metabase_conforme():
    from sportdata.init_pipeline import check_metabase
    assert check_metabase(_dashboard(3), DATABASE_OK, expected_cards=3) == []


def test_metabase_carte_manquante_ou_source_non_lecture_seule():
    from sportdata.init_pipeline import check_metabase
    db = {"engine": "postgres", "details": {"dbname": "dwh", "user": "sd_admin", "schema-filters-patterns": "gold"}}
    issues = " | ".join(check_metabase(_dashboard(2), db, expected_cards=3))
    assert "2 cartes sur le tableau de bord, 3 attendues" in issues
    assert "bi_reader" in issues


# ------------------------------- point 5 : mot de passe administrateur limité aux migrations
def test_admin_password_is_removed_before_the_cycle(monkeypatch):
    import os

    from sportdata.init_pipeline import main
    monkeypatch.setenv("POSTGRES_PASSWORD", "secret-admin")
    seen = []
    ops = _ops([])
    ops.load_rh = lambda ctx: seen.append(os.environ.get("POSTGRES_PASSWORD"))
    assert main(migrate=lambda: None, recorder=MemoryRecorder(), ops=ops) == 0
    assert seen == [None]


def test_admin_password_is_removed_even_if_migrations_fail(monkeypatch):
    import os

    from sportdata.init_pipeline import main
    monkeypatch.setenv("POSTGRES_PASSWORD", "secret-admin")

    def broken():
        raise RuntimeError("syntax error")
    assert main(migrate=broken, recorder=MemoryRecorder(), ops=_ops([])) == 1
    assert "POSTGRES_PASSWORD" not in os.environ


# ---------------------------------------------- démon : synchronisation quotidienne à 4 h
from datetime import datetime, timedelta  # noqa: E402
from zoneinfo import ZoneInfo  # noqa: E402

PARIS = ZoneInfo("Europe/Paris")


@pytest.mark.parametrize("now, expected", [
    (datetime(2026, 11, 14, 3, 59, tzinfo=PARIS), datetime(2026, 11, 14, 4, 0, tzinfo=PARIS)),
    (datetime(2026, 11, 14, 4, 0, tzinfo=PARIS), datetime(2026, 11, 15, 4, 0, tzinfo=PARIS)),
    (datetime(2026, 11, 14, 18, 0, tzinfo=PARIS), datetime(2026, 11, 15, 4, 0, tzinfo=PARIS)),
    # passage à l'heure d'été (nuit du 28 au 29 mars 2026) : 4 h locale reste 4 h locale
    (datetime(2026, 3, 28, 22, 0, tzinfo=PARIS), datetime(2026, 3, 29, 4, 0, tzinfo=PARIS)),
])
def test_next_run(now, expected):
    from sportdata.init_pipeline import next_run
    nxt = next_run(now, "04:00")
    assert nxt == expected and nxt.utcoffset() == expected.utcoffset()


def test_next_run_rejects_invalid_time():
    from sportdata.init_pipeline import next_run
    with pytest.raises(ValueError):
        next_run(datetime(2026, 11, 14, tzinfo=PARIS), "25:00")


class Clock:
    def __init__(self, start):
        self.t = start

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.t += timedelta(seconds=seconds)


def test_daemon_syncs_every_night_at_sync_time():
    from sportdata.init_pipeline import run_daemon
    clock, events = Clock(datetime(2026, 11, 14, 10, 0, tzinfo=PARIS)), []
    run_daemon("04:00", init_ok=True, run_init=lambda: events.append("init") or True,
               run_sync=lambda: events.append(("sync", clock.now())) or True,
               now_fn=clock.now, sleep_fn=clock.sleep, should_stop=lambda: len(events) >= 2)
    assert events == [("sync", datetime(2026, 11, 15, 4, 0, tzinfo=PARIS)),
                      ("sync", datetime(2026, 11, 16, 4, 0, tzinfo=PARIS))]


def test_daemon_retries_full_init_when_startup_failed():
    from sportdata.init_pipeline import run_daemon
    clock, events = Clock(datetime(2026, 11, 14, 10, 0, tzinfo=PARIS)), []
    results = iter([False, True])
    run_daemon("04:00", init_ok=False, run_init=lambda: events.append("init") or next(results),
               run_sync=lambda: events.append("sync") or True,
               now_fn=clock.now, sleep_fn=clock.sleep, should_stop=lambda: len(events) >= 3)
    assert events == ["init", "init", "sync"]          # nouvel essai la nuit suivante, puis synchronisation


def test_daemon_keeps_running_after_a_failed_sync():
    from sportdata.init_pipeline import run_daemon
    clock, events = Clock(datetime(2026, 11, 14, 10, 0, tzinfo=PARIS)), []
    run_daemon("04:00", init_ok=True, run_init=lambda: True, run_sync=lambda: events.append("sync") or False,
               now_fn=clock.now, sleep_fn=clock.sleep, should_stop=lambda: len(events) >= 2)
    assert events == ["sync", "sync"]                   # un échec nocturne n'arrête pas le démon


def test_daemon_backs_up_every_night_even_after_a_failed_sync():
    # la sauvegarde ne dépend pas du succès de la synchronisation (ni de l'initialisation)
    from sportdata.init_pipeline import run_daemon
    clock, events = Clock(datetime(2026, 11, 14, 10, 0, tzinfo=PARIS)), []
    run_daemon("04:00", init_ok=True, run_init=lambda: True, run_sync=lambda: events.append("sync") or False,
               run_backup=lambda: events.append("sauvegarde") or True,
               now_fn=clock.now, sleep_fn=clock.sleep, should_stop=lambda: len(events) >= 4)
    assert events == ["sync", "sauvegarde", "sync", "sauvegarde"]
    events.clear()
    run_daemon("04:00", init_ok=False, run_init=lambda: events.append("init") or False,
               run_sync=lambda: True, run_backup=lambda: events.append("sauvegarde") or True,
               now_fn=clock.now, sleep_fn=clock.sleep, should_stop=lambda: len(events) >= 2)
    assert events == ["init", "sauvegarde"]


def test_cli_backup_runs_only_the_backup_cycle():
    from sportdata.init_pipeline import cli
    calls = []
    ops = _ops(calls)
    ops.backup, ops.test_backup = (lambda ctx: calls.append("sauvegarde")), (lambda ctx: calls.append("test_sauvegarde"))
    assert cli(["--backup"], recorder=MemoryRecorder(), ops=ops, migrate=lambda: calls.append("migr")) == 0
    assert calls == ["sauvegarde", "test_sauvegarde"]


def test_daemon_stops_promptly_on_sigterm():
    from sportdata.init_pipeline import run_daemon
    clock, sleeps = Clock(datetime(2026, 11, 14, 10, 0, tzinfo=PARIS)), []

    def sleep(s):
        sleeps.append(s)
        clock.sleep(s)
    run_daemon("04:00", init_ok=True, run_init=lambda: True, run_sync=lambda: True, now_fn=clock.now,
               sleep_fn=sleep, should_stop=lambda: len(sleeps) >= 1)
    assert sleeps and max(sleeps) <= 60                 # attente découpée : arrêt rapide du conteneur


def test_main_writes_health_marker(tmp_path, monkeypatch):
    from sportdata.init_pipeline import main
    marker = tmp_path / "sportdata-init.ok"
    monkeypatch.setenv("INIT_MARKER", str(marker))
    assert main(migrate=lambda: None, recorder=MemoryRecorder(), ops=_ops([])) == 0
    assert marker.exists()
    assert main(migrate=lambda: None, recorder=MemoryRecorder(), ops=_ops([], fail_on="test_rh")) == 1
    assert not marker.exists()                          # healthcheck en échec après une init ratée


def test_cli_sync_runs_only_the_sync_cycle(monkeypatch):
    import os
    from sportdata.init_pipeline import cli
    monkeypatch.setenv("POSTGRES_PASSWORD", "secret-admin")
    calls = []
    assert cli(["--sync"], recorder=MemoryRecorder(), ops=_ops(calls), migrate=lambda: calls.append("migr")) == 0
    assert calls == SYNC_ORDER
    assert "POSTGRES_PASSWORD" not in os.environ        # inutile à la synchronisation


def test_cli_once_runs_init_and_exits(tmp_path, monkeypatch):
    from sportdata.init_pipeline import cli
    monkeypatch.setenv("INIT_MARKER", str(tmp_path / "ok"))
    calls = []
    assert cli(["--once"], recorder=MemoryRecorder(), ops=_ops(calls), migrate=lambda: calls.append("migr")) == 0
    assert calls == ["migr"] + EXPECTED_ORDER


def test_daemon_retry_reapplies_failed_migrations_with_admin_password(monkeypatch):
    import os
    from sportdata import init_pipeline
    monkeypatch.setenv("POSTGRES_PASSWORD", "secret-admin")
    seen, attempts = [], iter([RuntimeError("base indisponible"), None])

    def migrate():
        seen.append(os.environ.get("POSTGRES_PASSWORD"))
        err = next(attempts)
        if err:
            raise err

    def fake_daemon(sync_time, init_ok, run_init, run_sync, **kw):
        assert init_ok is False
        assert run_init() is True                        # nouvel essai : migrations rejouées
    monkeypatch.setattr(init_pipeline, "run_daemon", fake_daemon)
    init_pipeline.cli([], recorder=MemoryRecorder(), ops=_ops([]), migrate=migrate)
    assert seen == ["secret-admin", "secret-admin"]
    assert "POSTGRES_PASSWORD" not in os.environ


def test_daemon_retry_skips_migrations_already_applied(monkeypatch):
    from sportdata import init_pipeline
    calls = []

    def fake_daemon(sync_time, init_ok, run_init, run_sync, **kw):
        assert init_ok is False
        run_init()
    monkeypatch.setattr(init_pipeline, "run_daemon", fake_daemon)
    init_pipeline.cli([], recorder=MemoryRecorder(), ops=_ops(calls, fail_on="test_metabase"),
                      migrate=lambda: calls.append("migr"))
    assert calls.count("migr") == 1                      # le cycle a échoué après les migrations


def test_staging_check_does_not_require_access_to_the_staging_schema():
    # app_writer n'a aucun droit sur gold_staging : to_regclass y échouerait (permission denied)
    from sportdata.init_pipeline import REQUIRED_OBJECTS
    db, sql = REQUIRED_OBJECTS["gold_staging.avantage_salarie"]
    assert db == "dwh" and "to_regclass" not in sql and "pg_namespace" in sql


def test_referentiel_sans_nom_ni_prenom():
    # pseudonymisation : en aval de la base source, les salariés ne sont identifiés que par leur ID
    sal = _salaries().assign(nom="Mendes", prenom="Juliette")
    issues = " | ".join(check_referentiels(sal, _sports(), nb_salaries_source=3, nb_sports_source=2))
    assert "nom" in issues and "prenom" in issues


def test_migrations_check_that_gold_has_no_name_columns():
    from sportdata.init_pipeline import REQUIRED_OBJECTS
    db, sql = REQUIRED_OBJECTS["gold sans nom ni prénom"]
    assert db == "dwh" and "'nom'" in sql and "'prenom'" in sql and "NOT EXISTS" in sql
