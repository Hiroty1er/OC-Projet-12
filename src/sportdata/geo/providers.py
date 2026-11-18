"""Calcul de la distance domicile -> entreprise.

La note de cadrage cite l'API Google Maps. Pour le POC, on utilise par défaut
des services publics gratuits, derrière une interface commune :

- géocodage : Base Adresse Nationale (Géoplateforme IGN) ;
- itinéraire : OSRM (profils piéton / vélo / voiture d'OpenStreetMap France) ;
- repli hors-ligne : distance à vol d'oiseau x facteur de détour.

`GoogleMapsProvider` implémente la même interface : il suffit de renseigner
DISTANCE_PROVIDER=google et GOOGLE_MAPS_API_KEY pour basculer.
"""
from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass
from typing import Protocol

import requests

log = logging.getLogger(__name__)

BAN_URL = "https://data.geopf.fr/geocodage/search"
OSRM_URL = "https://routing.openstreetmap.de"
GOOGLE_URL = "https://maps.googleapis.com/maps/api/distancematrix/json"

OSRM_PROFILES = {"marche": "routed-foot", "velo": "routed-bike", "voiture": "routed-car"}
GOOGLE_MODES = {"marche": "walking", "velo": "bicycling", "voiture": "driving"}
TIMEOUT = 15


class GeocodingError(RuntimeError):
    pass


class RoutingError(RuntimeError):
    pass


@dataclass(frozen=True)
class GeoPoint:
    lon: float
    lat: float
    label: str
    score: float


@dataclass(frozen=True)
class RouteResult:
    distance_km: float
    duree_s: int | None
    provider: str
    adresse_geocodee: str | None = None
    score_geocodage: float | None = None


class DistanceProvider(Protocol):
    def route(self, origin: str, destination: str, mode: str) -> RouteResult: ...


def mode_for_moyen(moyen: str) -> str:
    from sportdata.rh.cleaning import MOYENS
    sportif, categorie = MOYENS[moyen]
    return categorie if sportif else "voiture"


def haversine_km(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


class BanGeocoder:
    """Géocodeur Base Adresse Nationale, avec cache mémoire et courtoisie (débit)."""

    def __init__(self, session: requests.Session | None = None, min_interval_s: float = 0.0):
        self.session = session or requests.Session()
        self.min_interval_s = min_interval_s
        self._cache: dict[str, GeoPoint] = {}
        self._last = 0.0

    def geocode(self, address: str) -> GeoPoint:
        if address in self._cache:
            return self._cache[address]
        wait = self.min_interval_s - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        resp = self.session.get(BAN_URL, params={"q": address, "limit": 1}, timeout=TIMEOUT)
        self._last = time.monotonic()
        resp.raise_for_status()
        features = resp.json().get("features") or []
        if not features:
            raise GeocodingError(f"adresse non trouvée : {address}")
        f = features[0]
        lon, lat = f["geometry"]["coordinates"]
        point = GeoPoint(lon, lat, f["properties"].get("label", address), float(f["properties"].get("score", 0)))
        self._cache[address] = point
        return point


class OsrmProvider:
    name = "osrm"

    def __init__(self, geocoder: BanGeocoder, session: requests.Session | None = None):
        self.geocoder = geocoder
        self.session = session or geocoder.session

    def route(self, origin: str, destination: str, mode: str) -> RouteResult:
        o, d = self.geocoder.geocode(origin), self.geocoder.geocode(destination)
        url = f"{OSRM_URL}/{OSRM_PROFILES[mode]}/route/v1/driving/{o.lon},{o.lat};{d.lon},{d.lat}"
        resp = self.session.get(url, params={"overview": "false"}, timeout=TIMEOUT)
        resp.raise_for_status()
        body = resp.json()
        if body.get("code") != "Ok" or not body.get("routes"):
            raise RoutingError(f"OSRM : {body.get('code')}")
        r = body["routes"][0]
        return RouteResult(r["distance"] / 1000, int(r["duration"]), self.name, o.label, o.score)


class HaversineProvider:
    """Repli hors-ligne : vol d'oiseau x facteur de détour moyen en zone urbaine."""
    name = "haversine"
    DETOUR_FACTOR = 1.3

    def __init__(self, geocoder: BanGeocoder):
        self.geocoder = geocoder

    def route(self, origin: str, destination: str, mode: str) -> RouteResult:
        o, d = self.geocoder.geocode(origin), self.geocoder.geocode(destination)
        km = haversine_km(o.lon, o.lat, d.lon, d.lat) * self.DETOUR_FACTOR
        return RouteResult(km, None, self.name, o.label, o.score)


class GoogleMapsProvider:
    name = "google"

    def __init__(self, api_key: str, session: requests.Session | None = None):
        if not api_key:
            raise ValueError("GOOGLE_MAPS_API_KEY manquante")
        self.api_key = api_key
        self.session = session or requests.Session()

    def route(self, origin: str, destination: str, mode: str) -> RouteResult:
        resp = self.session.get(GOOGLE_URL, params={
            "origins": origin, "destinations": destination, "mode": GOOGLE_MODES[mode],
            "units": "metric", "key": self.api_key}, timeout=TIMEOUT)
        resp.raise_for_status()
        body = resp.json()
        el = body["rows"][0]["elements"][0] if body.get("status") == "OK" else {}
        if el.get("status") != "OK":
            raise RoutingError(f"Google Maps : {body.get('status')} / {el.get('status')}")
        label = (body.get("origin_addresses") or [None])[0]
        return RouteResult(el["distance"]["value"] / 1000, int(el["duration"]["value"]), self.name, label, None)


class FallbackProvider:
    """Essaie chaque fournisseur dans l'ordre ; utile si une API est indisponible."""

    def __init__(self, providers: list):
        self.providers = providers

    def route(self, origin: str, destination: str, mode: str) -> RouteResult:
        errors = []
        for p in self.providers:
            try:
                return p.route(origin, destination, mode)
            except (requests.RequestException, RoutingError, KeyError, ValueError) as exc:
                log.warning("fournisseur %s en échec : %s", getattr(p, "name", p), exc)
                errors.append(exc)
        raise RoutingError(f"aucun fournisseur disponible : {errors}")


def get_provider(name: str, google_api_key: str | None = None) -> FallbackProvider:
    geocoder = BanGeocoder(min_interval_s=0.05)
    if name == "osrm":
        chain = [OsrmProvider(geocoder), HaversineProvider(geocoder)]
    elif name == "google":
        chain = [GoogleMapsProvider(google_api_key or ""), OsrmProvider(geocoder), HaversineProvider(geocoder)]
    elif name == "haversine":
        chain = [HaversineProvider(geocoder)]
    else:
        raise ValueError(f"fournisseur de distance inconnu : {name}")
    return FallbackProvider(chain)
