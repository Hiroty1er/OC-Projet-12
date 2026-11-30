"""Capture des tableaux de bord Metabase et Grafana (PNG pleine page + PDF).

Service outil du docker compose (script copié dans l'image, réseau Docker interne) :
    docker compose run --rm capture          -> docs/captures/
"""
import os
import sys
from pathlib import Path
from urllib.parse import urlparse

import requests

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "/out")
MB = os.environ.get("METABASE_URL", "http://metabase:3000")
GF = os.environ.get("GRAFANA_URL", "http://grafana:3000")
RP = os.environ.get("CONSOLE_URL", "http://redpanda-console:8080")
# nom du tableau de bord créé par sportdata.bi.metabase_provision (vérifié par les tests unitaires)
METABASE_DASHBOARD = "Avantages sportifs – impact financier et pratique sportive"
HTTP_TIMEOUT = 30
# le conteneur tourne en UTC : sans fuseau explicite, Grafana (fuseau « browser ») décale les heures
BROWSER_CONTEXT = {"locale": "fr-FR", "timezone_id": "Europe/Paris"}


def select_dashboard(dashboards):
    """Dernier tableau de bord actif portant exactement le nom provisionné."""
    found = [d for d in dashboards if d.get("name") == METABASE_DASHBOARD and not d.get("archived")]
    if not found:
        raise LookupError(f"tableau de bord « {METABASE_DASHBOARD} » absent de Metabase")
    return max(found, key=lambda d: d["id"])


def metabase_height(dashcards) -> int:
    """Hauteur de fenêtre couvrant toutes les cartes (≈ 50 px par rangée de la grille Metabase)."""
    rows = max((c.get("row", 0) + c.get("size_y", 0) for c in dashcards), default=0)
    return 150 + rows * 50 if rows else 2080


def metabase(browser):
    resp = requests.post(f"{MB}/api/session", json={"username": os.environ["METABASE_ADMIN_EMAIL"],
                                                    "password": os.environ["METABASE_ADMIN_PASSWORD"]},
                         timeout=HTTP_TIMEOUT)
    resp.raise_for_status()
    s = resp.json()["id"]
    resp = requests.get(f"{MB}/api/dashboard", headers={"X-Metabase-Session": s}, timeout=HTTP_TIMEOUT)
    resp.raise_for_status()
    dash = select_dashboard(resp.json())
    ctx = browser.new_context(viewport={"width": 1600, "height": 1000}, device_scale_factor=1.5, **BROWSER_CONTEXT)
    ctx.add_cookies([{"name": "metabase.SESSION", "value": s, "domain": urlparse(MB).hostname, "path": "/"}])
    page = ctx.new_page()
    page.goto(f"{MB}/dashboard/{dash['id']}", wait_until="networkidle")
    page.wait_for_timeout(6000)
    # le contenu défile dans un conteneur interne : on agrandit la fenêtre à la hauteur du tableau de bord
    detail = requests.get(f"{MB}/api/dashboard/{dash['id']}", headers={"X-Metabase-Session": s},
                          timeout=HTTP_TIMEOUT)
    detail.raise_for_status()
    height = metabase_height(detail.json().get("dashcards") or [])
    page.set_viewport_size({"width": 1600, "height": height})
    page.wait_for_timeout(4000)
    page.screenshot(path=str(OUT / "metabase_dashboard.png"), full_page=True)
    page.pdf(path=str(OUT / "metabase_dashboard.pdf"), width="1600px", height=f"{height}px",
             print_background=True)
    ctx.close()


def _grafana_dashboard(page, uid, query=""):
    """Ouvre un tableau de bord dans une fenêtre assez haute pour l'afficher en entier, puis
    attend l'affichage réel des panneaux. Une capture « full_page » redimensionnerait la
    fenêtre, et Grafana redessinerait alors le tableau de bord à vide."""
    panels = page.context.request.get(f"{GF}/api/dashboards/uid/{uid}").json()["dashboard"]["panels"]
    rows = max(p["gridPos"]["y"] + p["gridPos"]["h"] for p in panels)
    page.set_viewport_size({"width": 1600, "height": 160 + rows * 38})   # 1 unité de grille ≈ 38 px
    page.goto(f"{GF}/d/{uid}?orgId=1{query}", wait_until="networkidle")
    page.wait_for_selector('[data-testid^="data-testid Panel header"]', timeout=90000)
    page.mouse.move(800, 5)                  # pas de survol du menu (infobulle « Undock menu »)
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(6000)              # rendu des graphiques après réception des données


def grafana(browser):
    """Monitoring, diagnostic du dernier échec (s'il y en a) et liste des alertes."""
    ctx = browser.new_context(viewport={"width": 1600, "height": 1900}, device_scale_factor=1.5, **BROWSER_CONTEXT)
    resp = ctx.request.post(f"{GF}/login", data={"user": os.environ["GRAFANA_ADMIN_USER"],
                                                 "password": os.environ["GRAFANA_ADMIN_PASSWORD"]})
    assert resp.ok, resp.status
    page = ctx.new_page()
    _grafana_dashboard(page, "sportdata-pipeline", "&from=now-6h&to=now")
    page.screenshot(path=str(OUT / "grafana_monitoring.png"))
    _grafana_dashboard(page, "sportdata-diagnostic")
    page.screenshot(path=str(OUT / "grafana_diagnostic.png"))     # fenêtre déjà à la hauteur du tableau
    page.set_viewport_size({"width": 1600, "height": 1000})
    page.goto(f"{GF}/alerting/list", wait_until="networkidle")
    page.wait_for_timeout(3000)
    rule = page.get_by_text("Test du pipeline en échec")
    if not rule.count():                     # groupe replié : on le déplie pour montrer les règles
        page.locator("button[data-testid*=\"group-collapse-toggle\"]").first.click()
        rule.first.wait_for(timeout=15000)
    page.mouse.move(800, 5)
    page.wait_for_timeout(2000)
    page.screenshot(path=str(OUT / "grafana_alertes.png"))
    ctx.close()


def console(browser):
    ctx = browser.new_context(viewport={"width": 1600, "height": 1000}, device_scale_factor=1.5, **BROWSER_CONTEXT)
    page = ctx.new_page()
    page.goto(f"{RP}/topics/strava.activites", wait_until="networkidle")
    page.wait_for_timeout(5000)
    page.screenshot(path=str(OUT / "redpanda_topic.png"))
    page.goto(f"{RP}/groups", wait_until="networkidle")
    page.wait_for_timeout(4000)
    page.screenshot(path=str(OUT / "redpanda_groupes.png"))
    ctx.close()


def run_all(captures, browser) -> int:
    """Lance toutes les captures, même si l'une échoue ; code de sortie 1 en cas d'échec, pour ne pas
    laisser croire que les images du livrable ont été rafraîchies."""
    failed = []
    for fn in captures:
        try:
            fn(browser)
            print("ok", fn.__name__)
        except Exception as exc:  # noqa: BLE001
            print("échec", fn.__name__, exc)
            failed.append(fn.__name__)
    if failed:
        print("captures en échec :", ", ".join(failed), "– les fichiers correspondants n'ont pas été mis à jour")
    return 1 if failed else 0


def main() -> int:
    from playwright.sync_api import sync_playwright      # import différé : module testable sans navigateur
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            return run_all((metabase, grafana, console), browser)
        finally:
            browser.close()


if __name__ == "__main__":
    sys.exit(main())
