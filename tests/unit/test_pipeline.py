"""Orchestration « étape -> test » : ordre, arrêt au premier échec, traçabilité."""
import logging

import pytest

from sportdata.monitoring.runs import MemoryRecorder
from sportdata.pipeline import CycleFailed, Step, ValidationFailed, assert_no_issues, run_cycle


def _step(name, calls, fail=None):
    def fn(ctx):
        calls.append(name)
        if fail:
            raise fail
        ctx.rows_out = 1
    return Step(name, fn)


def test_steps_run_in_order_with_same_cycle():
    rec, calls = MemoryRecorder(), []
    result = run_cycle(rec, [_step("gold", calls), _step("test_gold", calls)], cycle_id="c1")
    assert calls == ["gold", "test_gold"]
    assert result.ok and result.id_cycle == "c1" and result.failed_step is None
    assert [(r["job_name"], r["status"], r["id_cycle"]) for r in rec.runs] == [
        ("gold", "success", "c1"), ("test_gold", "success", "c1")]


def test_cycle_stops_at_first_failed_test():
    rec, calls = MemoryRecorder(), []
    result = run_cycle(rec, [
        _step("gold", calls),
        _step("test_gold_calcul", calls, fail=ValidationFailed("prime > 50 %")),
        _step("gold_publication", calls),
    ])
    assert calls == ["gold", "test_gold_calcul"]          # la publication n'a pas lieu
    assert not result.ok and result.failed_step == "test_gold_calcul"
    assert "prime > 50 %" in result.error
    assert [r["status"] for r in rec.runs] == ["success", "failed"]


def test_cycle_stops_on_processing_error_too():
    rec, calls = MemoryRecorder(), []
    result = run_cycle(rec, [_step("gold", calls, fail=RuntimeError("MinIO indisponible")),
                             _step("test_gold", calls)])
    assert calls == ["gold"] and result.failed_step == "gold"


def test_raise_for_failure():
    rec = MemoryRecorder()
    result = run_cycle(rec, [_step("test_rh", [], fail=ValidationFailed("doublons"))])
    with pytest.raises(CycleFailed, match="test_rh"):
        result.raise_for_failure()
    run_cycle(rec, [_step("ok", [])]).raise_for_failure()   # ne lève rien


def test_cycle_id_is_generated():
    a = run_cycle(MemoryRecorder(), [_step("x", [])])
    b = run_cycle(MemoryRecorder(), [_step("x", [])])
    assert a.id_cycle and a.id_cycle != b.id_cycle


def test_step_is_test():
    assert Step("test_silver", lambda c: None).is_test
    assert not Step("gold_publication", lambda c: None).is_test


def test_assert_no_issues_logs_each_issue_and_raises(caplog):
    rec = MemoryRecorder()
    with caplog.at_level(logging.INFO):
        result = run_cycle(rec, [Step("test_gold_calcul", lambda ctx: assert_no_issues(
            ["2 salariés en double", "coût négatif"], "couche gold"))])
    assert result.failed_step == "test_gold_calcul"
    assert "2 contrôle(s) en échec" in result.error
    messages = [l["message"] for l in rec.runs[0]["logs"] if l["level"] == "ERROR"]
    assert any("2 salariés en double" in m for m in messages)
    assert any("coût négatif" in m for m in messages)


def test_assert_no_issues_passes_when_empty():
    assert_no_issues([], "couche gold")
