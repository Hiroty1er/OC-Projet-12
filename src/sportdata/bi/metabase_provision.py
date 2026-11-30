"""Provisioning du tableau de bord Metabase (équivalent du rapport Power BI).

Idempotent : crée le compte administrateur au premier lancement, déclare la
source « DWH Sport Data » (rôle bi_reader en lecture seule, schéma gold), puis
met à jour sur place la collection, les questions SQL et le tableau de bord, sans
rien supprimer (identifiants stables, questions ajoutées par les RH conservées). Les
définitions sont exportées dans docs/export/dashboard_export.json.

Usage : python -m sportdata.bi.metabase_provision
"""
from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

import requests

log = logging.getLogger(__name__)

COLLECTION = "POC Avantages sportifs"
DASHBOARD = "Avantages sportifs – impact financier et pratique sportive"
DB_NAME = "DWH Sport Data (gold)"
EXPORT = Path(os.environ.get("METABASE_EXPORT_DIR", "/app/metabase_export")) / "dashboard_export.json"


# (clé, titre, SQL, type de visualisation, réglages, position (col, row, largeur, hauteur))
CARDS = [
    ("cout_total", "Coût annuel total des avantages",
     "SELECT round(cout_total) AS cout_total FROM gold.kpi_global", "scalar", {"scalar.suffix": " €"}, (0, 0, 6, 3)),
    ("cout_prime", "Coût de la prime sportive (5 % au prorata des mois conformes)",
     "SELECT round(cout_prime) AS cout_prime FROM gold.kpi_global", "scalar", {"scalar.suffix": " €"}, (6, 0, 6, 3)),
    ("cout_be", "Coût des journées bien-être",
     "SELECT round(cout_bien_etre) AS cout_bien_etre FROM gold.kpi_global", "scalar", {"scalar.suffix": " €"},
     (12, 0, 6, 3)),
    ("part_masse", "Part de la masse salariale",
     "SELECT round((100 * cout_total / masse_salariale)::numeric, 2) AS pourcentage FROM gold.kpi_global",
     "scalar", {"scalar.suffix": " %"}, (18, 0, 6, 3)),
    ("nb_prime", "Salariés éligibles à la prime",
     "SELECT nb_eligibles_prime || ' / ' || nb_salaries AS eligibles FROM gold.kpi_global", "scalar", {},
     (0, 3, 6, 3)),
    ("nb_be", "Salariés éligibles aux jours bien-être",
     "SELECT nb_eligibles_bien_etre || ' / ' || nb_salaries AS eligibles FROM gold.kpi_global", "scalar", {},
     (6, 3, 6, 3)),
    ("jours_be", "Journées bien-être accordées",
     "SELECT jours_bien_etre FROM gold.kpi_global", "scalar", {"scalar.suffix": " j"}, (12, 3, 6, 3)),
    ("anomalies", "Déclarations de trajet incohérentes",
     "SELECT nb_anomalies_trajet FROM gold.kpi_global", "scalar", {}, (18, 3, 6, 3)),
    ("mensuel", "Activités sportives par mois (12 derniers mois)",
     "SELECT mois, sum(nb_activites) AS activites, sum(nb_salaries) AS salaries_actifs\n"
     "FROM gold.activite_mensuelle GROUP BY mois ORDER BY mois",
     "bar", {"graph.dimensions": ["mois"], "graph.metrics": ["activites"]}, (0, 6, 12, 6)),
    ("par_sport", "Pratique par sport",
     "SELECT sport, sum(nb_activites) AS activites, round(sum(distance_km)) AS km\n"
     "FROM gold.activite_mensuelle GROUP BY sport ORDER BY activites DESC",
     "row", {"graph.dimensions": ["sport"], "graph.metrics": ["activites"]}, (12, 6, 12, 6)),
    ("cout_bu", "Coût des avantages par BU",
     "SELECT business_unit, round(sum(montant_prime)) AS prime, round(sum(cout_bien_etre)) AS bien_etre\n"
     "FROM gold.avantage_salarie GROUP BY business_unit ORDER BY 1",
     "bar", {"graph.dimensions": ["business_unit"], "graph.metrics": ["prime", "bien_etre"],
             "stackable.stack_type": "stacked"}, (0, 12, 12, 6)),
    ("repartition", "Activités par salarié sur 12 mois",
     "SELECT CASE WHEN nb_activites_12m = 0 THEN '0' WHEN nb_activites_12m < 15 THEN '1-14'\n"
     "            WHEN nb_activites_12m < 30 THEN '15-29' WHEN nb_activites_12m < 60 THEN '30-59'\n"
     "            ELSE '60+' END AS tranche, count(*) AS salaries\n"
     "FROM gold.avantage_salarie GROUP BY 1 ORDER BY min(nb_activites_12m)",
     "bar", {"graph.dimensions": ["tranche"], "graph.metrics": ["salaries"]}, (12, 12, 12, 6)),
    ("moyens", "Moyens de déplacement déclarés",
     "SELECT moyen_deplacement, count(*) AS salaries FROM gold.avantage_salarie GROUP BY 1 ORDER BY 2 DESC",
     "pie", {"pie.dimension": "moyen_deplacement", "pie.metric": "salaries"}, (0, 18, 8, 6)),
    ("historique", "Historique des indicateurs (recalculs / changements de paramètres)",
     "SELECT computed_at, round(cout_total) AS cout_total, round(cout_prime) AS cout_prime,\n"
     "       round(cout_bien_etre) AS cout_bien_etre, params_version\n"
     "FROM gold.kpi_historique ORDER BY computed_at",
     "line", {"graph.dimensions": ["computed_at"], "graph.metrics": ["cout_total", "cout_prime", "cout_bien_etre"]},
     (8, 18, 16, 6)),
    ("trajets", "Contrôle des déclarations de trajet (moyens sportifs)",
     "SELECT id_salarie::text AS id_salarie, moyen_deplacement, round(distance_km::numeric, 1) AS distance_km, seuil_km,\n"
     "       statut_trajet, nb_mois_trajet_conformes AS mois_conformes,\n"
     "       round((100 * taux_jours_trajet_moyen)::numeric) AS pct_jours_trajet, eligible_prime,\n"
     "       round(montant_prime) AS prime\n"
     "FROM gold.avantage_salarie WHERE seuil_km IS NOT NULL ORDER BY distance_km DESC",
     "table", {}, (0, 24, 24, 7)),
    ("trajets_mensuels", "Trajets sportifs : salariés conformes par mois (≥ 50 % des jours ouvrés)",
     "SELECT mois, sum(CASE WHEN conforme THEN 1 ELSE 0 END) AS conformes,\n"
     "       sum(CASE WHEN conforme THEN 0 ELSE 1 END) AS non_conformes\n"
     "FROM gold.trajet_mensuel GROUP BY mois ORDER BY mois",
     "bar", {"graph.dimensions": ["mois"], "graph.metrics": ["conformes", "non_conformes"],
             "stackable.stack_type": "stacked"}, (0, 31, 24, 6)),
    ("detail", "Détail des avantages par salarié",
     "SELECT id_salarie::text AS id_salarie, business_unit, sport_declare, nb_activites_12m AS activites_hors_trajets,\n"
     "       eligible_bien_etre,\n"
     "       jours_bien_etre, round(cout_bien_etre) AS cout_bien_etre, eligible_prime,\n"
     "       round(montant_prime) AS prime\n"
     "FROM gold.avantage_salarie ORDER BY activites_hors_trajets DESC",
     "table", {}, (0, 37, 24, 8)),
]


