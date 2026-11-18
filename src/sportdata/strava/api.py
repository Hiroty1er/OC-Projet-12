"""Mode « API Strava réelle » – activé en renseignant STRAVA_CLIENT_ID / STRAVA_CLIENT_SECRET dans le .env.

Même principe que Slack : variables vides => simulation ; renseignées => le
service strava-collector interroge l'API Strava v3 et publie dans Redpanda
(topic strava.activites) le MÊME format d'événement que la simulation. Spark,
le notifier Slack et la couche gold ne changent pas.

Strava ne fournit pas de clé globale : chaque salarié donne une fois son
consentement OAuth (scope activity:read_all, les trajets étant souvent privés) :

    docker compose run --rm strava-enroll <id_salarie>               -> URL à ouvrir par le salarié
    docker compose run --rm strava-enroll <id_salarie> --code <code> -> enregistrement du consentement
    docker compose run --rm strava-enroll <id_salarie> --revoke      -> retrait du consentement (RGPD)

Minimisation : seuls le type, les dates, la distance et l'indicateur commute
sont conservés (ni trace GPS, ni titre, ni lieu). Une saisie manuelle
(manual = true) n'est jamais comptée comme trajet domicile-travail.
"""
from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Callable, Dict, List, Optional
from urllib.parse import urlencode

import requests

from sportdata.referentiel import SPORTS
from sportdata.strava.events import NAMESPACE, make_event

log = logging.getLogger(__name__)

AUTHORIZE_URL = "https://www.strava.com/oauth/authorize"
TOKEN_URL = "https://www.strava.com/oauth/token"
DEAUTHORIZE_URL = "https://www.strava.com/oauth/deauthorize"
API_URL = "https://www.strava.com/api/v3"
SCOPE = "activity:read_all"
HISTORY_DAYS = 365

# sport_type Strava -> libellé du référentiel (les autres types sont ignorés)
SPORT_TYPES: Dict[str, str] = {
    "Ride": "Vélo", "EBikeRide": "Vélo", "GravelRide": "Vélo", "MountainBikeRide": "Vélo",
    "EMountainBikeRide": "Vélo", "VirtualRide": "Vélo",
    "Walk": "Marche", "Hike": "Randonnée",
    "Run": "Course à pied", "TrailRun": "Course à pied", "VirtualRun": "Course à pied",
    "Swim": "Natation", "Sail": "Voile", "Windsurf": "Voile", "Kitesurf": "Voile",
    "RockClimbing": "Escalade", "Tennis": "Tennis", "TableTennis": "Tennis de table",
    "Badminton": "Badminton", "Soccer": "Football", "Basketball": "Basketball",
}


def is_configured(env=None) -> bool:
    env = os.environ if env is None else env
    return bool(env.get("STRAVA_CLIENT_ID", "").strip() and env.get("STRAVA_CLIENT_SECRET", "").strip())


def authorize_url(client_id: str, redirect_uri: str, state: str) -> str:
    return AUTHORIZE_URL + "?" + urlencode({
        "client_id": client_id, "redirect_uri": redirect_uri, "response_type": "code",
        "approval_prompt": "force", "scope": SCOPE, "state": state})


