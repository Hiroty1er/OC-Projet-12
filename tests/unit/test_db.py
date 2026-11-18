"""Connexion PostgreSQL : réessais sur les erreurs transitoires (base en démarrage, refus réseau).

Au redémarrage de la machine, Docker relance tous les conteneurs en même temps sans
respecter depends_on : l'init peut se connecter pendant que PostgreSQL rejoue son WAL
(« the database system is starting up »). Sans réessai, l'initialisation échouait et
n'était retentée qu'à la synchronisation nocturne suivante.
"""
import psycopg
import pytest

from sportdata import db


class FakeConnect:
    def __init__(self, failures):
        self.failures = list(failures)
        self.calls = 0

    def __call__(self, **kwargs):
        self.calls += 1
        if self.failures:
            raise psycopg.OperationalError(self.failures.pop(0))
        return "connexion"


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("APP_WRITER_PASSWORD", "x")
    monkeypatch.setenv("PG_CONNECT_RETRIES", "5")
    monkeypatch.setenv("PG_CONNECT_DELAY_S", "2")


@pytest.mark.parametrize("message", [
    'connection to server at "172.21.0.3", port 5432 failed: FATAL:  the database system is starting up',
    'connection to server at "172.21.0.3", port 5432 failed: FATAL:  the database system is shutting down',
    'connection to server at "172.21.0.3", port 5432 failed: Connection refused',
    'FATAL:  the database system is in recovery mode',
    'could not translate host name "postgres" to address: Name or service not known',
])
def test_connect_retries_transient_errors_then_succeeds(monkeypatch, env, message):
    fake, sleeps = FakeConnect([message, message]), []
    monkeypatch.setattr(db.psycopg, "connect", fake)
    assert db.connect("dwh", sleep=sleeps.append) == "connexion"
    assert fake.calls == 3 and sleeps == [2.0, 2.0]


def test_connect_gives_up_after_max_attempts(monkeypatch, env):
    fake = FakeConnect(["the database system is starting up"] * 10)
    monkeypatch.setattr(db.psycopg, "connect", fake)
    with pytest.raises(psycopg.OperationalError, match="starting up"):
        db.connect("dwh", sleep=lambda s: None)
    assert fake.calls == 5


def test_connect_does_not_retry_authentication_errors(monkeypatch, env):
    fake = FakeConnect(['FATAL:  password authentication failed for user "app_writer"'])
    monkeypatch.setattr(db.psycopg, "connect", fake)
    with pytest.raises(psycopg.OperationalError, match="password authentication"):
        db.connect("dwh", sleep=lambda s: None)
    assert fake.calls == 1


def test_connect_retry_defaults_cover_a_postgres_restart(monkeypatch):
    monkeypatch.delenv("PG_CONNECT_RETRIES", raising=False)
    monkeypatch.delenv("PG_CONNECT_DELAY_S", raising=False)
    retries, delay = db.retry_settings()
    assert retries * delay >= 60          # au moins une minute de reprise du WAL