class MetabaseError(RuntimeError):
    """Réponse HTTP en erreur de l'API Metabase (le code permet de distinguer transitoire / définitif)."""

    def __init__(self, method: str, path: str, status: int, text: str):
        super().__init__(f"{method} {path} -> {status} {text[:500]}")
        self.status = status


def is_transient(exc: Exception) -> bool:
    """Erreurs typiques d'un Metabase en cours de démarrage : à réessayer. Les erreurs 4xx
    (mot de passe refusé, requête invalide) sont définitives : inutile d'attendre."""
    if isinstance(exc, MetabaseError):
        return exc.status >= 500
    return isinstance(exc, (requests.ConnectionError, requests.Timeout, ValueError))


class Metabase:
    def __init__(self, url: str):
        self.url = url.rstrip("/")
        self.s = requests.Session()

    def call(self, method: str, path: str, **kw):
        r = self.s.request(method, f"{self.url}/api{path}", timeout=60, **kw)
        if r.status_code >= 400:
            raise MetabaseError(method, path, r.status_code, r.text)
        return r.json() if r.content else None

    def login(self, email: str, password: str) -> None:
        props = self.call("GET", "/session/properties")
        if not props.get("has-user-setup"):
            log.info("création du compte administrateur Metabase")
            res = self.call("POST", "/setup", json={
                "token": props["setup-token"],
                "user": {"email": email, "password": password, "first_name": "Admin",
                         "last_name": "Sport Data", "site_name": "Sport Data Solution"},
                "prefs": {"site_name": "Sport Data Solution", "site_locale": "fr", "allow_tracking": False}})
            session = res["id"]
        else:
            session = self.call("POST", "/session", json={"username": email, "password": password})["id"]
        self.s.headers["X-Metabase-Session"] = session