def _parse(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def to_event(activity: dict, id_salarie: int) -> Optional[dict]:
    """Activité Strava -> événement du topic (None si le type n'est pas suivi)."""
    libelle = SPORT_TYPES.get(activity.get("sport_type") or activity.get("type"))
    if libelle is None:
        return None
    debut = _parse(activity["start_date"])
    distance = activity.get("distance")
    a = {
        "id_activite": str(uuid.uuid5(NAMESPACE, f"strava:{activity['id']}")),
        "id_salarie": id_salarie, "sport": libelle, "date_debut": debut,
        "date_fin": debut + timedelta(seconds=max(1, int(activity.get("elapsed_time") or 0))),
        "distance_m": int(distance) if SPORTS[libelle] and distance is not None else None,
        "commentaire": None,
        "trajet_domicile_travail": bool(activity.get("commute")) and not activity.get("manual"),
    }
    return make_event(a, source="strava_api", emis_le=a["date_fin"])


class StravaClient:
    def __init__(self, client_id: str, client_secret: str, session: Optional[requests.Session] = None,
                 sleep: Callable[[float], None] = time.sleep, max_retries: int = 3):
        self.client_id, self.client_secret = client_id, client_secret
        self.session = session or requests.Session()
        self.sleep, self.max_retries = sleep, max_retries

    def _request(self, method: str, url: str, **kw) -> requests.Response:
        for attempt in range(self.max_retries + 1):
            resp = self.session.request(method, url, timeout=30, **kw)
            if resp.status_code == 429 and attempt < self.max_retries:
                # quotas Strava par tranche de 15 min : attente jusqu'à la tranche suivante
                now = datetime.now(timezone.utc)
                wait = (15 - now.minute % 15) * 60 - now.second
                log.warning("quota Strava atteint : nouvel essai dans %s s", wait)
                self.sleep(max(1, wait))
                continue
            resp.raise_for_status()
            return resp
        resp.raise_for_status()
        return resp

    def _token(self, **form) -> dict:
        form.update(client_id=self.client_id, client_secret=self.client_secret)
        return self._request("POST", TOKEN_URL, data=form).json()

    def refresh(self, refresh_token: str) -> dict:
        return self._token(grant_type="refresh_token", refresh_token=refresh_token)

    def exchange_code(self, code: str) -> dict:
        return self._token(grant_type="authorization_code", code=code)

    def deauthorize(self, access_token: str) -> None:
        self._request("POST", DEAUTHORIZE_URL, data={"access_token": access_token})

    def activities(self, access_token: str, after: int, per_page: int = 100) -> List[dict]:
        out, page = [], 1
        while True:
            batch = self._request("GET", f"{API_URL}/athlete/activities",
                                  headers={"Authorization": f"Bearer {access_token}"},
                                  params={"after": after, "page": page, "per_page": per_page}).json()
            out.extend(batch)
            if len(batch) < per_page:
                return out
            page += 1


# ------------------------------------------------------------------ collecte
def collect_once(store, client: StravaClient, producer, now: Optional[datetime] = None) -> dict:
    """Une passe sur les salariés consentants : nouvelles activités -> Redpanda, filigrane avancé."""
    now = now or datetime.now(timezone.utc)
    stats = {"salaries": 0, "publiees": 0, "ignorees": 0}
    for c in store.active_consents():
        tok = client.refresh(c["refresh_token"])
        if tok.get("refresh_token") and tok["refresh_token"] != c["refresh_token"]:
            store.save_refresh_token(c["id_salarie"], tok["refresh_token"])
        since = c["derniere_activite_le"] or (now - timedelta(days=HISTORY_DAYS))
        acts = client.activities(tok["access_token"], after=int(since.timestamp()))
        latest = None
        for a in acts:
            evt = to_event(a, c["id_salarie"])
            if evt is None:
                stats["ignorees"] += 1
            else:
                producer.send(evt)
                stats["publiees"] += 1
            start = _parse(a["start_date"])
            latest = start if latest is None or start > latest else latest
        errors = producer.flush()
        if errors:
            raise RuntimeError(f"{errors} activité(s) Strava non livrée(s) à Redpanda")
        if latest is not None:
            store.save_watermark(c["id_salarie"], latest)
        stats["salaries"] += 1
    return stats


class PostgresConsentStore:
    """Consentements et jetons (sport.strava_consentement) – jamais journalisés."""

    def __init__(self, conn):
        self.conn = conn

    def active_consents(self) -> List[dict]:
        rows = self.conn.execute("SELECT id_salarie, refresh_token, derniere_activite_le FROM sport.strava_consentement "
                                 "WHERE revoque_le IS NULL ORDER BY id_salarie").fetchall()
        return [{"id_salarie": r[0], "refresh_token": r[1], "derniere_activite_le": r[2]} for r in rows]

    def save_refresh_token(self, id_salarie: int, token: str) -> None:
        self.conn.execute("UPDATE sport.strava_consentement SET refresh_token = %s WHERE id_salarie = %s",
                          (token, id_salarie))
        self.conn.commit()

    def save_watermark(self, id_salarie: int, ts: datetime) -> None:
        self.conn.execute("UPDATE sport.strava_consentement SET derniere_activite_le = %s WHERE id_salarie = %s",
                          (ts, id_salarie))
        self.conn.commit()


def _client() -> StravaClient:
    return StravaClient(os.environ["STRAVA_CLIENT_ID"].strip(), os.environ["STRAVA_CLIENT_SECRET"].strip())


def collector_main() -> int:
    """Service strava-collector : inactif en mode simulation, sinon interroge l'API toutes les STRAVA_POLL_SECONDS."""
    from sportdata.db import connect
    from sportdata.monitoring.runs import PostgresRecorder, track_run
    from sportdata.strava.producer import StravaProducer

    stopping = []
    signal.signal(signal.SIGTERM, lambda *_: stopping.append(1))
    signal.signal(signal.SIGINT, lambda *_: stopping.append(1))
    if not is_configured():
        log.info("mode simulation (STRAVA_CLIENT_ID vide) : collecteur Strava inactif")
        while not stopping:
            time.sleep(5)
        return 0
    poll = int(os.environ.get("STRAVA_POLL_SECONDS", "900"))
    client, producer = _client(), StravaProducer()
    log.info("collecteur Strava actif : interrogation de l'API toutes les %s s", poll)
    while not stopping:
        try:
            with track_run(PostgresRecorder(), "strava_collector") as ctx, connect("sport_source") as conn:
                stats = collect_once(PostgresConsentStore(conn), client, producer)
                ctx.rows_in, ctx.rows_out, ctx.details = stats["salaries"], stats["publiees"], stats
        except Exception:  # noqa: BLE001 – tracé (Grafana) ; nouvel essai au prochain passage
            log.exception("collecte Strava en échec")
        deadline = time.monotonic() + poll
        while not stopping and time.monotonic() < deadline:
            time.sleep(5)
    return 0


def enroll_main(argv: Optional[List[str]] = None) -> int:
    """Consentement OAuth d'un salarié (outil strava-enroll)."""
    from sportdata.db import connect
    parser = argparse.ArgumentParser(description="Consentement Strava d'un salarié")
    parser.add_argument("id_salarie", type=int)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--code", help="code d'autorisation renvoyé par Strava après le consentement")
    group.add_argument("--revoke", action="store_true", help="retrait du consentement")
    args = parser.parse_args(argv)
    if not is_configured():
        print("STRAVA_CLIENT_ID / STRAVA_CLIENT_SECRET non renseignés dans le .env : mode simulation.")
        return 1
    client = _client()
    with connect("sport_source") as conn:
        if conn.execute("SELECT 1 FROM rh.salarie WHERE id_salarie = %s", (args.id_salarie,)).fetchone() is None:
            print(f"salarié {args.id_salarie} inconnu")
            return 1
        if args.revoke:
            row = conn.execute("SELECT refresh_token FROM sport.strava_consentement WHERE id_salarie = %s",
                               (args.id_salarie,)).fetchone()
            if row:
                try:
                    client.deauthorize(client.refresh(row[0])["access_token"])
                except requests.RequestException as exc:
                    log.warning("révocation côté Strava impossible (%s) : consentement retiré localement", exc)
                conn.execute("UPDATE sport.strava_consentement SET revoque_le = now() WHERE id_salarie = %s",
                             (args.id_salarie,))
                conn.commit()
            print(f"consentement Strava du salarié {args.id_salarie} retiré")
            return 0
        if not args.code:
            redirect = os.environ.get("STRAVA_REDIRECT_URI", "http://localhost/strava/callback")
            print("Faire ouvrir cette adresse par le salarié, puis relancer avec --code <code> "
                  "(paramètre « code » de l'adresse de retour) :\n"
                  + authorize_url(client.client_id, redirect, state=str(args.id_salarie)))
            return 0
        tok = client.exchange_code(args.code)
        conn.execute(
            """INSERT INTO sport.strava_consentement (id_salarie, athlete_id, refresh_token, scope)
               VALUES (%s, %s, %s, %s)
               ON CONFLICT (id_salarie) DO UPDATE SET athlete_id = EXCLUDED.athlete_id,
                   refresh_token = EXCLUDED.refresh_token, scope = EXCLUDED.scope,
                   consenti_le = now(), revoque_le = NULL""",
            (args.id_salarie, tok["athlete"]["id"], tok["refresh_token"], SCOPE))
        conn.commit()
        print(f"consentement Strava enregistré pour le salarié {args.id_salarie}")
        return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s - %(message)s")
    if len(sys.argv) > 1 and sys.argv[1] == "enroll":
        sys.exit(enroll_main(sys.argv[2:]))
    sys.exit(collector_main())
