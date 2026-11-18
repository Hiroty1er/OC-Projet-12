"""Simulation « Strava-like » : historique de 12 mois d'activités, publié dans Redpanda.

Les événements partent directement dans le topic strava.activites (aucune base
SQL intermédiaire), au format de sportdata.strava.events : le même que celui du
collecteur de l'API Strava réelle.

Hypothèses de cohérence (s'appuyant sur les fichiers RH / Sport) :
- un salarié qui déclare un sport le pratique majoritairement (≈ 90 %),
  avec quelques activités d'endurance annexes ;
- 25 % des sportifs sont occasionnels (< 15 activités / an), les autres réguliers ;
- 40 % des non-sportifs font quelques sorties (randonnée, course) dans l'année ;
- distances / vitesses / durées réalistes par sport, distance vide si non pertinente ;
- créneaux horaires plausibles (matin, midi, soir en semaine ; journée le week-end) ;
- trajets domicile-travail (indicateur trajet_domicile_travail) pour les seuls
  salariés déclarant un moyen sportif, sur les 12 mois complets précédant la date
  de référence : un aller (7 h 30 - 9 h) et un retour (17 h - 19 h) les jours
  ouvrés travaillés, distance = distance validée ± 5 % (ou tirée sous le seuil si
  inconnue). Régularité : 70 % d'assidus (60-95 % des jours), 20 % d'irréguliers
  (30-70 %), 10 % de rares (5-30 %) ; un trajet en anomalie de distance est
  « rare ». Les congés (nb_jours_cp, dont un bloc l'été) ne sont pas travaillés.

Usage : python -m sportdata.generator.history [--force]
"""
from __future__ import annotations

import argparse
import logging
import random
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from sportdata.calendrier import jours_ouvres, mois_complets
from sportdata.config import TZ, reference_date as default_reference_date
from sportdata.rh.cleaning import MOYENS, SPORTS

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class SportProfile:
    distance_km: tuple[float, float] | None = None   # sports avec distance
    speed_kmh: tuple[float, float] | None = None
    duration_min: tuple[float, float] | None = None  # sports sans distance
    comments: tuple[str, ...] = field(default_factory=tuple)


SPORT_PROFILES: dict[str, SportProfile] = {
    "Course à pied": SportProfile((3, 21), (8, 15), comments=(
        "Reprise du sport :)", "Sortie au bord du Lez", "Nouveau record perso !", "Fractionné du midi")),
    "Randonnée": SportProfile((5, 25), (3, 6), comments=(
        "Randonnée de St Guilhem le désert, je vous la conseille c'est top", "Pic Saint-Loup au lever du soleil",
        "Cirque de Navacelles, magnifique", "Balade dans les gorges de l'Hérault")),
    "Natation": SportProfile((0.5, 4), (1.5, 4), comments=("Piscine Antigone", "Baignade à Palavas")),
    "Triathlon": SportProfile((25, 60), (15, 25), comments=("Entraînement enchaînement vélo-course",)),
    "Voile": SportProfile((5, 30), (5, 15), comments=("Belle brise à La Grande-Motte",)),
    "Équitation": SportProfile((5, 25), (6, 15), comments=("Balade en Camargue",)),
    "Tennis": SportProfile(duration_min=(45, 120), comments=("Match serré !",)),
    "Football": SportProfile(duration_min=(60, 110), comments=("Five entre collègues",)),
    "Rugby": SportProfile(duration_min=(60, 100), comments=("Entraînement au club",)),
    "Badminton": SportProfile(duration_min=(45, 90)),
    "Judo": SportProfile(duration_min=(60, 120), comments=("Passage de ceinture bientôt",)),
    "Boxe": SportProfile(duration_min=(45, 90)),
    "Escalade": SportProfile(duration_min=(60, 180), comments=("Bloc en salle", "Falaise du Thaurac")),
    "Tennis de table": SportProfile(duration_min=(45, 120)),
    "Basketball": SportProfile(duration_min=(45, 100)),
    "Vélo": SportProfile((10, 60), (15, 25), comments=("Sortie vélo vers Palavas", "Boucle de l'étang de l'Or")),
    "Marche": SportProfile((3, 12), (4, 6), comments=("Balade digestive",)),
}

SECONDARY_SPORTS = ("Course à pied", "Randonnée", "Natation")
OCCASIONAL_SPORTS = ("Randonnée", "Course à pied")
COMMENT_PROBABILITY = 0.12

# catégorie de distance du moyen de déplacement -> ((type Strava, vitesse km/h), ...)
COMMUTE_TYPES: dict[str, tuple[tuple[str, tuple[float, float]], ...]] = {
    "velo": (("Vélo", (14.0, 22.0)),),
    "marche": (("Marche", (4.5, 6.0)), ("Course à pied", (9.0, 12.0))),
}
DEFAULT_SEUIL_KM = {"marche": 15.0, "velo": 25.0}
# profil de régularité : (probabilité, part des jours ouvrés avec trajet sportif)
COMMUTE_PROFILES = (("assidu", 0.70, (0.60, 0.95)), ("irregulier", 0.20, (0.30, 0.70)),
                    ("rare", 0.10, (0.05, 0.30)))


