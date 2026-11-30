"""Modèle Excel de saisie manuelle des activités et trajets par le service RH.

En attendant la connexion de chaque salarié à Strava, le service RH saisit dans ce
fichier les activités sportives et les trajets domicile-travail déclarés par les
salariés. Le fichier est relu à l'initialisation puis chaque nuit à 4 h
(étape saisie_activites de sportdata-init) : chaque ligne devient une activité
du topic strava.activites (source « saisie_rh »), comptée comme une activité Strava
(journées bien-être) ou comme un trajet (prime, règle des 50 % de jours ouvrés).

    python -m sportdata.saisie.modele <fichier.xlsx> [--rh data/raw/donnees_rh.xlsx]
"""
from __future__ import annotations

import argparse
from pathlib import Path
from typing import Iterable, Optional, Sequence

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

from sportdata.referentiel import SPORTS

COLUMNS = ["N° saisie", "ID salarié", "Date", "Heure de début", "Durée (min)", "Sport", "Distance (km)",
           "Trajet domicile-travail", "Commentaire"]
WIDTHS = [11, 12, 13, 15, 13, 20, 14, 24, 45]
FORMATS = {"Date": "DD/MM/YYYY", "Heure de début": "HH:MM", "Distance (km)": "0.0"}
MAX_ROWS = 5000            # lignes couvertes par les listes déroulantes

MODE_EMPLOI = [
    ("Saisie manuelle des activités sportives et trajets domicile-travail", None),
    ("À quoi sert ce fichier ?", "En attendant que chaque salarié connecte son compte Strava, le service RH saisit ici "
     "les activités et trajets déclarés par les salariés. Une ligne = une activité ou un trajet (un aller)."),
    ("Prise en compte", "Le fichier est relu chaque nuit à 4 h. Les activités alimentent les journées bien-être "
     "(15 activités par an) ; les trajets alimentent la prime sportive (trajet sur au moins 50 % des jours ouvrés "
     "du mois). Une ligne erronée bloque toute la synchronisation : rien n'est publié et une alerte est envoyée "
     "dans Grafana avec le numéro de ligne à corriger."),
    ("N° saisie", "Obligatoire, unique, jamais réutilisé (1, 2, 3…). Il identifie la ligne : modifier une ligne "
     "sans changer son numéro corrige l'activité ; supprimer la ligne l'annule."),
    ("ID salarié", "Obligatoire : identifiant du fichier RH (liste déroulante)."),
    ("Date", "Obligatoire : jour de l'activité (JJ/MM/AAAA), jamais dans le futur."),
    ("Heure de début", "Facultative (HH:MM, 08:00 par défaut)."),
    ("Durée (min)", "Obligatoire : de 1 à 719 minutes."),
    ("Sport", "Obligatoire (liste déroulante). Un trajet se fait avec un sport à distance : Vélo, Marche, "
     "Course à pied…"),
    ("Distance (km)", "Obligatoire pour un trajet et pour un sport à distance (Vélo, Marche, Course à pied, Randonnée, "
     "Natation, Triathlon, Voile, Équitation) ; vide pour les autres sports (Tennis, Football…). "
     "Vitesse maximale contrôlée : 60 km/h."),
    ("Trajet domicile-travail", "Oui pour un trajet domicile-travail ; Non ou vide pour une activité sportive."),
    ("Commentaire", "Facultatif (repris dans le message Slack d'une activité du jour)."),
    ("Exemple", "N° 1 | 59019 | 24/11/2026 | 08:30 | 25 | Vélo | 6,4 | Oui | (vide)"),
]


def _col(name: str) -> str:
    return chr(ord("A") + COLUMNS.index(name))


def _listes(wb: Workbook, ids_salaries: Sequence[int]):
    ws = wb.create_sheet("Listes")
    ws.append(["Sport", "Trajet", "ID salarié"])
    sports, choix = list(SPORTS), ["Oui", "Non"]
    for i in range(max(len(sports), len(ids_salaries), len(choix))):
        ws.append([sports[i] if i < len(sports) else None, choix[i] if i < len(choix) else None,
                   ids_salaries[i] if i < len(ids_salaries) else None])
    ws.sheet_state = "hidden"
    return len(sports), len(ids_salaries)


