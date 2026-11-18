"""Connexions PostgreSQL avec le rôle applicatif à moindre privilège.

Les erreurs transitoires (base en démarrage ou en arrêt, refus réseau, nom d'hôte pas encore
résolu) sont réessayées : au redémarrage de la machine, Docker relance tous les conteneurs
en même temps sans respecter depends_on, et PostgreSQL peut encore rejouer son WAL.
Les autres erreurs (authentification, base absente…) sont remontées immédiatement.
"""
from __future__ import annotations

import logging
import os
import time
from typing import Callable, Tuple

import psycopg

from sportdata.config import env

log = logging.getLogger(__name__)

TRANSIENT_MARKERS = (
    "the database system is starting up",
    "the database system is shutting down",
    "the database system is in recovery mode",
    "connection refused",
    "could not translate host name",
)


def retry_settings() -> Tuple[int, float]:
    """(nombre de tentatives, attente entre deux tentatives en secondes) – 30 × 2 s par défaut."""
    return int(os.environ.get("PG_CONNECT_RETRIES", "30")), float(os.environ.get("PG_CONNECT_DELAY_S", "2"))


def _is_transient(exc: Exception) -> bool:
    message = str(exc).lower()
    return any(marker in message for marker in TRANSIENT_MARKERS)


def connect(dbname: str, user: str = "app_writer", password_var: str = "APP_WRITER_PASSWORD",
            autocommit: bool = False, sleep: Callable[[float], None] = time.sleep) -> psycopg.Connection:
    retries, delay = retry_settings()
    for attempt in range(1, retries + 1):
        try:
            return psycopg.connect(host=env("PG_HOST", "localhost"), port=int(env("PG_PORT", "5432")),
                                   dbname=dbname, user=user, password=env(password_var),
                                   autocommit=autocommit, application_name="sportdata")
        except psycopg.OperationalError as exc:
            if attempt >= retries or not _is_transient(exc):
                raise
            log.warning("PostgreSQL indisponible (%s), tentative %d/%d : nouvel essai dans %.0f s",
                        str(exc).strip().splitlines()[-1], attempt, retries, delay)
            sleep(delay)
    raise AssertionError("inatteignable")
