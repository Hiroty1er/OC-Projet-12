"""Suivi des exécutions du pipeline (état, volumétrie, cycle et logs de chaque étape)."""
import logging

import pytest

from sportdata.monitoring.runs import MemoryRecorder, PostgresRecorder, track_run

log = logging.getLogger("sportdata.test")


def test_success_run_is_recorded():
    rec = MemoryRecorder()
    with track_run(rec, "generator") as run:
        run.rows_in = 161
        run.rows_out = 4200
        run.details["seed"] = 42
    r = rec.runs[0]
    assert r["job_name"] == "generator" and r["status"] == "success"
    assert (r["rows_in"], r["rows_out"]) == (161, 4200)
    assert r["details"] == {"seed": 42}
    assert r["ended_at"] >= r["started_at"]


def test_failed_run_is_recorded_and_reraised():
    rec = MemoryRecorder()
    with pytest.raises(RuntimeError):
        with track_run(rec, "rh_loader"):
            raise RuntimeError("boom")
    assert rec.runs[0]["status"] == "failed"
    assert "boom" in rec.runs[0]["error_message"]


def test_cycle_and_run_id_are_exposed():
    rec = MemoryRecorder()
    with track_run(rec, "test_rh", cycle_id="c42") as run:
        assert run.run_id == 0
    assert rec.runs[0]["id_cycle"] == "c42"


# ------------------------------------------------------------- logs par étape
def test_logs_emitted_during_step_are_attached_to_the_run():
    rec = MemoryRecorder()
    with track_run(rec, "test_gold"):
        log.info("contrôle 1 conforme")
        log.warning("contrôle 2 en alerte")
        log.debug("détail ignoré")
    logs = rec.runs[0]["logs"]
    assert [(l["level"], l["message"]) for l in logs] == [
        ("INFO", "contrôle 1 conforme"), ("WARNING", "contrôle 2 en alerte")]
    assert logs[0]["logger"] == "sportdata.test" and logs[0]["logged_at"] is not None


def test_traceback_is_logged_when_step_fails():
    rec = MemoryRecorder()
    with pytest.raises(ValueError):
        with track_run(rec, "test_silver"):
            raise ValueError("écart silver / source")
    errors = [l for l in rec.runs[0]["logs"] if l["level"] == "ERROR"]
    assert errors and "Traceback" in errors[-1]["message"] and "écart silver / source" in errors[-1]["message"]


def test_logs_outside_step_are_not_captured_and_handler_is_removed():
    root = logging.getLogger()
    handlers_before = list(root.handlers)
    level_before = root.level
    rec = MemoryRecorder()
    log.info("avant")
    with track_run(rec, "etape"):
        log.info("pendant")
    log.info("après")
    assert [l["message"] for l in rec.runs[0]["logs"]] == ["pendant"]
    assert root.handlers == handlers_before and root.level == level_before


def test_nested_steps_keep_their_own_logs():
    rec = MemoryRecorder()
    with track_run(rec, "parent"):
        log.info("parent")
        with track_run(rec, "enfant"):
            log.info("enfant")
    assert [l["message"] for l in rec.runs[0]["logs"]] == ["parent"]
    assert [l["message"] for l in rec.runs[1]["logs"]] == ["enfant"]


def test_log_volume_is_capped():
    rec = MemoryRecorder()
    with track_run(rec, "bavard"):
        for i in range(5000):
            log.info("ligne %s", i)
    logs = rec.runs[0]["logs"]
    assert len(logs) <= 1001 and "tronqué" in logs[-1]["message"]


# ------------------------------------------------- enregistreur PostgreSQL
class _FakeCursor:
    def __init__(self, calls):
        self.calls = calls

    def executemany(self, sql, rows):
        self.calls.append((sql, list(rows)))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _FakeConn:
    def __init__(self):
        self.calls = []

    def execute(self, sql, params=None):
        self.calls.append((sql, params))

        class _R:
            @staticmethod
            def fetchone():
                return (7,)
        return _R()

    def cursor(self):
        return _FakeCursor(self.calls)


def test_postgres_recorder_writes_cycle_and_logs():
    conn = _FakeConn()
    rec = PostgresRecorder(connect_fn=lambda: conn)
    with track_run(rec, "test_gold_calcul", cycle_id="c1"):
        log.error("prime > %s %% du salaire", 50)
    insert_run = conn.calls[0]
    assert "id_cycle" in insert_run[0] and insert_run[1] == ("test_gold_calcul", "c1")
    log_inserts = [c for c in conn.calls if "monitoring.run_log" in c[0]]
    assert log_inserts and log_inserts[0][1][0][0] == 7
    assert log_inserts[0][1][0][2] == "ERROR" and "prime > 50 % du salaire" in log_inserts[0][1][0][4]
