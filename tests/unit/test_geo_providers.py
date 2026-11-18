"""Fournisseurs de distance interchangeables (BAN+OSRM, Google Maps, haversine)."""
import pytest
import requests
import responses

from sportdata.geo import providers as p

LATTES = (3.923172, 43.585777)
MTP = (3.8767, 43.6108)


def _ban(lon, lat, label="1 Rue X 34000 Montpellier", score=0.9):
    return {"features": [{"geometry": {"coordinates": [lon, lat]},
                          "properties": {"label": label, "score": score}}]}


def test_haversine_known_distance():
    # Montpellier centre -> Lattes : ~5 km à vol d'oiseau
    assert p.haversine_km(*MTP, *LATTES) == pytest.approx(5.0, abs=0.6)


@responses.activate
def test_ban_geocoder_parses_first_feature():
    responses.get(p.BAN_URL, json=_ban(*MTP, score=0.88))
    g = p.BanGeocoder()
    point = g.geocode("Pl. Jean Jaurès, 34000 Montpellier")
    assert (point.lon, point.lat) == MTP
    assert point.score == pytest.approx(0.88)


@responses.activate
def test_ban_geocoder_raises_when_no_result():
    responses.get(p.BAN_URL, json={"features": []})
    with pytest.raises(p.GeocodingError):
        p.BanGeocoder().geocode("adresse introuvable")


@responses.activate
def test_ban_geocoder_caches_results():
    responses.get(p.BAN_URL, json=_ban(*MTP))
    g = p.BanGeocoder()
    g.geocode("a"); g.geocode("a")
    assert len(responses.calls) == 1


@responses.activate
@pytest.mark.parametrize("mode, profile", [("marche", "routed-foot"), ("velo", "routed-bike"), ("voiture", "routed-car")])
def test_osrm_uses_profile_per_mode(mode, profile):
    responses.get(p.BAN_URL, json=_ban(*MTP))
    responses.get(p.BAN_URL, json=_ban(*LATTES, label="1362 Avenue des Platanes 34970 Lattes"))
    route = responses.get(
        f"{p.OSRM_URL}/{profile}/route/v1/driving/{MTP[0]},{MTP[1]};{LATTES[0]},{LATTES[1]}",
        json={"code": "Ok", "routes": [{"distance": 8074.8, "duration": 6468.1}]})
    res = p.OsrmProvider(p.BanGeocoder()).route("domicile", "bureau", mode)
    assert route.call_count == 1
    assert res.distance_km == pytest.approx(8.0748)
    assert res.duree_s == 6468
    assert res.provider == "osrm"


@responses.activate
def test_google_provider_distance_matrix():
    responses.get(p.GOOGLE_URL, json={"status": "OK", "rows": [{"elements": [
        {"status": "OK", "distance": {"value": 12000}, "duration": {"value": 2400}}]}],
        "origin_addresses": ["X"]})
    res = p.GoogleMapsProvider("fake-key").route("domicile", "bureau", "velo")
    assert res.distance_km == pytest.approx(12.0)
    assert "mode=bicycling" in responses.calls[0].request.url
    assert res.provider == "google"


def test_google_provider_requires_key():
    with pytest.raises(ValueError):
        p.GoogleMapsProvider("")


@responses.activate
def test_fallback_uses_haversine_when_routing_fails():
    responses.get(p.BAN_URL, json=_ban(*MTP))
    responses.get(p.BAN_URL, json=_ban(*LATTES))
    responses.get(f"{p.OSRM_URL}/routed-foot/route/v1/driving/{MTP[0]},{MTP[1]};{LATTES[0]},{LATTES[1]}",
                  body=requests.ConnectionError("down"))
    geocoder = p.BanGeocoder()
    provider = p.FallbackProvider([p.OsrmProvider(geocoder), p.HaversineProvider(geocoder)])
    res = provider.route("domicile", "bureau", "marche")
    assert res.provider == "haversine"
    assert res.distance_km == pytest.approx(p.haversine_km(*MTP, *LATTES) * p.HaversineProvider.DETOUR_FACTOR)


def test_get_provider_factory():
    assert isinstance(p.get_provider("haversine"), p.FallbackProvider)
    assert isinstance(p.get_provider("osrm"), p.FallbackProvider)
    with pytest.raises(ValueError):
        p.get_provider("inconnu")


@pytest.mark.parametrize("moyen, mode", [
    ("Marche/running", "marche"), ("Vélo/Trottinette/Autres", "velo"),
    ("Transports en commun", "voiture"), ("Véhicule thermique/électrique", "voiture")])
def test_mode_for_moyen(moyen, mode):
    assert p.mode_for_moyen(moyen) == mode
