"""Job gold : recalcul des avantages à partir des référentiels et des paramètres."""

import pytest

from spark_jobs.gold_avantages import (
    compute_activite_mensuelle, compute_avantage_salarie, compute_kpi_global, compute_trajet_mensuel,
)

from conftest import PARAMS, REF


def test_avantage_salarie(spark, salaries, activites):
    df = compute_avantage_salarie(salaries, activites, PARAMS, REF, "v1")
    r = {x["id_salarie"]: x for x in df.collect()}
    assert r[1]["statut_trajet"] == "conforme" and r[1]["montant_prime"] == pytest.approx(2180)
    assert r[1]["nb_activites_12m"] == 16 and r[1]["jours_bien_etre"] == 5
    assert r[1]["cout_bien_etre"] == pytest.approx(5 * 43600 / 218)
    assert r[2]["statut_trajet"] == "anomalie" and r[2]["eligible_prime"] is False
    assert r[1]["nb_mois_trajet_conformes"] == 12 and r[1]["taux_jours_trajet_moyen"] == pytest.approx(1.0)
    # 6 mois conformes sur 12 : prime au prorata
    assert r[3]["seuil_km"] == 25 and r[3]["montant_prime"] == pytest.approx(2500 * 6 / 12)
    assert r[3]["nb_mois_trajet_conformes"] == 6
    # les trajets ne comptent pas dans les activités du bien-être
    assert r[3]["nb_activites_12m"] == 5 and r[3]["eligible_bien_etre"] is False
    assert r[4]["statut_trajet"] == "non_concerne" and r[4]["nb_activites_12m"] == 0
    assert r[4]["nb_mois_trajet_conformes"] == 0 and r[4]["taux_jours_trajet_moyen"] is None
    assert {x["params_version"] for x in r.values()} == {"v1"}


def test_parameters_change_is_reflected(spark, salaries, activites):
    params = {**PARAMS, "max_km_marche": "50", "taux_prime": "0.10"}
    r = {x["id_salarie"]: x for x in compute_avantage_salarie(salaries, activites, params, REF, "v2").collect()}
    assert r[2]["statut_trajet"] == "conforme" and r[2]["montant_prime"] == pytest.approx(3000)


def test_kpi_global(spark, salaries, activites):
    av = compute_avantage_salarie(salaries, activites, PARAMS, REF, "v1")
    k = compute_kpi_global(av, activites, REF, "v1").collect()[0]
    assert k["nb_salaries"] == 4
    assert k["nb_eligibles_prime"] == 2
    assert k["cout_prime"] == pytest.approx(2180 + 1250)
    assert k["nb_anomalies_trajet"] == 1
    assert k["nb_eligibles_bien_etre"] == 1
    assert k["nb_activites_12m"] == 21                 # hors trajets
    # trajets des 12 mois glissants (même période que les activités)
    assert k["nb_trajets_12m"] == activites.where("trajet_domicile_travail AND date_debut >= '2025-11-04'").count()
    assert k["nb_salaries_actifs"] == 2
    assert k["cout_total"] == pytest.approx(2180 + 1250 + 1000)
    assert k["masse_salariale"] == pytest.approx(183600)


def test_activite_mensuelle(spark, salaries, activites):
    df = compute_activite_mensuelle(activites, salaries, REF)
    tennis = [r for r in df.collect() if r["sport"] == "Tennis"]
    assert len(tennis) == 1 and tennis[0]["nb_activites"] == 5 and tennis[0]["distance_km"] == 0
    assert str(tennis[0]["mois"]) == "2026-03-01"
    assert all(str(r["mois"]) >= "2025-11-01" for r in df.collect())

    assert not [r for r in df.collect() if r["sport"] in ("Marche", "Vélo")]      # trajets exclus


def test_trajet_mensuel_regle_des_50_pourcent(spark, salaries, activites):
    rows = compute_trajet_mensuel(salaries, activites, PARAMS, REF).collect()
    assert {r["id_salarie"] for r in rows} == {1, 2, 3}             # salariés au moyen sportif
    assert len(rows) == 36                                          # 12 mois complets chacun
    s3 = sorted((r for r in rows if r["id_salarie"] == 3), key=lambda r: r["mois"])
    assert str(s3[0]["mois"]) == "2025-11-01" and str(s3[-1]["mois"]) == "2026-10-01"
    assert [r["conforme"] for r in s3] == [True] * 6 + [False] * 6   # exactement 50 % -> conforme
    for r in s3:
        assert r["jours_trajet"] <= r["jours_ouvres"]               # samedis non comptés
        assert r["taux_jours_trajet"] == pytest.approx(r["jours_trajet"] / r["jours_ouvres"])
    s1 = [r for r in rows if r["id_salarie"] == 1]
    assert all(r["jours_trajet"] == r["jours_ouvres"] and r["conforme"] for r in s1)  # aller + retour = 1 jour


def test_seuil_de_jours_parametrable(spark, salaries, activites):
    params = {**PARAMS, "taux_min_jours_trajet": "0.6"}
    r = {x["id_salarie"]: x for x in compute_avantage_salarie(salaries, activites, params, REF, "v3").collect()}
    assert r[3]["nb_mois_trajet_conformes"] == 0 and r[3]["montant_prime"] == 0 and r[3]["eligible_prime"] is False
    assert r[1]["nb_mois_trajet_conformes"] == 12


def test_gold_is_pseudonymised(spark, salaries, activites):
    # RGPD : la couche gold (et donc Metabase) n'identifie les salariés que par leur ID
    from spark_jobs.gold_avantages import GOLD_TABLES
    av = compute_avantage_salarie(salaries, activites, PARAMS, REF, "v1")
    tr = compute_trajet_mensuel(salaries, activites, PARAMS, REF)
    for cols in [av.columns, tr.columns] + list(GOLD_TABLES.values()):
        assert not {"nom", "prenom"} & set(cols)
    assert "id_salarie" in av.columns and "id_salarie" in tr.columns
