"""Paramètres métier : typage, validation et version (traçabilité des recalculs)."""
import pytest

from sportdata.params import Params


def test_typed_values(params):
    assert params.taux_prime == pytest.approx(0.05)
    assert params.nb_jours_bien_etre == 5
    assert params.min_activites_bien_etre == 15
    assert params.max_km_marche == 15.0
    assert params.max_km_velo == 25.0
    assert params.jours_ouvres_annuels == 218
    assert params.exclure_anomalies_prime is True
    assert params.taux_min_jours_trajet == pytest.approx(0.5)


def test_version_changes_when_a_value_changes(params):
    other = Params.from_mapping({**params.as_mapping(), "taux_prime": "0.07"})
    assert other.version != params.version
    assert Params.from_mapping(params.as_mapping()).version == params.version


@pytest.mark.parametrize("key, value", [
    ("taux_prime", "1.5"),
    ("taux_prime", "-0.1"),
    ("min_activites_bien_etre", "-1"),
    ("max_km_marche", "0"),
    ("jours_ouvres_annuels", "0"),
    ("taux_min_jours_trajet", "1.2"),
    ("taux_min_jours_trajet", "-0.5"),
])
def test_invalid_values_are_rejected(params, key, value):
    with pytest.raises(ValueError):
        Params.from_mapping({**params.as_mapping(), key: value})


def test_missing_key_is_rejected(params):
    mapping = params.as_mapping()
    del mapping["taux_prime"]
    with pytest.raises(KeyError):
        Params.from_mapping(mapping)
