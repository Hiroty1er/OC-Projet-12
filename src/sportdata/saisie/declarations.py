"""Étape saisie_activites : publication des activités et trajets saisis par le service RH.

Fichier data/raw/saisie_activites_rh.xlsx (modèle : sportdata.saisie.modele), relu à
l'initialisation puis chaque nuit à 4 h par sportdata-init :

1. lecture et validation complète AVANT toute publication : une seule ligne invalide
   (salarié inconnu, sport inconnu, date future, distance manquante…) fait échouer
   l'étape avec le numéro de ligne Excel, et rien n'est publié ;
2. chaque ligne devient un événement du contrat Strava (source « saisie_rh ») ;
   son identifiant est dérivé du « N° saisie » : corriger une ligne publie une
   mise à jour (op u) de la même activité, supprimer une ligne l'annule (op d) ;
3. seules les différences avec la dernière synchronisation sont publiées
   (table sport.saisie_activite) : rejouer la synchronisation ne publie rien.

Les trajets saisis (« Trajet domicile-travail » = Oui) comptent pour la prime comme
les trajets Strava : ils ont été déclarés par le salarié et validés par le RH. (Une
saisie « manual » dans Strava, non vérifiée, reste exclue des trajets.)
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import uuid
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from sportdata.config import TZ
from sportdata.pipeline import assert_no_issues
from sportdata.referentiel import SPORTS
from sportdata.rh.cleaning import _is_empty, normalize_sport
from sportdata.saisie.modele import COLUMNS
from sportdata.strava.events import FIELDS, NAMESPACE, make_event, validate_event

log = logging.getLogger(__name__)
FILENAME = "saisie_activites_rh.xlsx"
SHEET = "Saisie"
SOURCE = "saisie_rh"
HEURE_DEFAUT = time(8, 0)
DUREE_MAX_MIN = 720                  # 12 h exclues (même seuil que Soda sport.yml)
VITESSE_MAX_KMH = 60
OUI, NON = {"oui", "o", "yes", "true", "1", "x"}, {"non", "n", "no", "false", "0"}

Row = Tuple[int, dict]               # (numéro de ligne Excel, valeurs par colonne)
Saisie = Tuple[int, dict]            # (N° saisie, événement du contrat Strava)


class SaisieInvalide(ValueError):
    def __init__(self, issues: List[str]):
        self.issues = issues
        super().__init__("fichier de saisie RH refusé, rien n'est publié : " + " ; ".join(issues))


# ------------------------------------------------------------------- lecture
def saisie_path() -> Path:
    return Path(os.environ.get("RAW_DATA_DIR", "data/raw")) / FILENAME


def read_saisie(path: Path) -> Optional[List[Row]]:
    """Lignes de l'onglet Saisie (lignes vides comprises) ; None si le fichier est absent."""
    path = Path(path)
    if not path.exists():
        return None
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        if SHEET not in wb.sheetnames:
            raise SaisieInvalide([f"onglet « {SHEET} » absent"])
        rows = wb[SHEET].iter_rows(values_only=True)
        header = [str(h).strip() if h is not None else "" for h in next(rows, ())]
        missing = [c for c in COLUMNS if c not in header]
        if missing:
            raise SaisieInvalide([f"colonne(s) absente(s) : {', '.join(missing)}"])
        idx = {c: header.index(c) for c in COLUMNS}
        return [(n, {c: (r[i] if i < len(r) else None) for c, i in idx.items()})
                for n, r in enumerate(rows, start=2)]
    finally:
        wb.close()


# --------------------------------------------------------------- conversions
def _int(value) -> int:
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    text = str(value).strip()
    if re.fullmatch(r"\d+(\.0+)?", text):
        return int(float(text))
    raise ValueError


def _date(value) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d/%m/%y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    raise ValueError


def _heure(value) -> time:
    if _is_empty(value):
        return HEURE_DEFAUT
    if isinstance(value, datetime):
        return value.time().replace(second=0, microsecond=0)
    if isinstance(value, time):
        return value.replace(second=0, microsecond=0)
    if isinstance(value, timedelta):
        return (datetime.min + value).time()
    m = re.fullmatch(r"(\d{1,2})\s*[:hH]\s*(\d{2})?", str(value).strip())
    if not m:
        raise ValueError
    return time(int(m.group(1)), int(m.group(2) or 0))


def _km(value) -> Optional[float]:
    if _is_empty(value):
        return None
    km = float(str(value).replace(",", ".").replace("km", "").strip()) if isinstance(value, str) else float(value)
    if km < 0:
        raise ValueError
    return km


def _oui_non(value) -> bool:
    if _is_empty(value):
        return False
    key = str(value).strip().lower()
    if key in OUI:
        return True
    if key in NON:
        return False
    raise ValueError


