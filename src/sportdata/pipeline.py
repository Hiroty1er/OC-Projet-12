"""Orchestration légère « étape -> test » (même principe que le flow Kestra du projet 10).

Un cycle enchaîne des étapes de traitement, chacune suivie de son étape de
test (`test_<étape>`). Chaque étape est tracée dans monitoring.pipeline_run
(avec l'identifiant du cycle) et ses logs dans monitoring.run_log. Le cycle
s'arrête à la première étape en échec : un traitement dont le test échoue
n'est jamais suivi de la publication des résultats.

Utilisé par l'initialisation (conteneur sportdata-init) et par le recalcul de la
couche gold (conteneur spark) : compatible Python 3.8.
"""
from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from typing import Callable, List, Optional, Sequence

from sportdata.monitoring.runs import RunContext, track_run

log = logging.getLogger(__name__)


class ValidationFailed(AssertionError):
    """Un test du pipeline a détecté des données non conformes."""


class CycleFailed(RuntimeError):
    """Un cycle s'est arrêté sur une étape en échec."""


@dataclass(frozen=True)
class Step:
    name: str
    fn: Callable[[RunContext], None]

    @property
    def is_test(self) -> bool:
        return self.name.startswith("test_")


@dataclass
class CycleResult:
    id_cycle: str
    ok: bool
    failed_step: Optional[str] = None
    error: Optional[str] = None

    def raise_for_failure(self) -> None:
        if not self.ok:
            raise CycleFailed(f"cycle {self.id_cycle} arrêté à l'étape {self.failed_step} : {self.error}")


def new_cycle_id() -> str:
    return uuid.uuid4().hex[:12]


def run_cycle(recorder, steps: Sequence[Step], cycle_id: Optional[str] = None) -> CycleResult:
    """Exécute les étapes dans l'ordre et s'arrête à la première en échec."""
    cycle_id = cycle_id or new_cycle_id()
    log.info("cycle %s : %s", cycle_id, " -> ".join(s.name for s in steps))
    for step in steps:
        try:
            with track_run(recorder, step.name, cycle_id=cycle_id) as ctx:
                step.fn(ctx)
        except Exception as exc:  # noqa: BLE001 – l'échec est tracé par track_run
            kind = "test" if step.is_test else "étape"
            log.error("cycle %s arrêté : %s %s en échec (%s)", cycle_id, kind, step.name, exc)
            return CycleResult(cycle_id, False, step.name, f"{type(exc).__name__}: {exc}"[:2000])
    log.info("cycle %s terminé avec succès", cycle_id)
    return CycleResult(cycle_id, True)


def assert_no_issues(issues: List[str], what: str) -> None:
    """Journalise chaque anomalie (visible dans Grafana) puis lève ValidationFailed s'il y en a."""
    if not issues:
        log.info("%s : tous les contrôles sont conformes", what)
        return
    for issue in issues:
        log.error("%s : %s", what, issue)
    raise ValidationFailed(f"{what} : {len(issues)} contrôle(s) en échec – " + " ; ".join(issues))
