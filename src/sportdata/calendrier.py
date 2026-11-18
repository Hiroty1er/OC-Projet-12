"""Calendrier des jours ouvrés français (lundi-vendredi hors jours fériés).

Sert à la règle de la prime sportive : un mois est conforme si le salarié a
enregistré un trajet sportif sur au moins `taux_min_jours_trajet` des jours
ouvrés du mois. Python pur (compatible 3.8) : utilisé aussi par Spark.
"""
from __future__ import annotations

import calendar
from datetime import date, timedelta
from functools import lru_cache
from typing import List, Set


def paques(annee: int) -> date:
    """Dimanche de Pâques (algorithme de Meeus / Jones / Butcher, calendrier grégorien)."""
    a, b, c = annee % 19, annee // 100, annee % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    lettre = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * lettre) // 451
    mois = (h + lettre - 7 * m + 114) // 31
    jour = (h + lettre - 7 * m + 114) % 31 + 1
    return date(annee, mois, jour)


@lru_cache(maxsize=None)
def _feries(annee: int) -> frozenset:
    p = paques(annee)
    return frozenset({
        date(annee, 1, 1), p + timedelta(days=1), date(annee, 5, 1), date(annee, 5, 8),
        p + timedelta(days=39), p + timedelta(days=50), date(annee, 7, 14), date(annee, 8, 15),
        date(annee, 11, 1), date(annee, 11, 11), date(annee, 12, 25)})


def jours_feries(annee: int) -> Set[date]:
    """Les 11 jours fériés nationaux (métropole hors Alsace-Moselle)."""
    return set(_feries(annee))


def est_jour_ouvre(jour: date) -> bool:
    return jour.weekday() < 5 and jour not in _feries(jour.year)


def jours_ouvres(annee: int, mois: int) -> List[date]:
    nb = calendar.monthrange(annee, mois)[1]
    return [d for d in (date(annee, mois, j) for j in range(1, nb + 1)) if est_jour_ouvre(d)]


def mois_complets(reference_date: date, n: int = 12) -> List[date]:
    """Premiers jours des n mois complets précédant le mois de la date de référence."""
    annee, mois = reference_date.year, reference_date.month
    res = []
    for _ in range(n):
        mois -= 1
        if mois == 0:
            annee, mois = annee - 1, 12
        res.append(date(annee, mois, 1))
    return res[::-1]
