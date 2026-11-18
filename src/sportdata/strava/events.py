"""Contrat des événements Strava publiés dans Redpanda (topic strava.activites).

Le même format est produit par la simulation, l'injection « live » et le
collecteur de l'API Strava réelle : Spark, le notifier Slack et la couche gold
n'ont pas à connaître l'origine des données.

    {"op": "c" | "u" | "d", "id_activite": str, "id_salarie": int, "type": str,
     "date_debut": ISO 8601, "date_fin": ISO 8601, "distance_m": int | null,
     "commentaire": str | null, "trajet_domicile_travail": bool,
     "source": "simulation" | "live" | "strava_api" | ..., "emis_le": ISO 8601}

`id_activite` est déterministe (uuid5) : rejouer une génération ne crée pas de
doublon (la couche silver fusionne sur cet identifiant). Compatible Python 3.8.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import List, Optional

from sportdata.referentiel import SPORTS

NAMESPACE = uuid.UUID("6f1c2b0e-5d1a-4c55-9a3e-2f0d7b8a9c41")
FIELDS = ("op", "id_activite", "id_salarie", "type", "date_debut", "date_fin", "distance_m", "commentaire",
          "trajet_domicile_travail", "source", "emis_le")
OPS = ("c", "u", "d")


def _iso(value) -> Optional[str]:
    if value is None or isinstance(value, str):
        return value
    return value.isoformat()


def activity_id(activity: dict, source: str) -> str:
    key = "|".join(str(x) for x in (source, activity["id_salarie"], _iso(activity["date_debut"]),
                                    activity["sport"], bool(activity.get("trajet_domicile_travail"))))
    return str(uuid.uuid5(NAMESPACE, key))


def make_event(activity: dict, op: str = "c", source: str = "simulation",
               emis_le: Optional[datetime] = None) -> dict:
    return {
        "op": op,
        "id_activite": activity.get("id_activite") or activity_id(activity, source),
        "id_salarie": activity.get("id_salarie"),
        "type": activity.get("sport"),
        "date_debut": _iso(activity.get("date_debut")),
        "date_fin": _iso(activity.get("date_fin")),
        "distance_m": activity.get("distance_m"),
        "commentaire": activity.get("commentaire"),
        "trajet_domicile_travail": bool(activity.get("trajet_domicile_travail")),
        "source": source,
        "emis_le": _iso(emis_le or datetime.now(timezone.utc)),
    }


def _parse_ts(value):
    if value is None or isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def validate_event(evt: dict) -> List[str]:
    """Anomalies de contrat (liste vide si l'événement est valide)."""
    issues = [f"champ absent : {f}" for f in FIELDS if f not in evt]
    if issues:
        return issues
    if evt["op"] not in OPS:
        issues.append(f"op inconnue : {evt['op']}")
    if not evt["id_activite"]:
        issues.append("id_activite vide")
    if not isinstance(evt["id_salarie"], int) or evt["id_salarie"] <= 0:
        issues.append(f"id_salarie invalide : {evt['id_salarie']!r}")
    if evt["op"] == "d":
        return issues
    if evt["type"] not in SPORTS:
        issues.append(f"type d'activité inconnu : {evt['type']!r}")
    try:
        debut, fin = _parse_ts(evt["date_debut"]), _parse_ts(evt["date_fin"])
        if debut.tzinfo is None or fin.tzinfo is None:
            issues.append("dates sans fuseau horaire")
        elif fin <= debut:
            issues.append("date de fin antérieure ou égale à la date de début")
    except (TypeError, ValueError, AttributeError):
        issues.append("date de début ou de fin illisible")
    distance = evt["distance_m"]
    if distance is not None and (not isinstance(distance, int) or distance < 0):
        issues.append(f"distance invalide : {distance!r}")
    avec_distance = SPORTS.get(evt["type"])
    if evt["trajet_domicile_travail"] and distance is None:
        issues.append("distance absente pour un trajet domicile-travail")
    elif avec_distance is True and distance is None:
        issues.append("distance absente pour un sport à distance")
    elif avec_distance is False and distance is not None:
        issues.append("distance renseignée pour un sport sans distance")
    return issues


def to_json(evt: dict) -> bytes:
    return json.dumps(evt, ensure_ascii=False).encode("utf-8")


def parse_event(raw) -> Optional[dict]:
    """Décode un message du topic ; None si vide ou illisible. Les dates deviennent des datetime."""
    if not raw:
        return None
    try:
        evt = json.loads(raw) if isinstance(raw, (bytes, str)) else dict(raw)
        for col in ("date_debut", "date_fin", "emis_le"):
            evt[col] = _parse_ts(evt.get(col))
    except (ValueError, TypeError):
        return None
    return evt
