"""Sauvegarde nocturne de PostgreSQL (étapes sauvegarde -> test_sauvegarde).

Certaines données n'existent QUE dans PostgreSQL : paramètres métier modifiés
(param.parametre), versions passées des salariés (rh.salarie_historique),
consentements Strava (jetons OAuth), historique des KPI, comptes et questions
Metabase. Sans sauvegarde, la perte du volume pgdata les rendrait irrécupérables
et la couche gold serait recalculée silencieusement avec les paramètres par défaut.

- sauvegarde : pg_dump (format custom) des bases sport_source, dwh et metabase avec
  le rôle sd_backup (lecture seule : pg_read_all_data), dans BACKUP_DIR/AAAAMMJJ-HHMM/,
  les fichiers Excel RH (data/raw/*.xlsx) dans fichiers_rh/, plus un manifeste (empreintes sha256, nombre de lignes des tables clés). Le dossier
  est écrit sous un nom « .partial » puis renommé : une sauvegarde visible est complète.
  Rotation : BACKUP_RETENTION_DAYS (14 j), les 3 dernières sont toujours conservées.
- test_sauvegarde : relit la dernière sauvegarde (empreintes, pg_restore --list,
  présence des tables clés, paramètres et salariés non vides).

Restauration : voir README (§ Sauvegarde et restauration).
Lancement manuel : docker compose run --rm init --backup
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Dict, List, Optional

from sportdata.pipeline import assert_no_issues

log = logging.getLogger(__name__)

ROLE = "sd_backup"
DATABASES = ("sport_source", "dwh", "metabase")
# tables dont la présence est vérifiée dans chaque dump (et dont on compte les lignes)
KEY_TABLES: Dict[str, tuple] = {
    "sport_source": ("param.parametre", "rh.salarie", "rh.salarie_historique", "rh.validation_trajet",
                     "sport.strava_consentement", "sport.saisie_activite", "sport.notification_slack"),
    "dwh": ("gold.kpi_historique", "gold.avantage_salarie", "monitoring.pipeline_run"),
}
NON_EMPTY = (("sport_source", "param.parametre"), ("sport_source", "rh.salarie"))
# fichiers Excel RH (sources RH et saisie des activités), copiés avec les dumps : indispensables au PRA
RH_FILES_DIR = "fichiers_rh"
REQUIRED_RH_FILES = ("donnees_rh.xlsx", "donnees_sportives.xlsx")
DIR_PATTERN = re.compile(r"^\d{8}-\d{4}$")
KEEP_MIN = 3


def backup_root() -> Path:
    return Path(os.environ.get("BACKUP_DIR", "/backups"))


# ------------------------------------------------------------- rôle de sauvegarde
def backup_role_statements(password: str) -> list:
    """Création (rejouable) du rôle sd_backup : lecture seule de toutes les bases, mot de passe du .env."""
    from psycopg import sql
    return [
        sql.SQL("DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'sd_backup') THEN "
                "CREATE ROLE sd_backup LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE; END IF; END $$"),
        sql.SQL("ALTER ROLE sd_backup WITH LOGIN PASSWORD {}").format(sql.Literal(password)),
        sql.SQL("GRANT pg_read_all_data TO sd_backup"),
        sql.SQL("GRANT CONNECT ON DATABASE sport_source, dwh, metabase TO sd_backup"),
    ]


def ensure_backup_role(connect_fn: Callable) -> None:
    """Appelé avec les migrations (compte administrateur). Sans BACKUP_PASSWORD : rien n'est fait."""
    password = os.environ.get("BACKUP_PASSWORD", "").strip()
    if not password:
        log.warning("BACKUP_PASSWORD absent : rôle de sauvegarde non créé (sauvegarde impossible)")
        return
    with connect_fn("postgres") as conn:
        for stmt in backup_role_statements(password):
            conn.execute(stmt)
    log.info("rôle de sauvegarde %s à jour", ROLE)


# ------------------------------------------------------------------- sauvegarde
def dump_command(db: str, out: str, host: str, port: str) -> List[str]:
    return ["pg_dump", "-h", host, "-p", str(port), "-U", ROLE, "-d", db, "-Fc", "--no-password", "-f", out]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def major(version: str) -> int:
    """Version majeure : « pg_dump (PostgreSQL) 16.11 (…) » -> 16 ; server_version_num « 160011 » -> 16."""
    text = str(version).strip()
    if text.isdigit():
        return int(text) // 10000
    return int(re.search(r"(\d+)\.\d+", text).group(1))