def _ligne(n: int, row: dict, ids_salaries, now: datetime) -> Tuple[Optional[int], Optional[dict], List[str]]:
    issues: List[str] = []

    def err(msg: str) -> None:
        issues.append(f"ligne {n} : {msg}")

    def conv(col, fn, msg, required=True):
        value = row.get(col)
        if required and _is_empty(value):
            err(f"{col} obligatoire")
            return None
        try:
            return fn(value)
        except (TypeError, ValueError):
            err(f"{msg} ({value!r})")
            return None

    numero = conv("N° saisie", _int, "N° saisie invalide : nombre entier attendu")
    if numero is not None and numero <= 0:
        err("N° saisie invalide : nombre entier positif attendu")
    id_salarie = conv("ID salarié", _int, "ID salarié invalide")
    if id_salarie is not None and ids_salaries is not None and id_salarie not in ids_salaries:
        err(f"salarié inconnu du fichier RH : {id_salarie}")
    jour = conv("Date", _date, "date illisible (JJ/MM/AAAA attendu)")
    heure = conv("Heure de début", _heure, "heure illisible (HH:MM attendu)", required=False)
    duree = conv("Durée (min)", lambda v: _int(round(float(v))) if not isinstance(v, str) else _int(v),
                 "durée illisible (minutes)")
    if duree is not None and not 0 < duree < DUREE_MAX_MIN:
        err(f"durée hors limites : {duree} min (de 1 à {DUREE_MAX_MIN - 1})")
        duree = None
    sport = conv("Sport", normalize_sport, "sport inconnu")
    km = conv("Distance (km)", _km, "distance illisible (km)", required=False)
    trajet = conv("Trajet domicile-travail", _oui_non, "Trajet domicile-travail : Oui ou Non attendu",
                  required=False)

    if sport is not None:
        avec_distance = SPORTS[sport]
        if trajet and not avec_distance:
            err(f"un trajet domicile-travail se fait avec un sport à distance (Vélo, Marche…), pas {sport}")
        elif (trajet or avec_distance) and km is None:
            err(f"distance obligatoire pour {'un trajet' if trajet else sport}")
        elif not avec_distance and km is not None:
            err(f"distance sans objet pour {sport} : laisser la cellule vide")
    if jour is None or heure is None or duree is None:
        return numero, None, issues
    debut = datetime.combine(jour, heure, tzinfo=TZ)
    fin = debut + timedelta(minutes=duree)
    if fin > now:
        err(f"activité dans le futur ({debut:%d/%m/%Y %H:%M})")
    if km is not None and km / (duree / 60) > VITESSE_MAX_KMH:
        err(f"vitesse incohérente : {km / (duree / 60):.0f} km/h (maximum {VITESSE_MAX_KMH})")
    if issues:
        return numero, None, issues
    commentaire = None if _is_empty(row.get("Commentaire")) else str(row["Commentaire"]).strip()
    evt = make_event({"id_activite": str(uuid.uuid5(NAMESPACE, f"{SOURCE}:{numero}")), "id_salarie": id_salarie,
                      "sport": sport, "date_debut": debut, "date_fin": fin,
                      "distance_m": None if km is None else int(round(km * 1000)),
                      "commentaire": commentaire, "trajet_domicile_travail": trajet},
                     op="c", source=SOURCE, emis_le=now)
    issues += [f"ligne {n} : {i}" for i in validate_event(evt)]
    return numero, evt, issues


def parse_saisie(rows: Iterable[Row], ids_salaries: Optional[set], now: Optional[datetime] = None) -> List[Saisie]:
    """Valide toutes les lignes ; SaisieInvalide (avec toutes les erreurs) si l'une est invalide."""
    now = now or datetime.now(timezone.utc)
    issues: List[str] = []
    out: List[Saisie] = []
    vus: Dict[int, int] = {}
    for n, row in rows:
        if all(_is_empty(row.get(c)) for c in COLUMNS):
            continue
        numero, evt, errs = _ligne(n, row, ids_salaries, now)
        issues += errs
        if numero is not None:
            if numero in vus:
                issues.append(f"ligne {n} : N° saisie {numero} en double (déjà utilisé ligne {vus[numero]})")
            vus.setdefault(numero, n)
        if evt is not None:
            out.append((numero, evt))
    if issues:
        raise SaisieInvalide(issues)
    return out


