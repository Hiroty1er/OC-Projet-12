"""Publication de la couche gold : bascule staging -> gold en UNE transaction (tout ou rien)."""
from contextlib import contextmanager

import pytest

from sportdata.pipeline import ValidationFailed
from spark_jobs.gold_avantages import GOLD_TABLES, KPI_COLUMNS, swap_gold


class FakeConn:
    """Connexion psycopg simulée : journal des requêtes, BEGIN / COMMIT / ROLLBACK."""

    def __init__(self, counts, fail_on=None):
        self.counts, self.fail_on, self.log = counts, fail_on, []

    @contextmanager
    def transaction(self):
        self.log.append("BEGIN")
        try:
            yield
        except BaseException:
            self.log.append("ROLLBACK")
            raise
        self.log.append("COMMIT")

    def execute(self, sql, params=None):
        self.log.append(sql)
        if self.fail_on and sql.startswith(self.fail_on):
            raise RuntimeError("connexion perdue")
        table = sql.rsplit(".", 1)[-1] if sql.startswith("SELECT count(*) FROM gold_staging.") else None
        conn = self

        class Cur:
            def fetchone(self):
                return (conn.counts.get(table),)
        return Cur()


EXPECTED = {"avantage_salarie": 4, "kpi_global": 1, "activite_mensuelle": 7, "trajet_mensuel": 36}


def test_swap_replaces_every_table_and_appends_history_in_one_transaction():
    conn = FakeConn(EXPECTED)
    swap_gold(conn, EXPECTED)
    assert conn.log[0] == "BEGIN" and conn.log[-1] == "COMMIT"
    assert conn.log.count("BEGIN") == 1
    for table, cols in GOLD_TABLES.items():
        c = ", ".join(cols)
        delete = conn.log.index(f"DELETE FROM gold.{table}")
        assert conn.log[delete + 1] == f"INSERT INTO gold.{table} ({c}) SELECT {c} FROM gold_staging.{table}"
    k = ", ".join(KPI_COLUMNS)
    assert f"INSERT INTO gold.kpi_historique ({k}) SELECT {k} FROM gold_staging.kpi_global" in conn.log
    # DELETE (MVCC) et non TRUNCATE : les lecteurs Metabase voient l'ancienne version jusqu'au COMMIT
    assert not [s for s in conn.log if s.startswith("TRUNCATE")]


def test_failure_during_swap_rolls_back_everything():
    conn = FakeConn(EXPECTED, fail_on="INSERT INTO gold.kpi_global")
    with pytest.raises(RuntimeError):
        swap_gold(conn, EXPECTED)
    assert conn.log[-1] == "ROLLBACK" and "COMMIT" not in conn.log


def test_incomplete_staging_is_never_published():
    conn = FakeConn({**EXPECTED, "avantage_salarie": 3})
    with pytest.raises(ValidationFailed, match="avantage_salarie"):
        swap_gold(conn, EXPECTED)
    assert not [s for s in conn.log if s.startswith(("DELETE", "INSERT"))]
    assert conn.log[-1] == "ROLLBACK"