def _versions() -> tuple:
    """(version majeure de pg_dump, version majeure du serveur)."""
    from sportdata.db import connect
    client = subprocess.run(["pg_dump", "--version"], capture_output=True, text=True, check=True).stdout
    with connect("postgres", user=ROLE, password_var="BACKUP_PASSWORD", autocommit=True) as conn:
        server = conn.execute("SHOW server_version_num").fetchone()[0]
    return major(client), major(server)


def _count(db: str, table: str) -> int:
    from sportdata.db import connect
    with connect(db, user=ROLE, password_var="BACKUP_PASSWORD", autocommit=True) as conn:
        return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def copy_rh_files(raw_dir: Path, target: Path) -> Dict[str, dict]:
    """Copie les fichiers Excel RH dans target (droits 600) ; renvoie {nom: {sha256, taille}}."""
    target.mkdir()
    target.chmod(0o700)
    fichiers = {}
    for src in sorted(Path(raw_dir).glob("*.xlsx")) if Path(raw_dir).is_dir() else []:
        dst = target / src.name
        shutil.copyfile(src, dst)
        dst.chmod(0o600)
        fichiers[src.name] = {"sha256": sha256(dst), "taille": dst.stat().st_size}
    return fichiers


def run_backup(ctx, root: Path, now: Optional[datetime] = None, runner: Callable = subprocess.run,
               count_fn: Callable[[str, str], int] = _count, versions: Optional[tuple] = None,
               raw_dir: Optional[Path] = None) -> Path:
    now = now or datetime.now()
    pg_dump_major, server_major = versions or _versions()
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    name = now.strftime("%Y%m%d-%H%M")
    partial, target = root / f"{name}.partial", root / name
    shutil.rmtree(partial, ignore_errors=True)
    partial.mkdir()
    partial.chmod(0o700)                     # données RH sensibles : lisibles par le seul propriétaire
    env = dict(os.environ, PGPASSWORD=os.environ.get("BACKUP_PASSWORD", ""))
    host, port = os.environ.get("PG_HOST", "postgres"), os.environ.get("PG_PORT", "5432")
    try:
        dumps = {}
        for db in DATABASES:
            out = partial / f"{db}.dump"
            res = runner(dump_command(db, str(out), host, port), env=env, capture_output=True, text=True)
            if res.returncode != 0:
                raise RuntimeError(f"pg_dump {db} en échec : {(res.stderr or '').strip()[-500:]}")
            out.chmod(0o600)
            dumps[db] = {"fichier": out.name, "sha256": sha256(out), "taille": out.stat().st_size}
            log.info("base %s sauvegardée (%s octets)", db, dumps[db]["taille"])
        lignes = {db: {t: count_fn(db, t) for t in tables} for db, tables in KEY_TABLES.items()}
        fichiers = copy_rh_files(Path(raw_dir or os.environ.get("RAW_DATA_DIR", "data/raw")), partial / RH_FILES_DIR)
        manifest = {"cree_le": now.isoformat(), "versions": {"pg_dump": pg_dump_major, "serveur": server_major},
                     "dumps": dumps, "lignes": lignes, "fichiers": fichiers}
        (partial / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        (partial / "manifest.json").chmod(0o600)
        if target.exists():
            shutil.rmtree(target)
        partial.rename(target)
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    ctx.rows_out = len(dumps)
    ctx.details = {"dossier": target.name, "octets": sum(d["taille"] for d in dumps.values()), "lignes": lignes,
                   "fichiers_rh": sorted(fichiers)}
    return target


def rotate(root: Path, retention_days: int, now: Optional[datetime] = None, keep_min: int = KEEP_MIN) -> List[Path]:
    """Supprime les sauvegardes plus anciennes que retention_days, en gardant toujours les keep_min dernières."""
    now = now or datetime.now()
    backups = sorted(p for p in Path(root).iterdir() if p.is_dir() and DIR_PATTERN.match(p.name))
    removable = backups[:-keep_min] if keep_min else backups
    cutoff = now - timedelta(days=retention_days)
    removed = [p for p in removable if datetime.strptime(p.name, "%Y%m%d-%H%M") < cutoff]
    for p in removed:
        shutil.rmtree(p)
        log.info("ancienne sauvegarde supprimée : %s", p.name)
    return removed


def latest_backup(root: Path) -> Optional[Path]:
    backups = sorted(p for p in Path(root).iterdir()
                     if p.is_dir() and DIR_PATTERN.match(p.name) and (p / "manifest.json").exists())
    return backups[-1] if backups else None


# ------------------------------------------------------------------------ test
def check_backup(manifest: dict, listings: Dict[str, str], sha_actual: Dict[str, str]) -> List[str]:
    """Sauvegarde exploitable : dumps intègres, lisibles par pg_restore, tables clés présentes, données non vides."""
    issues = []
    versions = manifest.get("versions") or {}
    if versions.get("pg_dump") is None or versions.get("pg_dump") != versions.get("serveur"):
        issues.append(f"pg_dump version {versions.get('pg_dump')} ≠ serveur PostgreSQL {versions.get('serveur')} : "
                      "le pg_restore du serveur ne pourrait pas relire ces dumps")
    dumps = manifest.get("dumps") or {}
    for db in DATABASES:
        d = dumps.get(db)
        if d is None:
            issues.append(f"dump {db} absent du manifeste")
            continue
        if not d.get("taille"):
            issues.append(f"dump {db} vide")
        if sha_actual.get(db) != d.get("sha256"):
            issues.append(f"dump {db} : empreinte sha256 différente du manifeste (fichier corrompu ou absent)")
        listing = listings.get(db) or ""
        if "TABLE DATA" not in listing:
            issues.append(f"dump {db} illisible par pg_restore ou sans données")
        for table in KEY_TABLES.get(db, ()):
            schema, name = table.split(".")
            if not re.search(rf"TABLE DATA {re.escape(schema)} {re.escape(name)}(\s|$)", listing, re.M):
                issues.append(f"table {table} absente du dump {db}")
    fichiers = manifest.get("fichiers") or {}
    for name in REQUIRED_RH_FILES:
        if name not in fichiers:
            issues.append(f"fichier RH {name} absent de la sauvegarde")
    for name, f in fichiers.items():
        if sha_actual.get(f"{RH_FILES_DIR}/{name}") != f.get("sha256"):
            issues.append(f"fichier RH {name} : empreinte sha256 différente du manifeste (fichier corrompu ou absent)")
    lignes = manifest.get("lignes") or {}
    for db, table in NON_EMPTY:
        if not (lignes.get(db) or {}).get(table):
            issues.append(f"{table} vide dans la sauvegarde : la base sauvegardée n'est pas exploitable")
    return issues


def sauvegarde(ctx) -> None:
    """Étape sauvegarde."""
    root = backup_root()
    target = run_backup(ctx, root)
    removed = rotate(root, int(os.environ.get("BACKUP_RETENTION_DAYS", "14")))
    ctx.details["supprimees"] = [p.name for p in removed]
    log.info("sauvegarde %s terminée", target)


def test_sauvegarde(ctx, runner: Callable = subprocess.run) -> None:
    """Étape test_sauvegarde : relecture de la dernière sauvegarde."""
    root = backup_root()
    latest = latest_backup(root) if root.exists() else None
    if latest is None:
        assert_no_issues([f"aucune sauvegarde complète dans {root}"], "sauvegarde PostgreSQL")
    manifest = json.loads((latest / "manifest.json").read_text(encoding="utf-8"))
    listings, shas = {}, {}
    for db, d in (manifest.get("dumps") or {}).items():
        path = latest / d["fichier"]
        shas[db] = sha256(path) if path.exists() else None
        res = runner(["pg_restore", "--list", str(path)], capture_output=True, text=True)
        listings[db] = res.stdout if res.returncode == 0 else ""
    for name in manifest.get("fichiers") or {}:
        path = latest / RH_FILES_DIR / name
        shas[f"{RH_FILES_DIR}/{name}"] = sha256(path) if path.exists() else None
    ctx.rows_in = len(listings)
    ctx.details = {"dossier": latest.name}
    assert_no_issues(check_backup(manifest, listings, shas), "sauvegarde PostgreSQL")
    ctx.rows_out = len(listings)
