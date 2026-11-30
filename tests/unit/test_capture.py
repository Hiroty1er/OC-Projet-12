"""Points 6 et 7 : l'outil de capture signale ses échecs et choisit le bon tableau de bord."""
import importlib.util
import inspect
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "docker" / "capture" / "capture_dashboards.py"


@pytest.fixture(scope="module")
def capture():
    spec = importlib.util.spec_from_file_location("capture_dashboards", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)          # sans Playwright : import différé
    return module


def test_dashboard_name_matches_provisioning(capture):
    from sportdata.bi.metabase_provision import DASHBOARD
    assert capture.METABASE_DASHBOARD == DASHBOARD


def test_select_latest_active_dashboard_with_exact_name(capture):
    name = capture.METABASE_DASHBOARD
    dashboards = [{"id": 2, "name": name, "archived": False}, {"id": 9, "name": name, "archived": True},
                  {"id": 5, "name": name, "archived": False}, {"id": 7, "name": name + " (copie)", "archived": False}]
    assert capture.select_dashboard(dashboards)["id"] == 5


def test_select_dashboard_fails_when_missing(capture):
    with pytest.raises(LookupError):
        capture.select_dashboard([{"id": 1, "name": "Autre", "archived": False}])


def test_run_all_reports_failure_but_runs_every_capture(capture):
    ran = []

    def ok(browser):
        ran.append("ok")

    def ko(browser):
        ran.append("ko")
        raise RuntimeError("Grafana indisponible")
    assert capture.run_all([ko, ok], browser=None) == 1
    assert ran == ["ko", "ok"]
    assert capture.run_all([ok], browser=None) == 0


def test_http_calls_have_timeouts(capture):
    src = inspect.getsource(capture.metabase)
    assert src.count("requests.") == src.count("timeout=")


def test_grafana_dashboards_are_not_captured_full_page(capture):
    # une capture « full_page » redimensionne la fenêtre : Grafana redessine alors des panneaux vides
    assert "full_page=True" not in inspect.getsource(capture.grafana)


def test_metabase_capture_height_follows_dashboard_rows(capture):
    from sportdata.bi.metabase_provision import CARDS
    cards = [{"row": row, "size_y": h} for *_rest, (_c, row, _w, h) in CARDS]
    rows = max(c["row"] + c["size_y"] for c in cards)
    assert capture.metabase_height(cards) == 150 + rows * 50
    assert capture.metabase_height([]) == 2080                    # repli si le détail n'est pas disponible


def test_redpanda_capture_shows_strava_topic(capture):
    import inspect as _inspect
    src = _inspect.getsource(capture.console)
    assert "strava.activites" in src and "sport.sport.activite" not in src


def test_browser_contexts_use_french_locale_and_paris_timezone(capture):
    # navigateur du conteneur en UTC : Grafana (fuseau « browser ») affichait 22:53 pour 23:53
    assert capture.BROWSER_CONTEXT == {"locale": "fr-FR", "timezone_id": "Europe/Paris"}
    for fn in (capture.metabase, capture.grafana, capture.console):
        src = inspect.getsource(fn)
        assert "**BROWSER_CONTEXT" in src and 'locale="fr-FR"' not in src, fn.__name__
