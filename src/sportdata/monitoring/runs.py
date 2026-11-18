"""Traçabilité des exécutions : état, durée, volumétrie et logs de chaque étape.

Chaque étape du pipeline s'exécute dans `track_run(...)`, qui écrit :
- une ligne dans dwh.monitoring.pipeline_run (état, durée, cycle) ;
- les logs émis pendant l'étape dans dwh.monitoring.run_log (avec la trace
  complète de l'exception en cas d'échec), consultables dans Grafana pour
  diagnostiquer un test en échec.

Compatible Python 3.8 : ce module est aussi utilisé dans l'image Spark.
"""
from __future__ import annotations

import json
import logging
import threading
import traceback
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import List, Optional

log = logging.getLogger(__name__)

MAX_LOG_LINES = 1000          # au-delà, les lignes sont comptées mais pas conservées
MAX_MESSAGE_LENGTH = 20000


@dataclass
class RunContext:
    job_name: str
    run_id: Optional[int] = None
    id_cycle: Optional[str] = None
    rows_in: Optional[int] = None
    rows_out: Optional[int] = None
    details: dict = field(default_factory=dict)


# ------------------------------------------------------------ capture des logs
_capture_stack = threading.local()


class _StepLogCapture(logging.Handler):
    """Collecte les logs de l'étape en cours (thread courant, étape la plus interne)."""

    def __init__(self):
        super().__init__(level=logging.INFO)
        self.thread_id = threading.get_ident()
        self.records: List[dict] = []
        self.dropped = 0

    def _is_active(self) -> bool:
        stack = getattr(_capture_stack, "items", [])
        return bool(stack) and stack[-1] is self

    def emit(self, record: logging.LogRecord) -> None:
        if record.thread != self.thread_id or record.name == __name__ or not self._is_active():
            return  # les messages de début / fin d'étape restent dans la sortie standard
        if len(self.records) >= MAX_LOG_LINES:
            self.dropped += 1
            return
        try:
            message = record.getMessage()
        except Exception:  # noqa: BLE001 – un log mal formé ne doit pas faire échouer l'étape
            message = str(record.msg)
        if record.exc_info:
            message += "\n" + "".join(traceback.format_exception(*record.exc_info))
        self.add(record.levelname, record.name, message, datetime.fromtimestamp(record.created, timezone.utc))

    def add(self, level: str, logger_name: str, message: str, logged_at: Optional[datetime] = None) -> None:
        self.records.append({"logged_at": logged_at or datetime.now(timezone.utc), "level": level,
                             "logger": logger_name, "message": message[:MAX_MESSAGE_LENGTH]})

    def result(self) -> List[dict]:
        if self.dropped:
            self.add("WARNING", "sportdata.monitoring", f"… logs tronqués : {self.dropped} lignes ignorées")
        return self.records


@contextmanager
def _capture_logs():
    root = logging.getLogger()
    handler = _StepLogCapture()
    previous_level = root.level
    if root.getEffectiveLevel() > logging.INFO:
        root.setLevel(logging.INFO)
    stack = getattr(_capture_stack, "items", None)
    if stack is None:
        stack = _capture_stack.items = []
    stack.append(handler)
    root.addHandler(handler)
    try:
        yield handler
    finally:
        root.removeHandler(handler)
        stack.remove(handler)
        root.setLevel(previous_level)


# ---------------------------------------------------------------- enregistreurs
class MemoryRecorder:
    """Enregistreur en mémoire (tests)."""

    def __init__(self):
        self.runs: List[dict] = []

    def start(self, job_name: str, cycle_id: Optional[str] = None) -> int:
        self.runs.append({"job_name": job_name, "status": "running", "id_cycle": cycle_id,
                          "started_at": datetime.now(timezone.utc), "logs": []})
        return len(self.runs) - 1

    def save_logs(self, run_id: int, logs: List[dict]) -> None:
        self.runs[run_id]["logs"] = list(logs)

    def finish(self, run_id: int, status: str, ctx: RunContext, error: Optional[str] = None) -> None:
        self.runs[run_id].update(status=status, ended_at=datetime.now(timezone.utc), rows_in=ctx.rows_in,
                                 rows_out=ctx.rows_out, details=ctx.details, error_message=error)


class PostgresRecorder:
    """Enregistreur dans dwh.monitoring (connexion dédiée, autocommit, psycopg 3)."""

    def __init__(self, connect_fn=None):
        if connect_fn is None:
            from sportdata.db import connect

            def connect_fn():
                return connect("dwh", autocommit=True)
        self.conn = connect_fn()

    def start(self, job_name: str, cycle_id: Optional[str] = None) -> int:
        return self.conn.execute(
            "INSERT INTO monitoring.pipeline_run (job_name, status, id_cycle) VALUES (%s, 'running', %s) "
            "RETURNING id_run", (job_name, cycle_id)).fetchone()[0]

    def save_logs(self, run_id: int, logs: List[dict]) -> None:
        if not logs:
            return
        with self.conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO monitoring.run_log (id_run, logged_at, level, logger, message) "
                "VALUES (%s, %s, %s, %s, %s)",
                [(run_id, r["logged_at"], r["level"], r["logger"], r["message"]) for r in logs])

    def finish(self, run_id: int, status: str, ctx: RunContext, error: Optional[str] = None) -> None:
        self.conn.execute(
            "UPDATE monitoring.pipeline_run SET status=%s, ended_at=now(), rows_in=%s, rows_out=%s, "
            "details=%s, error_message=%s WHERE id_run=%s",
            (status, ctx.rows_in, ctx.rows_out, json.dumps(ctx.details, default=str), error, run_id))

    def record_volume(self, layer: str, table: str, count: int) -> None:
        self.conn.execute("INSERT INTO monitoring.table_volume (layer, table_name, row_count) VALUES (%s,%s,%s)",
                          (layer, table, count))

    def purge_logs(self, days: int = 30) -> None:
        """Supprime les logs des étapes réussies de plus de `days` jours (les échecs sont conservés)."""
        self.conn.execute(
            "DELETE FROM monitoring.run_log l USING monitoring.pipeline_run r WHERE l.id_run = r.id_run "
            "AND r.status = 'success' AND r.started_at < now() - make_interval(days => %s)", (days,))


def _save_logs(recorder, run_id: int, logs: List[dict]) -> None:
    try:
        recorder.save_logs(run_id, logs)
    except Exception:  # noqa: BLE001 – l'échec de la journalisation ne doit pas masquer celui de l'étape
        log.warning("logs de l'exécution %s non enregistrés", run_id, exc_info=True)


@contextmanager
def track_run(recorder, job_name: str, cycle_id: Optional[str] = None):
    run_id = recorder.start(job_name, cycle_id)
    ctx = RunContext(job_name, run_id=run_id, id_cycle=cycle_id)
    log.info("début de l'étape %s (exécution %s, cycle %s)", job_name, run_id, cycle_id)
    with _capture_logs() as capture:
        try:
            yield ctx
        except BaseException as exc:
            capture.add("ERROR", job_name, "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
            error = f"{type(exc).__name__}: {exc}"[:2000]
            failed = True
        else:
            failed = False
        logs = capture.result()
    _save_logs(recorder, run_id, logs)
    if failed:
        recorder.finish(run_id, "failed", ctx, error)
        log.error("échec de l'étape %s : %s", job_name, error)
        raise
    recorder.finish(run_id, "success", ctx)
    log.info("fin de l'étape %s : lignes lues=%s, écrites=%s", job_name, ctx.rows_in, ctx.rows_out)
