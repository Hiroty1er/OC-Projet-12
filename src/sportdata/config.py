"""Configuration lue dans l'environnement (aucun secret dans le code)."""
from __future__ import annotations

import os
from datetime import date
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Paris")


def env(name: str, default: str | None = None) -> str:
    value = os.environ.get(name, default)
    if value is None:
        raise RuntimeError(f"variable d'environnement manquante : {name}")
    return value


def reference_date() -> date:
    """Date de fin (exclue) de la période simulée : SIMULATION_REFERENCE_DATE ou aujourd'hui."""
    raw = os.environ.get("SIMULATION_REFERENCE_DATE", "").strip()
    return date.fromisoformat(raw) if raw else date.today()
