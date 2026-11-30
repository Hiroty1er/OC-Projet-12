"""Tests de bout en bout (plateforme démarrée : docker compose up -d).

    docker compose run --rm test-e2e

- activité « live » -> Redpanda (strava.activites) -> slack-notifier -> sport.notification_slack ;
  un trajet domicile-travail n'est pas publié sur Slack ;
- initialisation : chaque étape suivie de son test, toutes conformes ;
- couche gold : règle des 50 % de jours ouvrés avec trajet, prime au prorata des mois conformes ;
- synchronisation RH / Sport rejouée : aucune nouvelle ligne (ajout seul, sans doublon) ;
- saisie manuelle RH des activités : chaque ligne publiée une fois, rejeu sans republication ;
- changement de paramètre -> recalcul automatique de la couche gold (sans commande) ;
- test du pipeline en échec -> pas de publication, logs consultables, alerte Grafana.
"""
import time
from datetime import datetime, timedelta, timezone

import pytest

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def conn():
    from sportdata.db import connect
    with connect("sport_source") as c:
        yield c


def _wait(fn, timeout=90, every=2):
    end = time.time() + timeout
    while time.time() < end:
        res = fn()
        if res:
            return res
        time.sleep(every)
    return None


def test_history_published_in_redpanda():
    from sportdata.strava.producer import topic_message_count
    assert topic_message_count() >= 3000


def _publish(activity, source="live"):
    from sportdata.strava.events import make_event
    from sportdata.strava.producer import StravaProducer
    evt = make_event(activity, source=source, emis_le=activity["date_fin"])
    prod = StravaProducer()
    prod.send(evt)
    assert prod.flush() == 0
    return evt["id_activite"]


def _notification(conn, id_activite):
    return conn.execute("SELECT message, statut FROM sport.notification_slack WHERE id_activite = %s",
                        (id_activite,)).fetchone()


def test_live_activity_triggers_slack_notification(conn):
    import uuid
    now = datetime.now(timezone.utc)
    id_salarie = conn.execute("SELECT min(id_salarie) FROM rh.salarie").fetchone()[0]
    id_activite = _publish({"id_activite": f"e2e-{uuid.uuid4()}", "id_salarie": id_salarie, "sport": "Course à pied",
                            "date_debut": now - timedelta(minutes=46), "date_fin": now, "distance_m": 10800,
                            "commentaire": "test e2e", "trajet_domicile_travail": False})
    row = _wait(lambda: _notification(conn, id_activite))
    assert row is not None, "aucune notification Slack produite"
    assert "10,8 km" in row[0] and row[1] in ("dry_run", "envoye")


def test_commute_is_not_posted_on_slack(conn):
    import uuid
    now = datetime.now(timezone.utc)
    id_salarie = conn.execute("SELECT min(id_salarie) FROM rh.salarie").fetchone()[0]
    commute_id = _publish({"id_activite": f"e2e-{uuid.uuid4()}", "id_salarie": id_salarie, "sport": "Vélo",
                           "date_debut": now - timedelta(minutes=30), "date_fin": now, "distance_m": 6000,
                           "commentaire": None, "trajet_domicile_travail": True})
    sport_id = _publish({"id_activite": f"e2e-{uuid.uuid4()}", "id_salarie": id_salarie, "sport": "Vélo",
                         "date_debut": now - timedelta(minutes=40), "date_fin": now - timedelta(minutes=20),
                         "distance_m": 6000, "commentaire": None, "trajet_domicile_travail": False})
    assert _wait(lambda: _notification(conn, sport_id)) is not None
    assert _notification(conn, commute_id) is None       # même partition, publié avant : traité et ignoré


def _dwh():
    from sportdata.db import connect
    return connect("dwh", autocommit=True)


def test_monitoring_and_gold_populated():
    with _dwh() as c:
        jobs = {r[0] for r in c.execute(
            "SELECT DISTINCT job_name FROM monitoring.pipeline_run WHERE status = 'success'").fetchall()}
        assert {"rh_loader", "test_rh", "strava_topic", "test_strava_topic", "generator_history",
                "test_activites"} <= jobs
        assert _wait(lambda: c.execute("SELECT count(*) FROM monitoring.pipeline_run WHERE job_name = "
                                       "'gold_publication' AND status = 'success'").fetchone()[0],
                     timeout=420, every=10)
        assert c.execute("SELECT count(*) FROM gold.kpi_global").fetchone()[0] == 1
        assert _wait(lambda: c.execute("SELECT count(*) FROM monitoring.pipeline_run WHERE job_name = "
                                       "'test_silver' AND status = 'success'").fetchone()[0], timeout=60)


