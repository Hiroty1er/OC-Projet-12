"""Calcul des avantages et de l'impact financier (règles de référence)."""
import pytest

from sportdata.avantages import (
    compute_avantage, cout_journee, mois_conforme, summarize,
)
from sportdata.params import Params


def test_prime_for_valid_sporty_commute(params):
    a = compute_avantage(salaire_brut=40000, moyen="Marche/running", statut_trajet="conforme",
                         nb_activites=0, params=params)
    assert a["eligible_prime"] is True
    assert a["montant_prime"] == pytest.approx(2000.0)


def test_no_prime_for_car_or_public_transport(params):
    for moyen in ("Véhicule thermique/électrique", "Transports en commun"):
        a = compute_avantage(40000, moyen, "non_concerne", 0, params)
        assert a["eligible_prime"] is False and a["montant_prime"] == 0


def test_anomaly_excluded_from_prime_when_parameter_set(params):
    a = compute_avantage(40000, "Marche/running", "anomalie", 0, params)
    assert a["eligible_prime"] is False


def test_anomaly_kept_when_parameter_disabled(params):
    p = Params.from_mapping({**params.as_mapping(), "exclure_anomalies_prime": "false"})
    assert compute_avantage(40000, "Marche/running", "anomalie", 0, p)["eligible_prime"] is True


@pytest.mark.parametrize("nb, eligible", [(0, False), (14, False), (15, True), (80, True)])
def test_bien_etre_threshold(params, nb, eligible):
    a = compute_avantage(43600, "Transports en commun", "non_concerne", nb, params)
    assert a["eligible_bien_etre"] is eligible
    assert a["jours_bien_etre"] == (5 if eligible else 0)
    assert a["cout_bien_etre"] == pytest.approx(5 * 43600 / 218 if eligible else 0)


def test_cout_journee(params):
    assert cout_journee(43600, params) == pytest.approx(200.0)


def test_rate_change_changes_cost(params):
    p = Params.from_mapping({**params.as_mapping(), "taux_prime": "0.07"})
    assert compute_avantage(40000, "Vélo/Trottinette/Autres", "conforme", 0, p)["montant_prime"] == pytest.approx(2800)


def test_summarize(params):
    rows = [
        compute_avantage(40000, "Marche/running", "conforme", 20, params),
        compute_avantage(30000, "Marche/running", "anomalie", 2, params),
        compute_avantage(50000, "Transports en commun", "non_concerne", 15, params),
    ]
    s = summarize(rows)
    assert s["nb_salaries"] == 3
    assert s["nb_eligibles_prime"] == 1
    assert s["cout_prime"] == pytest.approx(2000)
    assert s["nb_anomalies_trajet"] == 1
    assert s["nb_eligibles_bien_etre"] == 2
    assert s["jours_bien_etre"] == 10
    assert s["cout_total"] == pytest.approx(2000 + 5 * 40000 / 218 + 5 * 50000 / 218)


# ------------------------------------------- règle des 50 % de jours ouvrés (trajets Strava)
@pytest.mark.parametrize("jours_trajet, jours_ouvres, conforme", [
    (11, 22, True), (10, 22, False), (22, 22, True), (0, 20, False), (9, 17, True), (8, 17, False)])
def test_mois_conforme_a_partir_de_50_pourcent(params, jours_trajet, jours_ouvres, conforme):
    assert mois_conforme(jours_trajet, jours_ouvres, params) is conforme


def test_seuil_parametrable(params):
    p = Params.from_mapping({**params.as_mapping(), "taux_min_jours_trajet": "0.75"})
    assert mois_conforme(15, 20, p) is True and mois_conforme(14, 20, p) is False


@pytest.mark.parametrize("mois, montant", [(12, 2000.0), (6, 1000.0), (1, 2000.0 / 12)])
def test_prime_au_prorata_des_mois_conformes(params, mois, montant):
    a = compute_avantage(40000, "Vélo/Trottinette/Autres", "conforme", 0, params, nb_mois_conformes=mois)
    assert a["eligible_prime"] is True and a["montant_prime"] == pytest.approx(montant)
    assert a["nb_mois_trajet_conformes"] == mois


def test_aucun_mois_conforme_pas_de_prime(params):
    a = compute_avantage(40000, "Vélo/Trottinette/Autres", "conforme", 0, params, nb_mois_conformes=0)
    assert a["eligible_prime"] is False and a["montant_prime"] == 0


def test_moyen_non_sportif_jamais_de_prime_meme_avec_trajets(params):
    a = compute_avantage(40000, "Transports en commun", "non_concerne", 0, params, nb_mois_conformes=12)
    assert a["eligible_prime"] is False and a["montant_prime"] == 0
