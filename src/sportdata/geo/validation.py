"""Contrôle de cohérence du trajet domicile -> entreprise (note de cadrage §5.1)."""
from __future__ import annotations

from sportdata.params import Params
from sportdata.rh.cleaning import MOYENS


def seuil_km(moyen: str, params: Params) -> float | None:
    sportif, categorie = MOYENS[moyen]
    if not sportif:
        return None
    return params.max_km_marche if categorie == "marche" else params.max_km_velo


def evaluate_trajet(moyen: str, distance_km: float | None, params: Params) -> str:
    """conforme | anomalie | non_concerne | erreur"""
    seuil = seuil_km(moyen, params)
    if seuil is None:
        return "non_concerne"
    if distance_km is None:
        return "erreur"
    return "conforme" if distance_km <= seuil else "anomalie"
