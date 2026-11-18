"""Construction des messages Slack et filtrage des événements Strava (topic strava.activites)."""
from __future__ import annotations

from datetime import datetime, timedelta

# sport -> (interjection, phrase, emojis). {d} = distance, {t} = durée
TEMPLATES: dict[str, tuple[str, str, str]] = {
    "Course à pied": ("Bravo", "Tu viens de courir {d} en {t} ! Quelle énergie !", "🔥🏅"),
    "Randonnée": ("Magnifique", "Une randonnée de {d} terminée et un nouveau spot à découvrir ! 🌄", "🏕"),
    "Natation": ("Splendide", "{d} de natation en {t}, quelle aisance dans l'eau !", "🏊‍♀️💦"),
    "Triathlon": ("Incroyable", "Un entraînement de triathlon de {d} en {t} !", "🏊🚴🏃"),
    "Voile": ("Bon vent", "{d} parcourus à la voile en {t} !", "⛵🌊"),
    "Équitation": ("Superbe", "Une balade à cheval de {d} en {t} !", "🐎"),
    "Tennis": ("Jeu, set et match", "{t} de tennis, ça c'est du revers !", "🎾"),
    "Football": ("But", "{t} de football, quelle équipe !", "⚽"),
    "Rugby": ("Essai transformé", "{t} de rugby, respect !", "🏉💪"),
    "Badminton": ("Smash", "{t} de badminton au compteur !", "🏸"),
    "Judo": ("Ippon", "{t} de judo sur le tatami !", "🥋"),
    "Boxe": ("Uppercut", "{t} de boxe, quelle détermination !", "🥊"),
    "Escalade": ("Au sommet", "Belle séance d'escalade de {t} !", "🧗💪"),
    "Tennis de table": ("Top spin", "{t} de tennis de table !", "🏓"),
    "Basketball": ("Panier", "{t} de basket, quel shoot !", "🏀"),
    "Vélo": ("En selle", "{d} à vélo en {t}, belles jambes !", "🚴💨"),
    "Marche": ("Belle balade", "{d} de marche en {t} !", "🚶🌳"),
}
DEFAULT_TEMPLATE = ("Bravo", "Une séance de sport de {t} au compteur !", "💪")


def format_km(distance_m: int) -> str:
    km = round(distance_m / 1000, 1)
    txt = f"{km:.1f}".replace(".", ",")
    return f"{txt[:-2] if txt.endswith(',0') else txt} km"


def format_duree(seconds: int) -> str:
    minutes = max(1, round(seconds / 60))
    h, m = divmod(minutes, 60)
    if not h:
        return f"{m} min"
    return f"{h} h {m:02d}" if m else f"{h} h"


def build_message(prenom: str, nom: str, sport: str, distance_m: int | None, duree_s: int,
                  commentaire: str | None) -> str:
    interjection, phrase, emojis = TEMPLATES.get(sport, DEFAULT_TEMPLATE)
    if "{d}" in phrase and not distance_m:
        interjection, phrase, emojis = DEFAULT_TEMPLATE
    body = phrase.format(d=format_km(distance_m) if distance_m else "", t=format_duree(duree_s))
    comment = f' ("{commentaire}")' if commentaire else ""
    return f"{interjection} {prenom} {nom} ! {body}{comment} {emojis}"


def should_notify(evt: dict | None, now: datetime, max_age: timedelta = timedelta(hours=24)) -> bool:
    """Seules les créations récentes d'activités sportives déclenchent un message : ni l'historique,
    ni les corrections / suppressions, ni les trajets domicile-travail (≈ 130 par jour)."""
    if not evt or evt.get("op") != "c" or evt.get("trajet_domicile_travail"):
        return False
    debut = evt.get("date_debut")
    return debut is not None and now - debut <= max_age
