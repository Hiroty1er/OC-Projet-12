"""Orchestrateur du cycle gold : détection des changements, ordre étape -> test, write-audit-publish."""
from datetime import datetime, timedelta

from sportdata.monitoring.runs import MemoryRecorder
from sportdata.pipeline import ValidationFailed, run_cycle
from spark_jobs.pipeline import GoldOps, Signature, active_count, build_gold_steps, check_silver, should_run

T0 = datetime(2026, 11, 10, 12, 0)


# ---------------------------------------------------------- détection des changements
def test_signature_changes_with_params_silver_or_rh():
    base = Signature(params_version="p1", silver_version=10, rh_version=3)
    assert base == Signature("p1", 10, 3)
    for other in (Signature("p2", 10, 3), Signature("p1", 11, 3), Signature("p1", 10, 4)):
        assert other != base


def test_rh_version_follows_validated_referentials_only():
    # la gold n'est recalculée qu'avec des référentiels RH contrôlés (test_referentiels réussi)
    from spark_jobs.pipeline import RH_VERSION_SQL
    assert "job_name = 'test_referentiels'" in RH_VERSION_SQL and "status = 'success'" in RH_VERSION_SQL


def test_should_run_on_first_cycle_change_or_interval():
    sig = Signature("p1", 10, 3)
    assert should_run(None, sig, None, T0, interval_s=3600)                          # démarrage
    assert not should_run(sig, sig, T0, T0 + timedelta(minutes=5), interval_s=3600)  # rien de neuf
    assert should_run(sig, Signature("p2", 10, 3), T0, T0 + timedelta(seconds=30), interval_s=3600)
    assert should_run(sig, sig, T0, T0 + timedelta(hours=1, seconds=1), interval_s=3600)  # fenêtre glissante


# ---------------------------------------------------------------- test_silver
def _silver(spark, rows):
    return spark.createDataFrame(rows, "id_activite string, id_salarie int")


def test_active_count_from_bronze(spark):
    bronze = spark.createDataFrame([("a", "c", 1, 0, 1), ("a", "u", 2, 0, 2), ("b", "c", 1, 0, 3),
                                    ("b", "d", 3, 0, 4), ("c", "c", 1, 1, 0)],
                                   "id_activite string, op string, emis_le long, kafka_partition int, kafka_offset long")
    assert active_count(bronze) == 2                     # a (mis à jour) et c ; b supprimée


def test_silver_conforme(spark):
    assert check_silver(_silver(spark, [("1", 10), ("2", 11)]), nb_source=2) == []


def test_silver_ecart_doublon_et_salarie_manquant(spark):
    issues = check_silver(_silver(spark, [("1", 10), ("1", 10), ("2", None)]), nb_source=5)
    text = " | ".join(issues)
    assert "3 activités en silver, 5 en source" in text
    assert "1 doublon(s)" in text
    assert "1 activité(s) sans salarié" in text


def test_silver_tolerance(spark):
    assert check_silver(_silver(spark, [("1", 10)]), nb_source=2, tolerance=1) == []


# ---------------------------------------------------------------- cycle gold
def _ops(calls, fail_on=None):
    def op(name):
        def fn(ctx):
            calls.append(name)
            if name == fail_on:
                raise ValidationFailed(f"{name} non conforme")
        return fn
    return GoldOps(test_silver=op("test_silver"), compute=op("spark_gold_avantages"),
                   test_compute=op("test_gold_calcul"), stage=op("gold_staging"),
                   test_staged=op("test_gold_staging"), publish=op("gold_publication"),
                   test_published=op("test_gold_publie"))


def test_gold_cycle_order():
    calls, rec = [], MemoryRecorder()
    assert run_cycle(rec, build_gold_steps(_ops(calls))).ok
    assert calls == ["test_silver", "spark_gold_avantages", "test_gold_calcul", "gold_staging",
                     "test_gold_staging", "gold_publication", "test_gold_publie"]


def test_no_publication_when_gold_test_fails():
    calls, rec = [], MemoryRecorder()
    result = run_cycle(rec, build_gold_steps(_ops(calls, fail_on="test_gold_calcul")))
    assert "gold_publication" not in calls and result.failed_step == "test_gold_calcul"


def test_no_computation_when_silver_test_fails():
    calls = []
    result = run_cycle(MemoryRecorder(), build_gold_steps(_ops(calls, fail_on="test_silver")))
    assert calls == ["test_silver"] and not result.ok


def test_no_publication_when_staged_gold_fails_soda():
    # la couche gold est contrôlée par Soda dans le schéma gold_staging, AVANT d'être visible des RH
    calls = []
    result = run_cycle(MemoryRecorder(), build_gold_steps(_ops(calls, fail_on="test_gold_staging")))
    assert "gold_publication" not in calls and result.failed_step == "test_gold_staging"
