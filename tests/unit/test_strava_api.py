"""Mode API Strava réelle (activé par le .env) : même format d'événement que la simulation."""
from datetime import datetime, timezone

import pytest
import responses

from sportdata.strava.api import (API_URL, TOKEN_URL, StravaClient, authorize_url, collect_once, is_configured,
                                  to_event)
from sportdata.strava.events import validate_event


def strava_activity(**kw):
    a = {"id": 1234567, "sport_type": "Ride", "type": "Ride", "start_date": "2026-03-02T07:05:00Z",
         "elapsed_time": 1800, "distance": 8231.4, "commute": True, "manual": False, "name": "Trajet du matin"}
    a.update(kw)
    return a


# ------------------------------------------------------------------ correspondance
def test_commute_ride_becomes_a_valid_commute_event():
    evt = to_event(strava_activity(), id_salarie=12)
    assert validate_event(evt) == []
    assert evt["type"] == "Vélo" and evt["trajet_domicile_travail"] is True and evt["distance_m"] == 8231
    assert evt["source"] == "strava_api" and evt["date_debut"] == "2026-03-02T07:05:00+00:00"
    assert evt["date_fin"] == "2026-03-02T07:35:00+00:00"
    assert evt["commentaire"] is None                    # le titre Strava n'est pas repris (données minimales)


def test_identifier_is_stable_for_the_same_strava_activity():
    assert to_event(strava_activity(), 12)["id_activite"] == to_event(strava_activity(distance=9000), 12)["id_activite"]
    assert to_event(strava_activity(), 12)["id_activite"] != to_event(strava_activity(id=99), 12)["id_activite"]


def test_manual_entry_never_counts_as_commute():
    evt = to_event(strava_activity(manual=True), 12)
    assert evt["trajet_domicile_travail"] is False       # saisie manuelle : aucune preuve GPS


@pytest.mark.parametrize("sport_type, libelle, distance", [
    ("Run", "Course à pied", 8231), ("Walk", "Marche", 8231), ("Hike", "Randonnée", 8231),
    ("Swim", "Natation", 8231), ("RockClimbing", "Escalade", None), ("Tennis", "Tennis", None),
    ("EBikeRide", "Vélo", 8231),
])
def test_sport_types_mapping(sport_type, libelle, distance):
    evt = to_event(strava_activity(sport_type=sport_type, commute=False), 12)
    assert evt["type"] == libelle and evt["distance_m"] == distance and validate_event(evt) == []


def test_unknown_sport_type_is_skipped():
    assert to_event(strava_activity(sport_type="Snowboard", commute=False), 12) is None


# ------------------------------------------------------------------ client HTTP
@responses.activate
def test_refresh_token():
    responses.post(TOKEN_URL, json={"access_token": "acc", "refresh_token": "ref2", "expires_at": 1})
    tok = StravaClient("42", "s3cret").refresh("ref1")
    assert tok["access_token"] == "acc" and tok["refresh_token"] == "ref2"
    body = responses.calls[0].request.body
    assert "grant_type=refresh_token" in body and "refresh_token=ref1" in body and "client_id=42" in body


@responses.activate
def test_activities_are_paginated_after_the_watermark():
    url = f"{API_URL}/athlete/activities"
    responses.get(url, json=[strava_activity(id=1), strava_activity(id=2)])
    responses.get(url, json=[strava_activity(id=3)])
    acts = StravaClient("42", "s").activities("acc", after=1700000000, per_page=2)
    assert [a["id"] for a in acts] == [1, 2, 3]
    assert "after=1700000000" in responses.calls[0].request.url and "page=2" in responses.calls[1].request.url
    assert responses.calls[0].request.headers["Authorization"] == "Bearer acc"


@responses.activate
def test_rate_limit_waits_then_retries():
    url = f"{API_URL}/athlete/activities"
    responses.get(url, status=429)
    responses.get(url, json=[])
    sleeps = []
    assert StravaClient("42", "s", sleep=sleeps.append).activities("acc", after=0) == []
    assert len(sleeps) == 1 and 0 < sleeps[0] <= 15 * 60


@responses.activate
def test_definitive_http_error_is_raised():
    responses.get(f"{API_URL}/athlete/activities", status=401)
    with pytest.raises(Exception):
        StravaClient("42", "s").activities("acc", after=0)


def test_authorize_url_requests_read_only_consent():
    url = authorize_url("42", "http://localhost/strava/callback", state="12")
    assert url.startswith("https://www.strava.com/oauth/authorize?")
    assert "client_id=42" in url and "scope=activity%3Aread_all" in url and "state=12" in url
    assert "response_type=code" in url and "approval_prompt=force" in url


def test_is_configured():
    assert not is_configured({})
    assert not is_configured({"STRAVA_CLIENT_ID": " ", "STRAVA_CLIENT_SECRET": "x"})
    assert is_configured({"STRAVA_CLIENT_ID": "42", "STRAVA_CLIENT_SECRET": "x"})


# ------------------------------------------------------------------ collecte
class Store:
    def __init__(self):
        self.consents = [{"id_salarie": 12, "refresh_token": "ref1", "derniere_activite_le": None}]
        self.tokens, self.watermarks = {}, {}

    def active_consents(self):
        return self.consents

    def save_refresh_token(self, id_salarie, token):
        self.tokens[id_salarie] = token

    def save_watermark(self, id_salarie, ts):
        self.watermarks[id_salarie] = ts


class Prod:
    def __init__(self):
        self.events = []

    def send(self, evt):
        self.events.append(evt)

    def flush(self, timeout=120):
        return 0


@responses.activate
def test_collect_once_publishes_events_and_moves_watermark():
    responses.post(TOKEN_URL, json={"access_token": "acc", "refresh_token": "ref2", "expires_at": 1})
    responses.get(f"{API_URL}/athlete/activities", json=[
        strava_activity(id=1, start_date="2026-03-02T07:05:00Z"),
        strava_activity(id=2, start_date="2026-03-03T07:05:00Z", sport_type="Snowboard", commute=False)])
    responses.get(f"{API_URL}/athlete/activities", json=[])
    store, prod = Store(), Prod()
    stats = collect_once(store, StravaClient("42", "s"), prod, now=datetime(2026, 3, 4, tzinfo=timezone.utc))
    assert stats == {"salaries": 1, "publiees": 1, "ignorees": 1}
    assert [e["id_salarie"] for e in prod.events] == [12]
    assert store.tokens == {12: "ref2"}                                   # jeton renouvelé conservé
    assert store.watermarks[12] == datetime(2026, 3, 3, 7, 5, tzinfo=timezone.utc)
    # premier passage : 12 mois d'historique demandés
    assert "after=1741046400" in responses.calls[1].request.url