def _items(res):
    return res["data"] if isinstance(res, dict) and "data" in res else res


def apply_french_formatting(mb) -> None:
    """Affichage à la française : la locale « fr » ne change pas les séparateurs des nombres
    (Metabase afficherait « 207,668 € ») ; virgule décimale et espace pour les milliers."""
    mb.call("PUT", "/setting/site-locale", json={"value": "fr"})
    mb.call("PUT", "/setting/custom-formatting", json={"value": {"type/Number": {"number_separators": ", "}}})


def ensure_database(mb: Metabase) -> int:
    details = {"host": os.environ.get("PG_HOST", "postgres"), "port": int(os.environ.get("PG_PORT", "5432")),
               "dbname": "dwh", "user": "bi_reader", "password": os.environ["BI_READER_PASSWORD"], "ssl": False,
               "schema-filters-type": "inclusion", "schema-filters-patterns": "gold"}
    for db in _items(mb.call("GET", "/database")):
        if db["name"] == DB_NAME:
            mb.call("PUT", f"/database/{db['id']}", json={"details": details})
            return db["id"]
    return mb.call("POST", "/database", json={"engine": "postgres", "name": DB_NAME, "details": details})["id"]


MARKER = "sportdata:"       # description des cartes gérées par ce code (les autres ne sont jamais touchées)


def ensure_collection(mb: Metabase) -> int:
    for c in mb.call("GET", "/collection"):
        if c.get("name") == COLLECTION and not c.get("archived"):
            return c["id"]
    return mb.call("POST", "/collection", json={"name": COLLECTION, "description": "POC – restitution des KPI"})["id"]


def _card_payload(key: str, title: str, sql: str, display: str, viz: dict, coll: int, db_id: int) -> dict:
    return {"name": title, "description": MARKER + key, "display": display, "collection_id": coll,
            "visualization_settings": viz,
            "dataset_query": {"type": "native", "database": db_id, "native": {"query": sql}}}


