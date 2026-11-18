"""Contrôles de la couche gold AVANT publication (write-audit-publish)."""
import pytest

from spark_jobs.gold_avantages import check_gold, compute_avantage_salarie, compute_kpi_global
from conftest import PARAMS, REF


@pytest.fixture
def gold(spark, salaries, activites):
    av = compute_avantage_salarie(salaries, activites, PARAMS, REF, "v1")
    return av, compute_kpi_global(av, activites, REF, "v1")


def test_gold_conforme(gold):
    av, kpi = gold
    assert check_gold(av, kpi, nb_salaries_ref=4, params=PARAMS) == []


def test_salarie_en_double_et_effectif_incomplet(spark, gold):
    av, kpi = gold
    issues = check_gold(av.union(av.limit(1)), kpi, nb_salaries_ref=6, params=PARAMS)
    text = " | ".join(issues)
    assert "1 salarié(s) en double" in text
    assert "5 lignes pour 6 salariés au référentiel" in text


def test_prime_superieure_a_50_pourcent_du_salaire(spark, salaries, activites):
    params = {**PARAMS, "taux_prime": "0.9"}                      # taux aberrant saisi par erreur
    av = compute_avantage_salarie(salaries, activites, params, REF, "v9")
    kpi = compute_kpi_global(av, activites, REF, "v9")
    issues = check_gold(av, kpi, nb_salaries_ref=4, params=params)
    assert any("prime > 50 % du salaire" in i for i in issues)


def test_couts_negatifs_et_kpi_multiple(spark, gold):
    from pyspark.sql import functions as F
    av, kpi = gold
    issues = check_gold(av.withColumn("cout_bien_etre", F.lit(-1.0)), kpi.union(kpi), nb_salaries_ref=4,
                        params=PARAMS)
    text = " | ".join(issues)
    assert "coût bien-être négatif" in text
    assert "2 lignes de KPI (1 attendue)" in text


def test_jours_bien_etre_incoherents(spark, gold):
    from pyspark.sql import functions as F
    av, kpi = gold
    issues = check_gold(av.withColumn("jours_bien_etre", F.lit(3)), kpi, nb_salaries_ref=4, params=PARAMS)
    assert any("jours bien-être différents de 0 ou 5" in i for i in issues)


def test_total_kpi_incoherent(spark, gold):
    from pyspark.sql import functions as F
    av, kpi = gold
    issues = check_gold(av, kpi.withColumn("cout_total", F.lit(1.0)), nb_salaries_ref=4, params=PARAMS)
    assert any("coût total" in i for i in issues)


def test_prime_superieure_au_taux_ou_mois_incoherents(spark, gold):
    from pyspark.sql import functions as F
    av, kpi = gold
    issues = check_gold(av.withColumn("nb_mois_trajet_conformes", F.lit(13))
                          .withColumn("montant_prime", F.col("salaire_brut") * 0.06), kpi, nb_salaries_ref=4,
                        params=PARAMS)
    text = " | ".join(issues)
    assert "prime supérieure à taux_prime" in text
    assert "mois de trajet conformes hors de 0 à 12" in text