def test_gold_applies_50_percent_rule_and_prorata():
    with _dwh() as c:
        n, conformes = c.execute("SELECT count(*), sum(conforme::int) FROM gold.trajet_mensuel").fetchone()
        assert n > 0 and 0 < conformes < n                # des mois conformes et non conformes
        from sportdata.db import connect
        with connect("sport_source") as src:
            taux = float(src.execute("SELECT valeur FROM param.parametre_courant WHERE cle = 'taux_prime'")
                         .fetchone()[0])
        bad = c.execute("""SELECT count(*) FROM gold.avantage_salarie
                           WHERE eligible_prime AND abs(montant_prime - salaire_brut * %s
                                                         * nb_mois_trajet_conformes / 12.0) > 0.01""",
                        (taux,)).fetchone()[0]
        assert bad == 0                                    # prime = 5 % x salaire x mois conformes / 12
        assert c.execute("SELECT count(*) FROM gold.avantage_salarie WHERE eligible_prime "
                         "AND nb_mois_trajet_conformes = 0").fetchone()[0] == 0


def test_rh_sync_replayed_adds_no_row(conn):
    from sportdata.init_pipeline import sync_once

    def counts():
        return conn.execute("SELECT (SELECT count(*) FROM rh.salarie_historique), "
                            "(SELECT count(*) FROM rh.validation_trajet), (SELECT count(*) FROM rh.salarie)").fetchone()
    assert sync_once() == 0
    conn.commit()
    before = counts()
    assert sync_once() == 0
    conn.commit()
    assert counts() == before


def test_saisie_rh_publiee_une_seule_fois(conn):
    """Saisie manuelle RH : chaque ligne du fichier est publiée, rejouer la synchronisation ne publie rien."""
    from sportdata.init_pipeline import sync_once
    from sportdata.saisie.declarations import parse_saisie, read_saisie, saisie_path
    assert sync_once() == 0
    conn.commit()
    rows = read_saisie(saisie_path())
    nb_lignes = len(parse_saisie(rows or [], None))
    actives = lambda: conn.execute("SELECT count(*), max(publie_le) FROM sport.saisie_activite "  # noqa: E731
                                   "WHERE annule_le IS NULL").fetchone()
    before = actives()
    assert before[0] == nb_lignes
    assert sync_once() == 0
    conn.commit()
    assert actives() == before                          # aucune republication
    with _dwh() as c:
        last = c.execute("SELECT rows_out FROM monitoring.pipeline_run WHERE job_name = 'saisie_activites' "
                         "AND status = 'success' ORDER BY id_run DESC LIMIT 1").fetchone()
    assert last[0] == 0


def test_last_init_cycle_runs_each_step_then_its_test():
    with _dwh() as c:
        rows = c.execute("""SELECT job_name, status FROM monitoring.pipeline_run WHERE id_cycle = (
                              SELECT id_cycle FROM monitoring.pipeline_run WHERE job_name = 'test_strava_topic'
                              ORDER BY id_run DESC LIMIT 1) ORDER BY id_run""").fetchall()
    assert [r[0] for r in rows] == ["test_migrations", "rh_loader", "test_rh", "publication_referentiels",
                                    "test_referentiels",
                                    "strava_topic", "test_strava_topic", "generator_history", "test_activites",
                                    "saisie_activites", "test_saisie_activites",
                                    "metabase_provision", "test_metabase"]   # un seul conteneur sportdata-init
    assert {r[1] for r in rows} == {"success"}