def _validation(ws, column: str, **kw) -> None:
    dv = DataValidation(allow_blank=True, showErrorMessage=True, errorTitle="Valeur refusée", **kw)
    dv.add(f"{_col(column)}2:{_col(column)}{MAX_ROWS + 1}")
    ws.add_data_validation(dv)


def build_template(path, ids_salaries: Optional[Iterable[int]] = None, exemples: Iterable[dict] = ()) -> Path:
    """Écrit le classeur (onglets Saisie, Mode d'emploi, Listes masqué) ; `exemples` = lignes pré-remplies."""
    ids = [int(i) for i in (ids_salaries or [])]
    wb = Workbook()
    ws = wb.active
    ws.title = "Saisie"
    ws.append(COLUMNS)
    head = PatternFill("solid", fgColor="1F4E78")
    for cell, width in zip(ws[1], WIDTHS):
        cell.font, cell.fill = Font(bold=True, color="FFFFFF"), head
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[cell.column_letter].width = width
    ws.freeze_panes = "A2"
    for name, fmt in FORMATS.items():          # format de colonne : appliqué aux lignes saisies ensuite
        ws.column_dimensions[_col(name)].number_format = fmt
    for ex in exemples:
        ws.append([ex.get(c) for c in COLUMNS])
        for name, fmt in FORMATS.items():
            ws[f"{_col(name)}{ws.max_row}"].number_format = fmt

    guide = wb.create_sheet("Mode d'emploi")
    guide.column_dimensions["A"].width, guide.column_dimensions["B"].width = 26, 110
    for title, text in MODE_EMPLOI:
        guide.append([title, text])
        row = guide.max_row
        guide[f"A{row}"].font = Font(bold=True, size=14 if text is None else 11)
        guide[f"B{row}"].alignment = Alignment(wrap_text=True, vertical="top")
        guide[f"A{row}"].alignment = Alignment(vertical="top")

    nb_sports, nb_ids = _listes(wb, ids)
    _validation(ws, "Sport", type="list", formula1=f"=Listes!$A$2:$A${nb_sports + 1}",
                error="Choisir un sport de la liste.")
    _validation(ws, "Trajet domicile-travail", type="list", formula1='"Oui,Non"', error="Oui ou Non.")
    if nb_ids:
        _validation(ws, "ID salarié", type="list", formula1=f"=Listes!$C$2:$C${nb_ids + 1}",
                    error="Identifiant absent du fichier RH.")
    else:
        _validation(ws, "ID salarié", type="whole", operator="greaterThan", formula1="0",
                    error="Identifiant salarié (nombre entier).")
    _validation(ws, "N° saisie", type="whole", operator="greaterThan", formula1="0",
                error="Numéro entier positif, unique.")
    _validation(ws, "Date", type="date", operator="greaterThan", formula1="36526",      # > 01/01/2000
                error="Date au format JJ/MM/AAAA.")
    _validation(ws, "Durée (min)", type="whole", operator="between", formula1="1", formula2="719",
                error="Durée en minutes, de 1 à 719.")
    _validation(ws, "Distance (km)", type="decimal", operator="between", formula1="0", formula2="300",
                error="Distance en kilomètres.")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def ids_from_rh(rh_file: Path) -> list:
    import pandas as pd
    return sorted(int(i) for i in pd.read_excel(rh_file)["ID salarié"].dropna())


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="Modèle Excel de saisie RH des activités et trajets")
    parser.add_argument("sortie", type=Path)
    parser.add_argument("--rh", type=Path, help="fichier RH : liste déroulante des ID salariés")
    args = parser.parse_args(argv)
    ids = ids_from_rh(args.rh) if args.rh and args.rh.exists() else None
    print(build_template(args.sortie, ids_salaries=ids))


if __name__ == "__main__":
    main()
