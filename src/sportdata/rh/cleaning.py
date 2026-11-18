"""Nettoyage et normalisation des fichiers RH et Sport."""
from __future__ import annotations

import math
import re
import unicodedata

import pandas as pd

from sportdata.referentiel import MOYENS, SPORTS  # noqa: F401  (réexportés)

_SPORT_ALIASES = {"runing": "Course à pied", "running": "Course à pied", "course a pied": "Course à pied"}

CLEAN_COLUMNS = [
    "id_salarie", "nom", "prenom", "date_naissance", "business_unit", "date_embauche",
    "salaire_brut", "type_contrat", "nb_jours_cp", "adresse_domicile", "moyen_deplacement",
    "sport_declare",
]

_RH_RENAME = {
    "ID salarié": "id_salarie", "Nom": "nom", "Prénom": "prenom",
    "Date de naissance": "date_naissance", "BU": "business_unit",
    "Date d'embauche": "date_embauche", "Salaire brut": "salaire_brut",
    "Type de contrat": "type_contrat", "Nombre de jours de CP": "nb_jours_cp",
    "Adresse du domicile": "adresse_domicile", "Moyen de déplacement": "moyen_deplacement",
}


def _key(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.strip().lower())
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def _is_empty(value) -> bool:
    return value is None or (isinstance(value, float) and math.isnan(value)) or str(value).strip() == ""


def normalize_sport(value) -> str | None:
    if _is_empty(value):
        return None
    key = _key(str(value))
    if key in _SPORT_ALIASES:
        return _SPORT_ALIASES[key]
    for sport in SPORTS:
        if _key(sport) == key:
            return sport
    raise ValueError(f"sport inconnu : {value!r}")


def normalize_moyen(value: str) -> str:
    key = _key(str(value))
    for moyen in MOYENS:
        if _key(moyen) == key:
            return moyen
    raise ValueError(f"moyen de déplacement inconnu : {value!r}")


_TRUNCATED = re.compile(r"\b(Ctre|N)\b(?=,)")


def address_quality_issues(address: str) -> list[str]:
    """Anomalies de format d'adresse (remontées dans le rapport de qualité)."""
    issues = []
    if not re.match(r"^\s*\d", address):
        issues.append("sans_numero")
    if not re.search(r"\b\d{5}\b", address):
        issues.append("sans_code_postal")
    if _TRUNCATED.search(address):
        issues.append("abreviation_tronquee")
    return issues


def clean_rh(rh: pd.DataFrame, sport: pd.DataFrame) -> pd.DataFrame:
    """Fusionne et normalise les fichiers RH et Sport ; lève ValueError si incohérent."""
    df = rh.rename(columns=_RH_RENAME)
    if df["id_salarie"].duplicated().any():
        raise ValueError("ID salarié dupliqué dans le fichier RH")
    sp = sport.rename(columns={"ID salarié": "id_salarie", "Pratique d'un sport": "sport_declare"})
    if sp["id_salarie"].duplicated().any():
        raise ValueError("ID salarié dupliqué dans le fichier Sport")
    unknown = set(sp["id_salarie"]) - set(df["id_salarie"])
    if unknown:
        raise ValueError(f"salariés inconnus dans le fichier Sport : {sorted(unknown)}")

    df = df.merge(sp[["id_salarie", "sport_declare"]], on="id_salarie", how="left")
    for col in ("nom", "prenom", "business_unit", "type_contrat", "adresse_domicile"):
        df[col] = df[col].astype(str).str.strip()
    df["moyen_deplacement"] = df["moyen_deplacement"].map(normalize_moyen)
    df["sport_declare"] = pd.Series([normalize_sport(v) for v in df["sport_declare"]], index=df.index, dtype=object)
    df["date_naissance"] = pd.to_datetime(df["date_naissance"]).dt.date
    df["date_embauche"] = pd.to_datetime(df["date_embauche"]).dt.date
    df["salaire_brut"] = df["salaire_brut"].astype(int)
    df["nb_jours_cp"] = df["nb_jours_cp"].astype(int)
    return df[CLEAN_COLUMNS].reset_index(drop=True)
