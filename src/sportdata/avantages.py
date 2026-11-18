"""Règles de calcul de référence des avantages (implémentées aussi en Spark).

- Prime sportive : taux_prime x salaire brut x (mois conformes / 12) si le moyen
  de déplacement déclaré est sportif et (optionnellement) si la distance
  domicile-travail est cohérente. Un mois est conforme si des trajets sportifs
  (Strava, trajet_domicile_travail) ont été enregistrés sur au moins
  taux_min_jours_trajet des jours ouvrés du mois (12 derniers mois complets).
- Jours bien-être : nb_jours_bien_etre si >= min_activites_bien_etre activités
  sur 12 mois ; coût = salaire brut / jours ouvrés x jours.
"""
from __future__ import annotations

from sportdata.params import Params
from sportdata.rh.cleaning import MOYENS


def cout_journee(salaire_brut: float, params: Params) -> float:
    return salaire_brut / params.jours_ouvres_annuels


def mois_conforme(jours_trajet: int, jours_ouvres: int, params: Params) -> bool:
    return jours_ouvres > 0 and jours_trajet / jours_ouvres >= params.taux_min_jours_trajet


def compute_avantage(salaire_brut: float, moyen: str, statut_trajet: str, nb_activites: int,
                     params: Params, nb_mois_conformes: int = 12) -> dict:
    sportif = MOYENS[moyen][0]
    eligible_prime = sportif and statut_trajet != "erreur" and nb_mois_conformes > 0 and not (
        params.exclure_anomalies_prime and statut_trajet == "anomalie")
    eligible_be = nb_activites >= params.min_activites_bien_etre
    jours = params.nb_jours_bien_etre if eligible_be else 0
    return {
        "salaire_brut": salaire_brut,
        "statut_trajet": statut_trajet,
        "eligible_prime": bool(eligible_prime),
        "nb_mois_trajet_conformes": nb_mois_conformes,
        "montant_prime": salaire_brut * params.taux_prime * nb_mois_conformes / 12 if eligible_prime else 0.0,
        "nb_activites_12m": nb_activites,
        "eligible_bien_etre": eligible_be,
        "jours_bien_etre": jours,
        "cout_bien_etre": cout_journee(salaire_brut, params) * jours,
    }


def summarize(rows: list[dict]) -> dict:
    cout_prime = sum(r["montant_prime"] for r in rows)
    cout_be = sum(r["cout_bien_etre"] for r in rows)
    return {
        "nb_salaries": len(rows),
        "nb_eligibles_prime": sum(r["eligible_prime"] for r in rows),
        "cout_prime": cout_prime,
        "nb_anomalies_trajet": sum(r["statut_trajet"] == "anomalie" for r in rows),
        "nb_eligibles_bien_etre": sum(r["eligible_bien_etre"] for r in rows),
        "jours_bien_etre": sum(r["jours_bien_etre"] for r in rows),
        "cout_bien_etre": cout_be,
        "cout_total": cout_prime + cout_be,
    }
