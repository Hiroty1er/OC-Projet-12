"""Règle de la note de cadrage : Marche/running <= 15 km, Vélo/Trottinette/Autres <= 25 km."""
import pytest

from sportdata.geo.validation import evaluate_trajet, seuil_km


def test_seuils(params):
    assert seuil_km("Marche/running", params) == 15
    assert seuil_km("Vélo/Trottinette/Autres", params) == 25
    assert seuil_km("Transports en commun", params) is None
    assert seuil_km("Véhicule thermique/électrique", params) is None


@pytest.mark.parametrize("moyen, km, statut", [
    ("Marche/running", 3.2, "conforme"),
    ("Marche/running", 15.0, "conforme"),       # borne incluse
    ("Marche/running", 50.0, "anomalie"),       # exemple de la note
    ("Vélo/Trottinette/Autres", 24.9, "conforme"),
    ("Vélo/Trottinette/Autres", 31.0, "anomalie"),
    ("Véhicule thermique/électrique", 80.0, "non_concerne"),
    ("Transports en commun", 12.0, "non_concerne"),
    ("Marche/running", None, "erreur"),         # distance non calculable
])
def test_evaluate_trajet(params, moyen, km, statut):
    assert evaluate_trajet(moyen, km, params) == statut


def test_seuil_follows_parameters(params):
    from sportdata.params import Params
    p = Params.from_mapping({**params.as_mapping(), "max_km_marche": "5"})
    assert evaluate_trajet("Marche/running", 6, p) == "anomalie"