def period_bounds(reference_date: date) -> tuple[datetime, datetime]:
    """[début, fin[ : les 12 mois précédant la date de référence (fuseau Europe/Paris)."""
    end = datetime.combine(reference_date, time.min, tzinfo=TZ)
    try:
        start_day = reference_date.replace(year=reference_date.year - 1)
    except ValueError:  # 29 février
        start_day = reference_date.replace(year=reference_date.year - 1, day=28)
    return datetime.combine(start_day, time.min, tzinfo=TZ), end


def _start_time(rng: random.Random, day: date) -> time:
    if day.weekday() >= 5:
        minutes = rng.randint(8 * 60, 17 * 60)
    else:
        lo, hi = rng.choice([(6 * 60 + 30, 8 * 60), (12 * 60, 13 * 60), (17 * 60 + 30, 20 * 60)])
        minutes = rng.randint(lo, hi)
    return time(minutes // 60, minutes % 60)


def _activity(rng: random.Random, id_salarie: int, sport: str, start: datetime, end: datetime) -> dict:
    profile = SPORT_PROFILES[sport]
    days = (end.date() - start.date()).days
    day = start.date() + timedelta(days=rng.randrange(days))
    debut = datetime.combine(day, _start_time(rng, day), tzinfo=TZ)
    if SPORTS[sport]:
        km = rng.uniform(*profile.distance_km)
        speed = rng.uniform(*profile.speed_kmh)
        distance_m = int(round(km * 1000))
        seconds = int(round(distance_m / 1000 / speed * 3600))
    else:
        distance_m = None
        seconds = int(rng.uniform(*profile.duration_min) * 60)
    comment = rng.choice(profile.comments) if profile.comments and rng.random() < COMMENT_PROBABILITY else None
    return {"id_salarie": id_salarie, "sport": sport, "date_debut": debut,
            "date_fin": debut + timedelta(seconds=seconds), "distance_m": distance_m, "commentaire": comment,
            "trajet_domicile_travail": False}


# ------------------------------------------------------- trajets domicile-travail
def commute_period(reference_date: date) -> tuple[datetime, datetime]:
    """[début, fin[ des trajets : du 1er des 12 mois complets précédents à la date de référence."""
    return (datetime.combine(mois_complets(reference_date)[0], time.min, tzinfo=TZ),
            datetime.combine(reference_date, time.min, tzinfo=TZ))


def _absences(rng: random.Random, workdays: list[date], nb_jours_cp: int) -> set[date]:
    """Congés payés : un bloc de deux semaines l'été, le reste réparti dans l'année."""
    summer = [d for d in workdays if d.month in (7, 8)]
    off: set[date] = set()
    block = min(10, nb_jours_cp, len(summer))
    if block:
        i = rng.randrange(len(summer) - block + 1)
        off.update(summer[i:i + block])
    others = [d for d in workdays if d not in off]
    off.update(rng.sample(others, min(len(others), max(0, nb_jours_cp - len(off)))))
    return off


def _trip(rng: random.Random, id_salarie: int, day: date, window: tuple[int, int], base_km: float,
          types: tuple) -> dict:
    sport, speed = rng.choice(types)
    distance_m = int(round(base_km * rng.uniform(0.96, 1.04) * 1000))
    seconds = int(round(distance_m / 1000 / rng.uniform(*speed) * 3600))
    minutes = rng.randint(*window)
    debut = datetime.combine(day, time(minutes // 60, minutes % 60), tzinfo=TZ)
    return {"id_salarie": id_salarie, "sport": sport, "date_debut": debut, "date_fin": debut + timedelta(seconds=seconds),
            "distance_m": distance_m, "commentaire": None, "trajet_domicile_travail": True}


def generate_commutes(emp: dict, reference_date: date, seed: int) -> list[dict]:
    moyen = emp.get("moyen_deplacement")
    sportif, categorie = MOYENS.get(moyen, (False, None))
    if not sportif or categorie is None:
        return []
    rng = random.Random(f"{seed}-trajet-{emp['id_salarie']}")
    if emp.get("statut_trajet") == "anomalie":
        rate_range = COMMUTE_PROFILES[-1][2]
    else:
        draw, acc, rate_range = rng.random(), 0.0, COMMUTE_PROFILES[-1][2]
        for _, proba, rates in COMMUTE_PROFILES:
            acc += proba
            if draw < acc:
                rate_range = rates
                break
    seuil = emp.get("seuil_km") or DEFAULT_SEUIL_KM[categorie]
    base_km = emp.get("distance_km") or rng.uniform(0.2, 0.9) * seuil
    start, end = commute_period(reference_date)
    workdays = [d for m in mois_complets(reference_date) for d in jours_ouvres(m.year, m.month)]
    workdays += [d for d in jours_ouvres(reference_date.year, reference_date.month) if d < end.date()]
    off = _absences(rng, workdays, int(emp.get("nb_jours_cp") or 0))
    base_rate = rng.uniform(*rate_range)
    lo, hi = rate_range
    trips, month, rate = [], None, base_rate
    for day in workdays:
        if day.month != month:           # régularité variable d'un mois à l'autre, dans le profil
            month = day.month
            rate = min(hi, max(lo, base_rate + rng.gauss(0, 0.08)))
        if day in off or rng.random() >= rate:
            continue
        types = COMMUTE_TYPES[categorie]
        trips.append(_trip(rng, emp["id_salarie"], day, (7 * 60 + 30, 9 * 60), base_km, types))
        trips.append(_trip(rng, emp["id_salarie"], day, (17 * 60, 19 * 60), base_km, types))
    return trips


def generate_activities(employees: list[dict], reference_date: date, seed: int = 42) -> list[dict]:
    rng = random.Random(seed)
    start, end = period_bounds(reference_date)
    activities: list[dict] = []
    for emp in sorted(employees, key=lambda e: e["id_salarie"]):
        sport = emp.get("sport_declare")
        if sport:
            n = rng.randint(3, 14) if rng.random() < 0.25 else rng.randint(15, 110)
            n_other = n // 10
            sports = [sport] * (n - n_other) + [rng.choice(SECONDARY_SPORTS) for _ in range(n_other)]
        else:
            n = rng.randint(1, 8) if rng.random() < 0.4 else 0
            sports = [rng.choice(OCCASIONAL_SPORTS) for _ in range(n)]
        activities.extend(_activity(rng, emp["id_salarie"], s, start, end) for s in sports)
    for emp in sorted(employees, key=lambda e: e["id_salarie"]):
        activities.extend(generate_commutes(emp, reference_date, seed))
    activities.sort(key=lambda a: (a["date_debut"], a["id_salarie"]))
    return activities


# --------------------------------------------------------------------- CLI
def load_employees(conn) -> list[dict]:
    """Salariés (sport déclaré, moyen de déplacement, dernier contrôle du trajet) : base de la simulation."""
    rows = conn.execute(
        """SELECT s.id_salarie, sp.libelle, m.libelle, s.nb_jours_cp, v.distance_km, v.seuil_km, v.statut
           FROM rh.salarie s
           JOIN ref.moyen_deplacement m USING (id_moyen)
           LEFT JOIN ref.sport sp ON sp.id_sport = s.id_sport_declare
           LEFT JOIN LATERAL (SELECT distance_km, seuil_km, statut FROM rh.validation_trajet vt
                              WHERE vt.id_salarie = s.id_salarie ORDER BY date_calcul DESC, id_validation DESC
                              LIMIT 1) v ON true
           ORDER BY s.id_salarie""").fetchall()
    return [{"id_salarie": r[0], "sport_declare": r[1], "moyen_deplacement": r[2], "nb_jours_cp": r[3],
             "distance_km": r[4], "seuil_km": r[5], "statut_trajet": r[6]} for r in rows]


def _employees_from_db() -> list[dict]:
    from sportdata.db import connect
    with connect("sport_source") as conn:
        return load_employees(conn)


def publish(activities: list[dict], producer, source: str) -> int:
    """Publie les activités dans Redpanda ; lève RuntimeError si des messages n'ont pas été livrés."""
    from sportdata.strava.events import make_event
    for a in activities:
        # émis à la fin de l'activité, comme le ferait Strava
        producer.send(make_event(a, source=source, emis_le=a["date_fin"]))
    errors = producer.flush()
    if errors:
        raise RuntimeError(f"{errors} activité(s) non livrée(s) à Redpanda sur {len(activities)}")
    return len(activities)


def generate(ctx, force: bool = False, producer=None, existing_fn=None, employees_fn=None) -> int:
    """Étape generator_history : 12 mois d'activités simulées publiées dans Redpanda (si le topic est vide)."""
    import os
    from sportdata.strava.producer import TOPIC, StravaProducer, topic_message_count

    seed = int(os.environ.get("SIMULATION_SEED", "42"))
    ref = default_reference_date()
    existing = (existing_fn or topic_message_count)()
    ctx.details.update(seed=seed, reference_date=ref.isoformat(), existing=existing, topic=TOPIC)
    if existing and not force:
        log.info("historique déjà présent dans %s (%s messages) : rien à faire", TOPIC, existing)
        ctx.rows_out = 0
        return 0
    employees = (employees_fn or _employees_from_db)()
    activities = generate_activities(employees, ref, seed)
    n = publish(activities, producer or StravaProducer(), "simulation")
    nb_trajets = sum(a["trajet_domicile_travail"] for a in activities)
    ctx.rows_in, ctx.rows_out = len(employees), n
    ctx.details.update(produits=n, trajets=nb_trajets, activites_sportives=n - nb_trajets)
    log.info("%s activités publiées dans %s (%s trajets domicile-travail) pour %s salariés",
             n, TOPIC, nb_trajets, len(employees))
    return n


def run(force: bool = False) -> int:
    from sportdata.monitoring.runs import PostgresRecorder, track_run
    with track_run(PostgresRecorder(), "generator_history") as ctx:
        return generate(ctx, force)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s - %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force", action="store_true", help="republie l'historique même si le topic n'est pas vide "
                                                             "(sans doublon : identifiants déterministes)")
    run(parser.parse_args().force)
