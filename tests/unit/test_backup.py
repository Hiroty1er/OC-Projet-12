"""Sauvegarde nocturne de PostgreSQL (pg_dump) et son test : la base finale doit pouvoir être reconstruite."""
import json
from datetime import datetime

import pytest

from sportdata import backup
from sportdata.init_pipeline import InitOps, build_backup_steps
from sportdata.monitoring.runs import MemoryRecorder, RunContext
from sportdata.pipeline import ValidationFailed, run_cycle


def test_all_three_databases_are_dumped_including_metabase():
    assert backup.DATABASES == ("sport_source", "dwh", "metabase")
    # données qui n'existent nulle part ailleurs : paramètres modifiés, historique RH, consentements, KPI
    assert {"param.parametre", "rh.salarie_historique", "sport.strava_consentement"} <= set(
        backup.KEY_TABLES["sport_source"])
    assert "gold.kpi_historique" in backup.KEY_TABLES["dwh"]


def test_pg_dump_command_uses_custom_format_and_backup_role():
    cmd = backup.dump_command("dwh", "/backups/x/dwh.dump", host="postgres", port="5432")
    assert cmd[0] == "pg_dump" and "-Fc" in cmd
    assert cmd[cmd.index("-U") + 1] == "sd_backup" and cmd[cmd.index("-d") + 1] == "dwh"
    assert cmd[cmd.index("-f") + 1] == "/backups/x/dwh.dump"


def _fake_dump(cmd, **kw):
    out = cmd[cmd.index("-f") + 1]
    with open(out, "wb") as f:
        f.write(b"PGDMP" + cmd[cmd.index("-d") + 1].encode())

    class R:
        returncode, stderr = 0, ""
    return R()


def _raw_dir(tmp_path, names=("donnees_rh.xlsx", "donnees_sportives.xlsx", "saisie_activites_rh.xlsx")):
    raw = tmp_path / "raw"
    raw.mkdir()
    for n in names:
        (raw / n).write_bytes(b"PK" + n.encode())
    (raw / ".gitkeep").write_text("")
    return raw


def test_backup_writes_dumps_and_manifest_atomically(tmp_path):
    now = datetime(2026, 11, 30, 4, 10)
    ctx = RunContext("sauvegarde")
    root = tmp_path / "backups"
    target = backup.run_backup(ctx, root, now=now, runner=_fake_dump,
                               count_fn=lambda db, table: 7, versions=(16, 16), raw_dir=_raw_dir(tmp_path))
    assert target.name == "20261130-0410"
    assert not list(root.glob("*.partial"))          # jamais de sauvegarde à moitié écrite visible
    manifest = json.loads((target / "manifest.json").read_text())
    assert sorted(manifest["dumps"]) == ["dwh", "metabase", "sport_source"]
    assert manifest["dumps"]["dwh"]["sha256"] and manifest["dumps"]["dwh"]["taille"] > 0
    assert manifest["lignes"]["sport_source"]["param.parametre"] == 7
    assert ctx.rows_out == 3
    # données RH sensibles : dossier et fichiers lisibles par leur seul propriétaire
    assert oct(target.stat().st_mode & 0o777) == "0o700"
    assert {oct(f.stat().st_mode & 0o777) for f in target.rglob("*") if f.is_file()} == {"0o600"}


def test_backup_includes_the_rh_excel_files(tmp_path):
    # les fichiers Excel RH (sources des données RH et de la saisie) sont indispensables au PRA
    target = backup.run_backup(RunContext("sauvegarde"), tmp_path / "backups", now=datetime(2026, 11, 30, 4, 10),
                               runner=_fake_dump, count_fn=lambda db, t: 7, versions=(16, 16),
                               raw_dir=_raw_dir(tmp_path))
    manifest = json.loads((target / "manifest.json").read_text())
    assert sorted(manifest["fichiers"]) == ["donnees_rh.xlsx", "donnees_sportives.xlsx", "saisie_activites_rh.xlsx"]
    assert (target / "fichiers_rh" / "donnees_rh.xlsx").read_bytes() == b"PKdonnees_rh.xlsx"
    assert manifest["fichiers"]["donnees_rh.xlsx"]["sha256"] == backup.sha256(target / "fichiers_rh" / "donnees_rh.xlsx")
    assert oct((target / "fichiers_rh").stat().st_mode & 0o777) == "0o700"


def test_failed_dump_leaves_no_backup(tmp_path):
    def broken(cmd, **kw):
        class R:
            returncode, stderr = 1, "FATAL: password authentication failed"
        return R()
    with pytest.raises(RuntimeError, match="password authentication failed"):
        backup.run_backup(RunContext("sauvegarde"), tmp_path, now=datetime(2026, 11, 30), runner=broken,
                          count_fn=lambda db, t: 1, versions=(16, 16), raw_dir=tmp_path / "absent")
    assert list(tmp_path.iterdir()) == []


