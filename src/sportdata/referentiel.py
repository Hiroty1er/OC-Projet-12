"""Référentiels métier (moyens de déplacement, sports) – sans dépendance.

Partagé par le nettoyage RH (pandas), le contrat des événements Strava et Spark (Python 3.8).
"""
from __future__ import annotations

from typing import Dict, Optional, Tuple

# Libellé normalisé -> (moyen sportif ?, catégorie de seuil de distance)
MOYENS: Dict[str, Tuple[bool, Optional[str]]] = {
    "Marche/running": (True, "marche"),
    "Vélo/Trottinette/Autres": (True, "velo"),
    "Transports en commun": (False, None),
    "Véhicule thermique/électrique": (False, None),
}

# Sport normalisé -> la distance est-elle pertinente ?
SPORTS: Dict[str, bool] = {
    "Course à pied": True, "Randonnée": True, "Natation": True, "Triathlon": True,
    "Voile": True, "Équitation": True, "Tennis": False, "Football": False,
    "Rugby": False, "Badminton": False, "Judo": False, "Boxe": False,
    "Escalade": False, "Tennis de table": False, "Basketball": False,
    # types Strava des trajets domicile-travail (et sorties)
    "Vélo": True, "Marche": True,
}

