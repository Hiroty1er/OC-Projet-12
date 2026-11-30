"""Modèle Excel de saisie RH : colonnes, listes déroulantes, mode d'emploi."""
from openpyxl import load_workbook

from sportdata.referentiel import SPORTS
from sportdata.saisie.modele import COLUMNS, build_template


def _validations(ws):
    return {str(dv.sqref).split(":")[0]: dv for dv in ws.data_validations.dataValidation}


def test_modele_vierge(tmp_path):
    path = tmp_path / "modele.xlsx"
    build_template(path)
    wb = load_workbook(path)
    assert wb.sheetnames == ["Saisie", "Mode d'emploi", "Listes"]
    ws = wb["Saisie"]
    assert [c.value for c in ws[1]] == COLUMNS
    assert ws.max_row == 1 and ws.freeze_panes == "A2"
    assert wb["Listes"].sheet_state == "hidden"
    listes = wb["Listes"]
    assert [c.value for c in listes["A"][1:] if c.value] == list(SPORTS)
    assert "Trajet domicile-travail" in " ".join(str(c.value) for row in wb["Mode d'emploi"] for c in row if c.value)


def test_listes_deroulantes(tmp_path):
    path = tmp_path / "modele.xlsx"
    build_template(path, ids_salaries=[19841, 59019])
    wb = load_workbook(path)
    dv = _validations(wb["Saisie"])
    col = {name: chr(ord("A") + i) for i, name in enumerate(COLUMNS)}
    assert dv[f"{col['Sport']}2"].type == "list" and "Listes!$A$2" in dv[f"{col['Sport']}2"].formula1
    assert dv[f"{col['Trajet domicile-travail']}2"].formula1 == '"Oui,Non"'
    assert dv[f"{col['ID salarié']}2"].type == "list"
    assert [c.value for c in wb["Listes"]["C"][1:] if c.value] == [19841, 59019]
    assert dv[f"{col['Durée (min)']}2"].type == "whole"
    assert dv[f"{col['Date']}2"].type == "date"


def test_exemples_ecrits(tmp_path):
    path = tmp_path / "modele.xlsx"
    build_template(path, exemples=[{"N° saisie": 1, "ID salarié": 59019, "Sport": "Vélo"}])
    ws = load_workbook(path)["Saisie"]
    assert ws.max_row == 2 and ws["A2"].value == 1 and ws["F2"].value == "Vélo"
