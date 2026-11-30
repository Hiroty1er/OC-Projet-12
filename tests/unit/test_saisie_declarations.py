"""Saisie manuelle RH des activités et trajets (fichier Excel, en attendant Strava)."""
from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo

import pytest

from sportdata.saisie.declarations import (SOURCE, SaisieInvalide, check_saisie, empreinte, parse_saisie,
                                           plan_saisie, read_saisie)
from sportdata.saisie.modele import COLUMNS, build_template
from sportdata.strava.events import FIELDS, validate_event

PARIS = ZoneInfo("Europe/Paris")
NOW = datetime(2026, 11, 26, 12, 0, tzinfo=timezone.utc)
IDS = {59019, 19841}


def ligne(**kw):
    base = {"N° saisie": 1, "ID salarié": 59019, "Date": date(2026, 11, 24), "Heure de début": time(8, 30),
            "Durée (min)": 25, "Sport": "Vélo", "Distance (km)": 6.4, "Trajet domicile-travail": "Oui",
            "Commentaire": None}
    base.update(kw)
    return base


def parse(*rows, ids=IDS):
    return parse_saisie([(i + 2, r) for i, r in enumerate(rows)], ids, now=NOW)


# ------------------------------------------------------------ ligne -> événement
def test_une_ligne_devient_un_evenement_du_contrat_strava():
    [(n, evt)] = parse(ligne())
    assert n == 1
    assert set(evt) == set(FIELDS) and validate_event(evt) == []
    assert evt["op"] == "c" and evt["source"] == SOURCE == "saisie_rh"
    assert evt["id_salarie"] == 59019 and evt["type"] == "Vélo"
    assert evt["date_debut"] == datetime(2026, 11, 24, 8, 30, tzinfo=PARIS).isoformat()
    assert evt["date_fin"] == datetime(2026, 11, 24, 8, 55, tzinfo=PARIS).isoformat()
    assert evt["distance_m"] == 6400
    assert evt["trajet_domicile_travail"] is True
    assert evt["emis_le"] == NOW.isoformat()


def test_identifiant_stable_par_numero_de_saisie():
    [(_, a)] = parse(ligne())
    [(_, b)] = parse(ligne(**{"Durée (min)": 30, "Commentaire": "corrigé"}))
    [(_, c)] = parse(ligne(**{"N° saisie": 2}))
    assert a["id_activite"] == b["id_activite"] != c["id_activite"]


def test_valeurs_saisies_en_texte():
    [(_, evt)] = parse(ligne(**{"Date": "24/11/2026", "Heure de début": "18:05", "Distance (km)": "6,4",
                                "Trajet domicile-travail": "non", "Sport": "course a pied",
                                "ID salarié": "59019", "N° saisie": "7"}))
    assert evt["date_debut"].startswith("2026-11-24T18:05")
    assert evt["distance_m"] == 6400 and evt["trajet_domicile_travail"] is False
    assert evt["type"] == "Course à pied" and evt["id_salarie"] == 59019


def test_activite_sans_distance_et_heure_par_defaut():
    [(_, evt)] = parse(ligne(**{"Sport": "Tennis", "Distance (km)": None, "Trajet domicile-travail": None,
                                "Heure de début": None, "Durée (min)": 60, "Commentaire": "Tournoi interne"}))
    assert evt["distance_m"] is None and evt["trajet_domicile_travail"] is False
    assert evt["date_debut"].startswith("2026-11-24T08:00") and evt["commentaire"] == "Tournoi interne"


def test_lignes_vides_ignorees():
    assert parse({k: None for k in COLUMNS}) == []


