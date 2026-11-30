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


def test_french_number_formatting_is_applied():
    # « 207,668 € » dans le tableau de bord : la locale fr ne suffit pas, Metabase garde ses
    # séparateurs par défaut ; on impose virgule décimale et espace pour les milliers
    calls = []

    class FakeMetabase:
        def call(self, method, path, **kw):
            calls.append((method, path, kw.get("json")))

    mp.apply_french_formatting(FakeMetabase())
    assert ("PUT", "/setting/site-locale", {"value": "fr"}) in calls
    assert ("PUT", "/setting/custom-formatting",
            {"value": {"type/Number": {"number_separators": ", "}}}) in calls


def test_provision_applies_french_formatting():
    import inspect
    assert "apply_french_formatting(mb)" in inspect.getsource(mp.provision)


# ------------------------------------- provisioning sans destruction (questions des RH conservées)
class FakeMetabaseApi:
    """État minimal de l'API Metabase : collections, cartes, tableaux de bord."""

    def __init__(self):
        self.collections, self.cards, self.dashboards, self.calls = {}, {}, {}, []
        self.next_id = 100

    def _id(self):
        self.next_id += 1
        return self.next_id

    def call(self, method, path, **kw):
        self.calls.append((method, path))
        body = kw.get("json") or {}
        parts = path.strip("/").split("/")
        if method == "DELETE":
            raise AssertionError(f"suppression interdite : {path}")
        if path == "/collection" and method == "GET":
            return [dict(c) for c in self.collections.values()]
        if path == "/collection" and method == "POST":
            cid = self._id()
            self.collections[cid] = {"id": cid, "name": body["name"], "archived": False}
            return {"id": cid}
        if parts[0] == "collection" and parts[-1] == "items":
            cid = int(parts[1])
            items = [{"id": i, "model": "card", "name": c["name"]} for i, c in self.cards.items()
                     if c["collection_id"] == cid and not c.get("archived")]
            items += [{"id": i, "model": "dashboard", "name": d["name"]} for i, d in self.dashboards.items()
                      if d["collection_id"] == cid and not d.get("archived")]
            return {"data": items}
        if parts[0] == "card":
            if method == "POST":
                cid = self._id()
                self.cards[cid] = dict(body, id=cid)
                return {"id": cid}
            cid = int(parts[1])
            if method == "PUT":
                self.cards[cid].update(body)
            return dict(self.cards[cid])
        if parts[0] == "dashboard":
            if method == "POST":
                did = self._id()
                self.dashboards[did] = dict(body, id=did, dashcards=[])
                return {"id": did}
            did = int(parts[1])
            if method == "PUT":
                next_dc = 1000
                for dc in body["dashcards"]:
                    if dc["id"] < 0:
                        next_dc += 1
                        dc = dict(dc, id=next_dc + did)
                    self.dashboards[did].setdefault("_new", []).append(dc)
                self.dashboards[did]["dashcards"] = self.dashboards[did].pop("_new", [])
            return dict(self.dashboards[did])
        raise AssertionError(f"appel inattendu : {method} {path}")


def _managed(api):
    return {c["description"]: i for i, c in api.cards.items() if (c.get("description") or "").startswith(mp.MARKER)}


def test_first_provisioning_creates_cards_and_dashboard():
    api = FakeMetabaseApi()
    dash_id = mp.sync_dashboard(api, db_id=1)
    assert len(_managed(api)) == len(mp.CARDS)
    assert len(api.dashboards[dash_id]["dashcards"]) == len(mp.CARDS)


def test_reprovisioning_keeps_ids_and_the_questions_added_by_hr():
    api = FakeMetabaseApi()
    dash_id = mp.sync_dashboard(api, db_id=1)
    cards_before = _managed(api)
    coll = next(iter(api.collections))
    # question ajoutée par les RH dans la collection, et placée sur le tableau de bord
    api.cards[555] = {"id": 555, "name": "Primes par manager", "collection_id": coll, "description": None}
    api.dashboards[dash_id]["dashcards"].append({"id": 9, "card_id": 555, "col": 0, "row": 50,
                                                 "size_x": 6, "size_y": 4})
    assert mp.sync_dashboard(api, db_id=1) == dash_id            # même tableau de bord : liens et favoris valides
    assert _managed(api) == cards_before                         # cartes mises à jour, pas recréées
    assert not api.cards[555].get("archived")
    assert any(dc["card_id"] == 555 and dc["id"] == 9 for dc in api.dashboards[dash_id]["dashcards"])
    assert not [c for c in api.calls if c[0] == "DELETE"]


def test_cards_of_the_previous_version_are_adopted_not_duplicated():
    api = FakeMetabaseApi()
    coll = api.call("POST", "/collection", json={"name": mp.COLLECTION})["id"]
    _key, title, *_ = mp.CARDS[0]
    api.cards[300] = {"id": 300, "name": title, "collection_id": coll, "description": None}
    mp.sync_dashboard(api, db_id=1)
    assert _managed(api)[mp.MARKER + mp.CARDS[0][0]] == 300
    assert len([c for c in api.cards.values() if c["name"] == title and not c.get("archived")]) == 1


def test_card_removed_from_the_code_is_archived_not_deleted():
    api = FakeMetabaseApi()
    mp.sync_dashboard(api, db_id=1)
    coll = next(iter(api.collections))
    api.cards[777] = {"id": 777, "name": "Ancienne carte", "collection_id": coll,
                      "description": mp.MARKER + "carte_retiree"}
    mp.sync_dashboard(api, db_id=1)
    assert api.cards[777]["archived"] is True



def test_dashboard_is_pseudonymised():
    # RGPD : les RH voient l'ID salarié, jamais le nom ni le prénom
    import re
    for key, _title, sql, *_ in mp.CARDS:
        assert not re.search(r"\b(nom|prenom)\b", sql), key
    sql = {key: query for key, _t, query, *_ in mp.CARDS}
    # matricule affiché tel quel (texte), sans séparateur de milliers (« 16872 » et non « 16 872 »)
    for key in ("trajets", "detail"):
        assert sql[key].startswith("SELECT id_salarie::text AS id_salarie,"), key
