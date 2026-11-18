"""Connexions PostgreSQL avec le rôle applicatif à moindre privilège."""
from __future__ import annotations

import psycopg

from sportdata.config import env


def connect(dbname: str, user: str = "app_writer", password_var: str = "APP_WRITER_PASSWORD",
            autocommit: bool = False) -> psycopg.Connection:
    return psycopg.connect(host=env("PG_HOST", "localhost"), port=int(env("PG_PORT", "5432")),
                           dbname=dbname, user=user, password=env(password_var),
                           autocommit=autocommit, application_name="sportdata")