def sync_dashboard(mb, db_id: int) -> int:
    """Met à jour la collection et le tableau de bord SANS rien supprimer.

    - les cartes du code (repérées par leur description « sportdata:<clé> », ou par leur titre pour
      celles créées par une version précédente) sont mises à jour sur place : mêmes identifiants ;
    - une carte retirée du code est archivée (récupérable dans la corbeille de Metabase) ;
    - le tableau de bord garde son identifiant (liens et favoris des RH valides) ;
    - les questions ajoutées par les RH, et leurs emplacements sur le tableau de bord, sont conservés."""
    coll = ensure_collection(mb)
    items = _items(mb.call("GET", f"/collection/{coll}/items"))
    by_title = {title: key for key, title, *_ in CARDS}
    managed, legacy = {}, {}
    for item in items:
        if item.get("model") != "card":
            continue
        card = mb.call("GET", f"/card/{item['id']}")
        desc = card.get("description") or ""
        if desc.startswith(MARKER):
            managed.setdefault(desc[len(MARKER):], card["id"])
        elif card.get("name") in by_title:
            legacy.setdefault(by_title[card["name"]], card["id"])

    card_ids = {}
    for key, title, sql, display, viz, _pos in CARDS:
        payload = _card_payload(key, title, sql, display, viz, coll, db_id)
        cid = managed.pop(key, None) or legacy.get(key)
        if cid:
            mb.call("PUT", f"/card/{cid}", json=payload)
        else:
            cid = mb.call("POST", "/card", json=payload)["id"]
        card_ids[key] = cid
    for key, cid in managed.items():                     # cartes retirées du code
        log.info("carte %s retirée du tableau de bord : archivée", key)
        mb.call("PUT", f"/card/{cid}", json={"archived": True})

    dash_ids = [i["id"] for i in items if i.get("model") == "dashboard" and i.get("name") == DASHBOARD]
    if dash_ids:
        dash_id = max(dash_ids)
    else:
        dash_id = mb.call("POST", "/dashboard", json={
            "name": DASHBOARD, "collection_id": coll,
            "description": "KPI du POC : coût des avantages, éligibilité, pratique sportive, contrôle des "
                           "déclarations."})["id"]
    current = mb.call("GET", f"/dashboard/{dash_id}").get("dashcards") or []
    existing = {dc.get("card_id"): dc["id"] for dc in current}
    ours = set(card_ids.values()) | set(managed.values())
    dashcards = []
    for i, (key, *_rest, (col, row, w, h)) in enumerate(CARDS):
        cid = card_ids[key]
        dashcards.append({"id": existing.get(cid, -(i + 1)), "card_id": cid, "col": col, "row": row,
                          "size_x": w, "size_y": h, "parameter_mappings": [], "visualization_settings": {}})
    dashcards += [dc for dc in current if dc.get("card_id") not in ours]      # ajouts des RH
    mb.call("PUT", f"/dashboard/{dash_id}", json={"dashcards": dashcards})
    return dash_id


def provision() -> dict:
    mb = Metabase(os.environ.get("METABASE_URL", "http://metabase:3000"))
    mb.login(os.environ["METABASE_ADMIN_EMAIL"], os.environ["METABASE_ADMIN_PASSWORD"])
    apply_french_formatting(mb)
    db_id = ensure_database(mb)
    mb.call("POST", f"/database/{db_id}/sync_schema")
    dash_id = sync_dashboard(mb, db_id)
    export_cards = [{"key": key, "title": title, "display": display, "sql": sql, "visualization_settings": viz,
                     "position": {"col": col, "row": row, "w": w, "h": h}}
                    for key, title, sql, display, viz, (col, row, w, h) in CARDS]

    export = {"metabase_version": mb.call("GET", "/session/properties").get("version", {}).get("tag"),
              "database": {"name": DB_NAME, "engine": "postgres", "dbname": "dwh", "schema": "gold",
                           "user": "bi_reader"},
              "collection": COLLECTION, "dashboard": DASHBOARD, "cards": export_cards,
              "url": f"http://localhost:3001/dashboard/{dash_id}"}
    try:
        EXPORT.parent.mkdir(parents=True, exist_ok=True)
        EXPORT.write_text(json.dumps(export, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError as exc:
        log.warning("export non écrit : %s", exc)
    log.info("tableau de bord prêt : %s", export["url"])
    return export


def main(provision_fn=None, wait_s=None, sleep=time.sleep, clock=time.monotonic) -> dict:
    """Provisionne Metabase en l'attendant s'il démarre encore (METABASE_WAIT_SECONDS, 900 s
    par défaut) ; une erreur définitive (ex. : 401) est remontée immédiatement."""
    provision_fn = provision_fn or provision
    wait_s = int(os.environ.get("METABASE_WAIT_SECONDS", "900")) if wait_s is None else wait_s
    deadline = clock() + wait_s
    while True:
        try:
            return provision_fn()
        except Exception as exc:  # noqa: BLE001 – tri transitoire / définitif ci-dessous
            if not is_transient(exc) or clock() >= deadline:
                raise
            log.warning("Metabase pas encore prêt (%s) – nouvel essai", str(exc)[:200])
            sleep(min(10.0, max(deadline - clock(), 0.0)))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s - %(message)s")
    main()
