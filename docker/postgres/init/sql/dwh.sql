-- =============================================================================
-- Entrepôt "dwh" : couche gold (restitution) + monitoring du pipeline
-- =============================================================================
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
-- Une session oubliée « idle in transaction » ne doit pas bloquer les recalculs
ALTER DATABASE dwh SET idle_in_transaction_session_timeout = '60s';

CREATE SCHEMA gold;
CREATE SCHEMA monitoring;

-- ----------------------------------------------------------------- Monitoring
CREATE TABLE monitoring.pipeline_run (
    id_run         BIGSERIAL PRIMARY KEY,
    job_name       TEXT NOT NULL,
    started_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    ended_at       TIMESTAMPTZ,
    status         TEXT NOT NULL CHECK (status IN ('running', 'success', 'failed')),
    rows_in        BIGINT,
    rows_out       BIGINT,
    details        JSONB,
    error_message  TEXT
);
CREATE INDEX ON monitoring.pipeline_run (job_name, started_at DESC);

CREATE TABLE monitoring.dq_result (
    id_result   BIGSERIAL PRIMARY KEY,
    run_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    dataset     TEXT NOT NULL,
    check_name  TEXT NOT NULL,
    outcome     TEXT NOT NULL CHECK (outcome IN ('pass', 'warn', 'fail')),
    value       TEXT
);
CREATE INDEX ON monitoring.dq_result (run_at DESC);

CREATE TABLE monitoring.table_volume (
    measured_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    layer        TEXT NOT NULL,       -- source | bronze | silver | gold
    table_name   TEXT NOT NULL,
    row_count    BIGINT NOT NULL
);
CREATE INDEX ON monitoring.table_volume (measured_at DESC);

-- ------------------------------------------------------------------- Gold
-- Tables (re)calculées intégralement par spark_jobs/gold_avantages.py
CREATE TABLE gold.avantage_salarie (
    id_salarie           INTEGER PRIMARY KEY,
    nom                  TEXT,
    prenom               TEXT,
    business_unit        TEXT,
    type_contrat         TEXT,
    moyen_deplacement    TEXT,
    sport_declare        TEXT,
    salaire_brut         INTEGER,
    distance_km          DOUBLE PRECISION,
    seuil_km             DOUBLE PRECISION,
    statut_trajet        TEXT,
    eligible_prime       BOOLEAN,
    montant_prime        DOUBLE PRECISION,
    nb_activites_12m     INTEGER,
    eligible_bien_etre   BOOLEAN,
    jours_bien_etre      INTEGER,
    cout_bien_etre       DOUBLE PRECISION,
    params_version       TEXT,
    computed_at          TIMESTAMPTZ,
    nb_mois_trajet_conformes INTEGER,          -- prime au prorata des mois conformes / 12
    taux_jours_trajet_moyen  DOUBLE PRECISION
);

-- Règle des 50 % : jours ouvrés avec au moins un trajet sportif (Strava), par mois complet
CREATE TABLE gold.trajet_mensuel (
    id_salarie         INTEGER,
    nom                TEXT,
    prenom             TEXT,
    business_unit      TEXT,
    moyen_deplacement  TEXT,
    mois               DATE,
    jours_ouvres       INTEGER,
    jours_trajet       INTEGER,
    taux_jours_trajet  DOUBLE PRECISION,
    conforme           BOOLEAN,
    computed_at        TIMESTAMPTZ
);

CREATE TABLE gold.activite_mensuelle (
    mois                DATE,
    business_unit       TEXT,
    sport               TEXT,
    nb_activites        INTEGER,
    nb_salaries         INTEGER,
    distance_km         DOUBLE PRECISION,
    duree_h             DOUBLE PRECISION,
    computed_at         TIMESTAMPTZ
);

CREATE TABLE gold.kpi_global (
    nb_salaries             INTEGER,
    nb_salaries_actifs      INTEGER,
    nb_activites_12m        INTEGER,
    nb_eligibles_prime      INTEGER,
    cout_prime              DOUBLE PRECISION,
    nb_anomalies_trajet     INTEGER,
    nb_eligibles_bien_etre  INTEGER,
    jours_bien_etre         INTEGER,
    cout_bien_etre          DOUBLE PRECISION,
    cout_total              DOUBLE PRECISION,
    masse_salariale         DOUBLE PRECISION,
    params_version          TEXT,
    periode_debut           DATE,
    periode_fin             DATE,
    computed_at             TIMESTAMPTZ,
    nb_trajets_12m          INTEGER
);

-- Historique des indicateurs : une ligne par recalcul (traçabilité des
-- changements de paramètres ou de données sources)
CREATE TABLE gold.kpi_historique (LIKE gold.kpi_global);

-- ----------------------------------------------------------------- Sécurité
GRANT USAGE ON SCHEMA monitoring TO app_writer, spark_etl, grafana_reader;
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA monitoring TO app_writer, spark_etl;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA monitoring TO app_writer, spark_etl;
GRANT SELECT ON ALL TABLES IN SCHEMA monitoring TO grafana_reader;

GRANT USAGE ON SCHEMA gold TO spark_etl, bi_reader, app_writer, grafana_reader;
GRANT SELECT, INSERT, UPDATE, DELETE, TRUNCATE ON ALL TABLES IN SCHEMA gold TO spark_etl;
GRANT SELECT ON ALL TABLES IN SCHEMA gold TO bi_reader, app_writer;
GRANT SELECT ON gold.kpi_global, gold.kpi_historique TO grafana_reader;
