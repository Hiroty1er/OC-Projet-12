"""Outil d'export des extraits de données (service « sample », script copié dans son image)."""
import csv
import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "docker" / "sample" / "export_data_sample.py"


@pytest.fixture(scope="module")
def sample():
    spec = importlib.util.spec_from_file_location("export_data_sample", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_panel_tracks_nine_employees(sample):
    assert len(sample.PANEL_IDS) == 9 and 12497 in sample.PANEL_IDS


def test_write_csv_uses_semicolon_header_and_empty_nulls(sample, tmp_path):
    n = sample.write_csv(tmp_path, "02_postgres/rh.csv", ["id", "nom", "note"], [(1, "Mendes", None), (2, "Colin", 3.5)])
    assert n == 2
    rows = list(csv.reader((tmp_path / "02_postgres/rh.csv").open(encoding="utf-8"), delimiter=";"))
    assert rows == [["id", "nom", "note"], ["1", "Mendes", ""], ["2", "Colin", "3.5"]]


class _Cursor:
    description = [("id_salarie",), ("nom",)]

    def fetchall(self):
        return [(12497, "Mendes")]


class _Conn:
    def __init__(self):
        self.sql = []

    def execute(self, sql, params=None):
        self.sql.append((sql, params))
        return _Cursor()


def test_export_query_passes_panel_ids_as_parameter(sample, tmp_path):
    conn = _Conn()
    n = sample.export_query(conn, tmp_path, "02/rh.csv", "SELECT id_salarie, nom FROM rh.salarie WHERE id_salarie = ANY(%(ids)s)")
    assert n == 1 and conn.sql[0][1] == {"ids": sample.PANEL_IDS}
    assert (tmp_path / "02/rh.csv").read_text(encoding="utf-8").splitlines()[0] == "id_salarie;nom"


def test_strava_messages_keep_latest_sport_and_commute_events_per_employee(sample):
    def msg(emp, off, trajet):
        return {"offset": off, "value": {"op": "c", "id_salarie": emp, "trajet_domicile_travail": trajet,
                                         "date_debut": f"2026-03-{off:02d}T08:00:00+01:00"}}
    msgs = [msg(12497, i, i % 2 == 0) for i in range(1, 11)] + [msg(999, 11, False)]
    kept = sample.filter_strava_messages(msgs, {12497}, per_kind=2)
    assert [m["offset"] for m in kept] == [7, 8, 9, 10]          # 2 activités + 2 trajets les plus récents


def test_strava_volumetry_by_source_type_and_commute(sample):
    msgs = [{"value": {"source": "simulation", "type": "Vélo", "trajet_domicile_travail": True}}] * 3 + \
           [{"value": {"source": "live", "type": "Tennis", "trajet_domicile_travail": False}}]
    assert sample.strava_volumetry(msgs) == [("live", "Tennis", False, 1), ("simulation", "Vélo", True, 3)]


def test_deletion_events_do_not_break_the_export(sample):
    # une annulation (op d : saisie RH supprimée, activité retirée) n'a ni type ni date
    deletion = {"offset": 99, "value": {"op": "d", "id_salarie": 12497, "type": None, "date_debut": None,
                                        "trajet_domicile_travail": False, "source": "live"}}
    activity = {"offset": 1, "value": {"op": "c", "id_salarie": 12497, "type": "Vélo", "source": "live",
                                       "date_debut": "2026-03-01T08:00:00+01:00", "trajet_domicile_travail": False}}
    assert [m["offset"] for m in sample.filter_strava_messages([activity, deletion], {12497})] == [1]
    assert sample.strava_volumetry([activity, deletion]) == [("live", "(suppression)", False, 1),
                                                            ("live", "Vélo", False, 1)]


def test_slug_for_metabase_question_files(sample):
    assert sample.slug("Coût total des avantages (€)") == "Cout_total_des_avantages"