@pytest.mark.parametrize("row, message", [
    (ligne(**{"N° saisie": None}), "N° saisie"),
    (ligne(**{"ID salarié": 12345}), "salarié inconnu"),
    (ligne(**{"Sport": "Curling"}), "sport inconnu"),
    (ligne(**{"Date": None}), "date"),
    (ligne(**{"Date": date(2026, 12, 1)}), "futur"),
    (ligne(**{"Durée (min)": 0}), "durée"),
    (ligne(**{"Durée (min)": 720}), "durée"),
    (ligne(**{"Distance (km)": None}), "distance"),                                      # trajet sans distance
    (ligne(**{"Sport": "Tennis", "Distance (km)": None}), "trajet"),                     # trajet en tennis
    (ligne(**{"Sport": "Tennis", "Trajet domicile-travail": "Non"}), "distance"),        # distance sans objet
    (ligne(**{"Sport": "Course à pied", "Trajet domicile-travail": "Non", "Distance (km)": None}), "distance"),
    (ligne(**{"Distance (km)": 40, "Durée (min)": 20}), "vitesse"),
    (ligne(**{"Trajet domicile-travail": "peut-être"}), "Oui ou Non"),
])
def test_ligne_refusee_avec_son_numero(row, message):
    with pytest.raises(SaisieInvalide) as err:
        parse(row)
    text = str(err.value)
    assert "ligne 2" in text and message.lower() in text.lower()


def test_numero_en_double_refuse_et_toutes_les_erreurs_listees():
    with pytest.raises(SaisieInvalide) as err:
        parse(ligne(), ligne(**{"Sport": "Curling"}), ligne(**{"N° saisie": 2, "ID salarié": 1}))
    assert len(err.value.issues) == 3
    assert "en double" in str(err.value)


def test_sans_liste_de_salaries_pas_de_controle_d_existence():
    assert len(parse(ligne(**{"ID salarié": 12345}), ids=None)) == 1


# ----------------------------------------------------------------- fichier Excel
def test_lecture_du_modele_rempli(tmp_path):
    path = tmp_path / "saisie.xlsx"
    build_template(path, ids_salaries=sorted(IDS), exemples=[ligne(), ligne(**{"N° saisie": 2, "Sport": "Tennis",
                                                                              "Distance (km)": None,
                                                                              "Trajet domicile-travail": "Non"})])
    rows = read_saisie(path)
    assert [n for n, _ in rows] == [2, 3]                 # numéros de ligne Excel
    events = parse_saisie(rows, IDS, now=NOW)
    assert [e["type"] for _, e in events] == ["Vélo", "Tennis"]


def test_fichier_absent_aucune_saisie(tmp_path):
    assert read_saisie(tmp_path / "absent.xlsx") is None


def test_colonne_manquante_refusee(tmp_path):
    from openpyxl import Workbook
    wb = Workbook()
    wb.active.title = "Saisie"
    wb.active.append(["N° saisie", "ID salarié"])
    wb.save(tmp_path / "x.xlsx")
    with pytest.raises(SaisieInvalide, match="colonne"):
        read_saisie(tmp_path / "x.xlsx")


# --------------------------------------------------- synchronisation sans doublon
def _events(*rows):
    return parse(*rows)


def _deja(events):
    return {n: {"id_activite": e["id_activite"], "id_salarie": e["id_salarie"], "empreinte": empreinte(e)}
            for n, e in events}


def test_plan_creation_modification_suppression():
    avant = _events(ligne(), ligne(**{"N° saisie": 2}), ligne(**{"N° saisie": 3}))
    apres = _events(ligne(), ligne(**{"N° saisie": 2, "Durée (min)": 40}), ligne(**{"N° saisie": 4}))
    plan = plan_saisie(apres, _deja(avant), now=NOW)
    ops = sorted((op, n) for op, n, _ in plan)
    assert ops == [("c", 4), ("d", 3), ("u", 2)]
    [suppr] = [e for op, _, e in plan if op == "d"]
    assert validate_event(suppr) == [] and suppr["id_activite"] == avant[2][1]["id_activite"]
    assert suppr["id_salarie"] == 59019


def test_plan_rejeu_sans_changement_ne_publie_rien():
    events = _events(ligne(), ligne(**{"N° saisie": 2}))
    assert plan_saisie(events, _deja(events), now=NOW) == []


def test_empreinte_ignore_la_date_d_emission():
    [(_, a)] = parse(ligne())
    b = dict(a, emis_le="2030-01-01T00:00:00+00:00", op="u")
    assert empreinte(a) == empreinte(b)


# ------------------------------------------------------------ test_saisie_activites
def test_check_saisie():
    assert check_saisie(nb_lignes=3, nb_actives=3, erreurs_livraison=0) == []
    issues = " | ".join(check_saisie(nb_lignes=3, nb_actives=2, erreurs_livraison=1))
    assert "3 saisies dans le fichier, 2 publiées" in issues and "1 événement" in issues
