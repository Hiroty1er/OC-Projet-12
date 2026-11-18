-- =============================================================================
-- dwh 001 : traçabilité des tests du pipeline (idempotent, rejouable)
--   - id_cycle : regroupe les étapes d'un même cycle « étape -> test »
--   - run_log  : logs de chaque étape (diagnostic d'un test en échec dans Grafana)
--   - dq_result.id_run : relie chaque contrôle Soda au test qui l'a exécuté
-- =============================================================================
ALTER TABLE monitoring.pipeline_run ADD COLUMN IF NOT EXISTS id_cycle TEXT;
CREATE INDEX IF NOT EXISTS pipeline_run_id_cycle_idx ON monitoring.pipeline_run (id_cycle);
CREATE INDEX IF NOT EXISTS pipeline_run_status_idx ON monitoring.pipeline_run (status, job_name);

ALTER TABLE monitoring.dq_result ADD COLUMN IF NOT EXISTS id_run BIGINT;
CREATE INDEX IF NOT EXISTS dq_result_id_run_idx ON monitoring.dq_result (id_run);

CREATE TABLE IF NOT EXISTS monitoring.run_log (
    id_log     BIGSERIAL PRIMARY KEY,
    id_run     BIGINT NOT NULL REFERENCES monitoring.pipeline_run (id_run) ON DELETE CASCADE,
    logged_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    level      TEXT NOT NULL,
    logger     TEXT,
    message    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS run_log_id_run_idx ON monitoring.run_log (id_run, id_log);

-- Écriture par le pipeline, purge des logs anciens des étapes réussies, lecture par Grafana
GRANT SELECT, INSERT, DELETE ON monitoring.run_log TO app_writer, spark_etl;
GRANT USAGE, SELECT ON SEQUENCE monitoring.run_log_id_log_seq TO app_writer, spark_etl;
GRANT SELECT ON monitoring.run_log TO grafana_reader;