def test_rotation_keeps_recent_backups_and_never_the_last_ones(tmp_path):
    for name in ("20261101-0400", "20261120-0400", "20261129-0400", "20261130-0400", "notes"):
        (tmp_path / name).mkdir()
    removed = backup.rotate(tmp_path, retention_days=14, now=datetime(2026, 11, 30, 5, 0))
    assert [p.name for p in removed] == ["20261101-0400"]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["20261120-0400", "20261129-0400", "20261130-0400", "notes"]
    # même trop anciennes, les 3 dernières sauvegardes sont conservées
    backup.rotate(tmp_path, retention_days=0, now=datetime(2027, 6, 1))
    assert sorted(p.name for p in tmp_path.iterdir()) == ["20261120-0400", "20261129-0400", "20261130-0400", "notes"]


MANIFEST = {"versions": {"pg_dump": 16, "serveur": 16}, "dumps": {db: {"fichier": f"{db}.dump", "sha256": "abc", "taille": 10} for db in backup.DATABASES},
            "lignes": {"sport_source": {"param.parametre": 9, "rh.salarie": 161, "rh.salarie_historique": 170,
                                        "sport.strava_consentement": 0},
                       "dwh": {"gold.kpi_historique": 40, "gold.avantage_salarie": 161}},
            "fichiers": {n: {"sha256": "x" + n, "taille": 10}
                         for n in ("donnees_rh.xlsx", "donnees_sportives.xlsx", "saisie_activites_rh.xlsx")}}
LISTING = {db: "" for db in backup.DATABASES}
LISTING["sport_source"] = "\n".join(f"1; 0 0 TABLE DATA {t.replace('.', ' ')} sd_admin"
                                    for t in backup.KEY_TABLES["sport_source"])
LISTING["dwh"] = "\n".join(f"1; 0 0 TABLE DATA {t.replace('.', ' ')} sd_admin" for t in backup.KEY_TABLES["dwh"])
LISTING["metabase"] = "1; 0 0 TABLE DATA public report_dashboard metabase_app"
SHA = {**{db: "abc" for db in backup.DATABASES},
       **{f"fichiers_rh/{n}": "x" + n for n in ("donnees_rh.xlsx", "donnees_sportives.xlsx", "saisie_activites_rh.xlsx")}}


def test_backup_check_conforme():
    assert backup.check_backup(MANIFEST, LISTING, SHA) == []


def test_backup_check_detects_corruption_missing_tables_and_empty_parameters():
    manifest = json.loads(json.dumps(MANIFEST))
    manifest["lignes"]["sport_source"]["param.parametre"] = 0
    listing = {**LISTING, "dwh": "1; 0 0 TABLE DATA gold avantage_salarie sd_admin"}
    issues = " | ".join(backup.check_backup(manifest, listing, {**SHA, "metabase": "zzz"}))
    assert "metabase" in issues and "empreinte" in issues
    assert "gold.kpi_historique" in issues
    assert "param.parametre" in issues


def test_backup_cycle_runs_backup_then_its_test():
    calls = []

    def op(name):
        return lambda ctx: calls.append(name)
    ops = InitOps(backup=op("sauvegarde"), test_backup=op("test_sauvegarde"))
    assert run_cycle(MemoryRecorder(), build_backup_steps(ops)).ok
    assert calls == ["sauvegarde", "test_sauvegarde"]


def test_backup_role_migration_is_rerunnable_and_read_only():
    stmts = backup.backup_role_statements("s3cr3t")
    text = " ".join(str(s) for s in stmts)
    assert "pg_read_all_data" in text and "SUPERUSER" not in text.upper().replace("NOSUPERUSER", "")
    assert "sport_source" in text and "dwh" in text and "metabase" in text


def test_dump_must_be_restorable_by_the_server_version():
    # pg_dump 17 écrit un format (1.16) illisible par pg_restore 16 : la restauration échouerait le jour J
    manifest = json.loads(json.dumps(MANIFEST))
    manifest["versions"] = {"pg_dump": 17, "serveur": 16}
    assert any("version" in i for i in backup.check_backup(manifest, LISTING, SHA))


def test_major_version_parsing():
    assert backup.major("pg_dump (PostgreSQL) 16.11 (Debian 16.11-1.pgdg13+1)") == 16
    assert backup.major("160011") == 16


def test_backup_check_requires_intact_rh_files_but_not_the_saisie_file():
    manifest = json.loads(json.dumps(MANIFEST))
    del manifest["fichiers"]["donnees_sportives.xlsx"]
    del manifest["fichiers"]["saisie_activites_rh.xlsx"]            # fichier de saisie facultatif
    issues = " | ".join(backup.check_backup(manifest, LISTING, {**SHA, "fichiers_rh/donnees_rh.xlsx": "corrompu"}))
    assert "donnees_sportives.xlsx absent" in issues
    assert "donnees_rh.xlsx" in issues and "empreinte" in issues
    assert "saisie_activites_rh.xlsx" not in issues
