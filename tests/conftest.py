"""Fixtures partagées par les tests unitaires."""
from datetime import date
from pathlib import Path
import os

import pytest

from sportdata.params import Params

RAW_DIR = Path(os.environ.get("RAW_DATA_DIR", Path(__file__).resolve().parents[1] / "data" / "raw"))


@pytest.fixture
def params() -> Params:
    """Paramètres par défaut de la note de cadrage."""
    return Params.from_mapping({
        "taux_prime": "0.05",
        "nb_jours_bien_etre": "5",
        "min_activites_bien_etre": "15",
        "max_km_marche": "15",
        "max_km_velo": "25",
        "jours_ouvres_annuels": "218",
        "exclure_anomalies_prime": "true",
        "adresse_entreprise": "1362 Av. des Platanes, 34970 Lattes",
        "taux_min_jours_trajet": "0.5",
    })


@pytest.fixture
def reference_date() -> date:
    return date(2026, 11, 4)


@pytest.fixture
def employees() -> list[dict]:
    """Petit échantillon représentatif (sportifs, non sportifs, sports sans distance)."""
    return [
        {"id_salarie": 1, "prenom": "Juliette", "nom": "Mendes", "sport_declare": "Course à pied"},
        {"id_salarie": 2, "prenom": "Laurence", "nom": "Morvan", "sport_declare": "Randonnée"},
        {"id_salarie": 3, "prenom": "Arthur", "nom": "Pendragon", "sport_declare": "Escalade"},
        {"id_salarie": 4, "prenom": "Thomas", "nom": "Jourdan", "sport_declare": None},
        {"id_salarie": 5, "prenom": "Margaud", "nom": "Legrand", "sport_declare": "Natation"},
        {"id_salarie": 6, "prenom": "Audrey", "nom": "Colin", "sport_declare": "Tennis"},
    ]


@pytest.fixture
def raw_dir() -> Path:
    if not (RAW_DIR / "donnees_rh.xlsx").exists():
        pytest.skip("fichiers RH non disponibles")
    return RAW_DIR