# ------------------------------------------------------ paramètres et tests en échec
@pytest.fixture
def parametre(conn):
    """Insère un paramètre en vigueur aujourd'hui, puis le retire (recalcul automatique au retour)."""
    inserted = []

    def set_param(cle, valeur):
        conn.execute("INSERT INTO param.parametre (cle, date_effet, valeur, description) "
                     "VALUES (%s, current_date, %s, 'test e2e') ON CONFLICT (cle, date_effet) "
                     "DO UPDATE SET valeur = EXCLUDED.valeur, description = EXCLUDED.description", (cle, valeur))
        conn.commit()
        inserted.append(cle)
    yield set_param
    for cle in inserted:
        conn.execute("DELETE FROM param.parametre WHERE cle = %s AND date_effet = current_date "
                     "AND description = 'test e2e'", (cle,))
    conn.commit()


def _last_run(c, job, since_id):
    return c.execute("SELECT id_run, status, id_cycle FROM monitoring.pipeline_run WHERE job_name = %s "
                     "AND id_run > %s ORDER BY id_run DESC LIMIT 1", (job, since_id)).fetchone()


def _max_run_id(c):
    return c.execute("SELECT coalesce(max(id_run), 0) FROM monitoring.pipeline_run").fetchone()[0]


def test_parameter_change_recomputes_gold_without_any_command(parametre):
    with _dwh() as c:
        start = _max_run_id(c)
        before = c.execute("SELECT params_version, nb_anomalies_trajet FROM gold.kpi_global").fetchone()
        parametre("max_km_velo", "15")
        after = _wait(lambda: (lambda r: r if r[0] != before[0] else None)(
            c.execute("SELECT params_version, nb_anomalies_trajet FROM gold.kpi_global").fetchone()),
            timeout=300, every=5)
        assert after is not None, "la couche gold n'a pas été recalculée automatiquement"
        assert after[1] >= before[1]                     # seuil vélo abaissé : au moins autant d'anomalies
        run = _wait(lambda: (lambda r: r if r and r[1] != "running" else None)(_last_run(c, "test_gold_publie", start)),
                    timeout=120, every=5)
        assert run is not None and run[1] == "success"   # la publication a été contrôlée par Soda


def test_failed_test_blocks_publication_keeps_logs_and_alerts(parametre):
    with _dwh() as c:
        start = _max_run_id(c)
        published = c.execute("SELECT params_version FROM gold.kpi_global").fetchone()[0]
        parametre("taux_prime", "0.9")                   # taux aberrant : prime > 50 % du salaire
        run = _wait(lambda: c.execute(
            "SELECT id_run, status, id_cycle FROM monitoring.pipeline_run WHERE job_name = 'test_gold_calcul' "
            "AND status = 'failed' AND id_run > %s ORDER BY id_run DESC LIMIT 1", (start,)).fetchone(),
            timeout=300, every=5)
        assert run is not None, "le test gold aurait dû échouer"
        id_run, _, id_cycle = run
        # publication bloquée : la couche gold servie à Metabase est inchangée
        assert c.execute("SELECT count(*) FROM monitoring.pipeline_run WHERE id_cycle = %s "
                         "AND job_name = 'gold_publication'", (id_cycle,)).fetchone()[0] == 0
        assert c.execute("SELECT params_version FROM gold.kpi_global").fetchone()[0] == published
        # logs du test consultables pour le diagnostic
        logs = [r[0] for r in c.execute("SELECT message FROM monitoring.run_log WHERE id_run = %s AND level = 'ERROR'",
                                        (id_run,)).fetchall()]
        assert any("prime > 50 % du salaire" in m for m in logs)
        assert any("Traceback" in m for m in logs)
    alert = _wait(lambda: _grafana_alert("test_gold_calcul"), timeout=180, every=10)
    assert alert, "aucune alerte Grafana « Test du pipeline en échec » pour test_gold_calcul"
    assert f"var-id_run={id_run}" in alert["annotations"]["diagnostic"]


def _grafana_alert(test_name):
    import os

    import requests
    url = os.environ.get("GRAFANA_URL", "http://grafana:3000") + "/api/prometheus/grafana/api/v1/alerts"
    auth = (os.environ["GRAFANA_ADMIN_USER"], os.environ["GRAFANA_ADMIN_PASSWORD"])
    alerts = requests.get(url, auth=auth, timeout=10).json()["data"]["alerts"]
    return next((a for a in alerts if a["labels"].get("test") == test_name and a["state"].lower() == "alerting"), None)
