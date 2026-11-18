"""Nettoyage des fichiers RH / Sport (qualité constatée dans docs/analyse_besoin.md)."""
import pandas as pd
import pytest

from sportdata.rh import cleaning as c


@pytest.mark.parametrize("raw, expected", [
    ("Runing", "Course à pied"),          # faute de frappe du fichier source
    (" Randonnée ", "Randonnée"),
    ("tennis de table", "Tennis de table"),
    ("Équitation", "Équitation"),
    (None, None),
    ("", None),
    (float("nan"), None),
])
def test_normalize_sport(raw, expected):
    assert c.normalize_sport(raw) == expected


def test_normalize_sport_unknown_is_rejected():
    with pytest.raises(ValueError):
        c.normalize_sport("Quidditch")


@pytest.mark.parametrize("raw, expected", [
    ("véhicule thermique/électrique", "Véhicule thermique/électrique"),
    ("Marche/running", "Marche/running"),
    ("MARCHE/RUNNING", "Marche/running"),
    ("Vélo/Trottinette/Autres", "Vélo/Trottinette/Autres"),
    ("Transports en commun", "Transports en commun"),
])
def test_normalize_moyen(raw, expected):
    assert c.normalize_moyen(raw) == expected


def test_moyens_sportifs_and_categories():
    assert c.MOYENS["Marche/running"] == (True, "marche")
    assert c.MOYENS["Vélo/Trottinette/Autres"] == (True, "velo")
    assert c.MOYENS["Transports en commun"] == (False, None)
    assert c.MOYENS["Véhicule thermique/électrique"] == (False, None)


def test_sports_sans_distance():
    assert c.SPORTS["Escalade"] is False
    assert c.SPORTS["Course à pied"] is True
    assert c.SPORTS["Randonnée"] is True


@pytest.mark.parametrize("address, issues", [
    ("128 Rue du Port, 34000 Frontignan", []),
    ("Av. de La Mer, 34470 Pérols", ["sans_numero"]),
    ("Av. de la Mer, Montpellier", ["sans_numero", "sans_code_postal"]),
    ("Rue du Ctre, 34160 Saint-Drézéry", ["sans_numero", "abreviation_tronquee"]),
])
def test_address_quality_issues(address, issues):
    assert c.address_quality_issues(address) == issues


def _rh_frames():
    rh = pd.DataFrame({
        "ID salarié": [1, 2],
        "Nom": ["Mendes", "Morvan"],
        "Prénom": ["Juliette", "Laurence"],
        "Date de naissance": pd.to_datetime(["1990-01-01", "1985-05-05"]),
        "BU": ["Ventes", "R&D"],
        "Date d'embauche": pd.to_datetime(["2020-01-01", "2021-02-02"]),
        "Salaire brut": [40000, 50000],
        "Type de contrat": ["CDI", "CDD"],
        "Nombre de jours de CP": [25, 27],
        "Adresse du domicile": ["1 Rue A, 34000 Montpellier", "2 Rue B, 34970 Lattes"],
        "Moyen de déplacement": ["Marche/running", "véhicule thermique/électrique"],
    })
    sport = pd.DataFrame({"ID salarié": [1, 2], "Pratique d'un sport": ["Runing", None]})
    return rh, sport


def test_clean_rh_merges_and_renames():
    rh, sport = _rh_frames()
    df = c.clean_rh(rh, sport)
    assert list(df.columns) == c.CLEAN_COLUMNS
    row = df.set_index("id_salarie").loc[1]
    assert row["sport_declare"] == "Course à pied"
    assert df.set_index("id_salarie").loc[2, "moyen_deplacement"] == "Véhicule thermique/électrique"
    assert df.set_index("id_salarie").loc[2, "sport_declare"] is None


def test_clean_rh_rejects_duplicate_ids():
    rh, sport = _rh_frames()
    rh.loc[1, "ID salarié"] = 1
    with pytest.raises(ValueError, match="dupliqu"):
        c.clean_rh(rh, sport)


def test_clean_rh_rejects_unknown_employee_in_sport_file():
    rh, sport = _rh_frames()
    sport.loc[1, "ID salarié"] = 999
    with pytest.raises(ValueError, match="inconnu"):
        c.clean_rh(rh, sport)


def test_clean_rh_on_real_files(raw_dir):
    df = c.clean_rh(pd.read_excel(raw_dir / "donnees_rh.xlsx"), pd.read_excel(raw_dir / "donnees_sportives.xlsx"))
    assert len(df) == 161
    assert df["id_salarie"].is_unique
    assert "Runing" not in set(df["sport_declare"].dropna())
    assert set(df["moyen_deplacement"]) <= set(c.MOYENS)
