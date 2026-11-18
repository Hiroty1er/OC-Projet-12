"""Point 2 : attente de Metabase – réessayer les erreurs transitoires, échouer vite sur les erreurs définitives."""
import pytest
import requests

from sportdata.bi import metabase_provision as mp


@pytest.mark.parametrize("exc", [
    requests.ConnectionError("refusé"), requests.ReadTimeout("lent"), ValueError("JSON invalide"),
    mp.MetabaseError("POST", "/setup", 503, "démarrage"), mp.MetabaseError("GET", "/x", 502, ""),
])
def test_transient_errors(exc):
    assert mp.is_transient(exc)


@pytest.mark.parametrize("status", [400, 401, 403, 404])
def test_definitive_errors(status):
    assert not mp.is_transient(mp.MetabaseError("POST", "/session", status, "mot de passe incorrect"))


def test_call_raises_metabase_error_with_status(monkeypatch):
    class Resp:
        status_code, text, content = 401, "Unauthenticated", b"x"
    mb = mp.Metabase("http://metabase:3000")
    monkeypatch.setattr(mb.s, "request", lambda *a, **k: Resp())
    with pytest.raises(mp.MetabaseError) as err:
        mb.call("POST", "/session")
    assert err.value.status == 401


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def test_retries_transient_errors_until_metabase_is_ready():
    clock, calls = Clock(), []

    def provision():
        calls.append(1)
        if len(calls) < 3:
            raise requests.ReadTimeout("Metabase démarre")
        return {"url": "ok"}
    assert mp.main(provision_fn=provision, wait_s=900, sleep=clock.sleep, clock=clock) == {"url": "ok"}
    assert len(calls) == 3


def test_definitive_error_fails_immediately():
    clock, calls = Clock(), []

    def provision():
        calls.append(1)
        raise mp.MetabaseError("POST", "/session", 401, "mot de passe incorrect")
    with pytest.raises(mp.MetabaseError):
        mp.main(provision_fn=provision, wait_s=900, sleep=clock.sleep, clock=clock)
    assert len(calls) == 1 and clock.t == 0          # pas d'attente inutile


def test_gives_up_after_wait_budget():
    clock = Clock()

    def provision():
        raise requests.ConnectionError("Metabase arrêté")
    with pytest.raises(requests.ConnectionError):
        mp.main(provision_fn=provision, wait_s=120, sleep=clock.sleep, clock=clock)
    assert 120 <= clock.t <= 130


def test_wait_budget_comes_from_environment(monkeypatch):
    clock = Clock()
    monkeypatch.setenv("METABASE_WAIT_SECONDS", "30")

    def provision():
        raise requests.ConnectionError("Metabase arrêté")
    with pytest.raises(requests.ConnectionError):
        mp.main(provision_fn=provision, sleep=clock.sleep, clock=clock)
    assert clock.t <= 40


# ------------------------------------------------------------- cartes du tableau de bord
def test_dashboard_shows_monthly_commute_compliance():
    from sportdata.bi.metabase_provision import CARDS
    sql = {key: query for key, _title, query, *_ in CARDS}
    assert "gold.trajet_mensuel" in sql["trajets_mensuels"] and "conforme" in sql["trajets_mensuels"]
    assert "nb_mois_trajet_conformes" in sql["trajets"]


def test_dashboard_cards_do_not_overlap():
    from sportdata.bi.metabase_provision import CARDS
    cells = set()
    for key, *_rest, (col, row, width, height) in CARDS:
        assert col + width <= 24, key
        for c in range(col, col + width):
            for r in range(row, row + height):
                assert (c, r) not in cells, key
                cells.add((c, r))