# ------------------------------------------------------- différences à publier
def empreinte(evt: dict) -> str:
    """Empreinte du contenu métier (hors op et date d'émission)."""
    content = {k: evt.get(k) for k in FIELDS if k not in ("op", "emis_le")}
    return hashlib.sha256(json.dumps(content, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _annulation(id_activite: str, id_salarie: int, now: datetime) -> dict:
    evt = dict.fromkeys(FIELDS)
    evt.update(op="d", id_activite=id_activite, id_salarie=int(id_salarie), trajet_domicile_travail=False,
               source=SOURCE, emis_le=now.isoformat())
    return evt


def plan_saisie(saisies: Sequence[Saisie], deja_publie: Dict[int, dict],
                now: Optional[datetime] = None) -> List[Tuple[str, int, dict]]:
    """(op, N° saisie, événement) : c = nouvelle ligne, u = ligne modifiée, d = ligne supprimée du fichier."""
    now = now or datetime.now(timezone.utc)
    plan = []
    numeros = set()
    for numero, evt in saisies:
        numeros.add(numero)
        before = deja_publie.get(numero)
        if before is None:
            plan.append(("c", numero, dict(evt, op="c")))
        elif before["empreinte"] != empreinte(evt):
            plan.append(("u", numero, dict(evt, op="u")))
    for numero, before in sorted(deja_publie.items()):
        if numero not in numeros:
            plan.append(("d", numero, _annulation(before["id_activite"], before["id_salarie"], now)))
    return plan


# ------------------------------------------------------------ étape et test
_RESULT: dict = {}                   # transmis de saisie_activites à test_saisie_activites


def _publie(conn) -> Dict[int, dict]:
    rows = conn.execute("SELECT n_saisie, id_activite, id_salarie, empreinte FROM sport.saisie_activite "
                        "WHERE annule_le IS NULL").fetchall()
    return {r[0]: {"id_activite": r[1], "id_salarie": r[2], "empreinte": r[3]} for r in rows}


def _enregistre(conn, plan) -> None:
    for op, numero, evt in plan:
        if op == "d":
            conn.execute("UPDATE sport.saisie_activite SET annule_le = now() WHERE n_saisie = %s", (numero,))
        else:
            conn.execute(
                "INSERT INTO sport.saisie_activite (n_saisie, id_activite, id_salarie, empreinte, publie_le) "
                "VALUES (%s, %s, %s, %s, now()) ON CONFLICT (n_saisie) DO UPDATE SET id_activite = "
                "EXCLUDED.id_activite, id_salarie = EXCLUDED.id_salarie, empreinte = EXCLUDED.empreinte, "
                "publie_le = now(), annule_le = NULL",
                (numero, evt["id_activite"], evt["id_salarie"], empreinte(evt)))


def publish(ctx, producer=None) -> dict:
    """Étape saisie_activites."""
    from sportdata.db import connect
    from sportdata.rh.loader import SYNC_LOCK_KEY
    _RESULT.clear()
    path = saisie_path()
    rows = read_saisie(path)                              # fichier illisible : échec avant toute écriture
    with connect("sport_source") as conn:
        conn.execute("SELECT pg_advisory_lock(%s)", (SYNC_LOCK_KEY,))
        conn.commit()
        try:
            ids = {r[0] for r in conn.execute("SELECT id_salarie FROM rh.salarie").fetchall()}
            saisies = parse_saisie(rows or [], ids)
            plan = plan_saisie(saisies, _publie(conn))
            erreurs = 0
            if plan:
                if producer is None:
                    from sportdata.strava.producer import StravaProducer
                    producer = StravaProducer()
                for _, _, evt in plan:
                    producer.send(evt)
                erreurs = producer.flush()
                if erreurs:
                    raise RuntimeError(f"{erreurs} événement(s) de saisie RH non livré(s) à Redpanda : "
                                       "aucune modification enregistrée, nouvel essai à la prochaine synchronisation")
                _enregistre(conn, plan)
                conn.commit()
        finally:
            conn.rollback()
            conn.execute("SELECT pg_advisory_unlock(%s)", (SYNC_LOCK_KEY,))
            conn.commit()
    counts = {op: sum(1 for p in plan if p[0] == op) for op in ("c", "u", "d")}
    _RESULT.update(lignes=len(saisies), erreurs=erreurs)
    ctx.rows_in, ctx.rows_out = len(saisies), len(plan)
    ctx.details = {"fichier": path.name, "present": rows is not None, "creees": counts["c"],
                   "modifiees": counts["u"], "annulees": counts["d"],
                   "trajets": sum(1 for _, e in saisies if e["trajet_domicile_travail"])}
    if rows is None:
        log.info("aucun fichier de saisie RH (%s) : aucune activité saisie à publier", path)
    log.info("saisie RH : %s lignes ; %s créées, %s modifiées, %s annulées", len(saisies), counts["c"],
             counts["u"], counts["d"])
    return counts


def check_saisie(nb_lignes: int, nb_actives: int, erreurs_livraison: int) -> List[str]:
    issues = []
    if nb_lignes != nb_actives:
        issues.append(f"{nb_lignes} saisies dans le fichier, {nb_actives} publiées (sport.saisie_activite)")
    if erreurs_livraison:
        issues.append(f"{erreurs_livraison} événement(s) non livré(s) à Redpanda")
    return issues


def test_saisie(ctx) -> None:
    """Étape test_saisie_activites : chaque ligne du fichier est publiée une fois, aucune annulée à tort."""
    from sportdata.db import connect
    with connect("sport_source") as conn:
        actives = conn.execute("SELECT count(*) FROM sport.saisie_activite WHERE annule_le IS NULL").fetchone()[0]
    lignes = int(_RESULT.get("lignes", 0))
    ctx.rows_in, ctx.rows_out = lignes, actives
    assert_no_issues(check_saisie(lignes, actives, int(_RESULT.get("erreurs", 0))), "saisie RH des activités")
