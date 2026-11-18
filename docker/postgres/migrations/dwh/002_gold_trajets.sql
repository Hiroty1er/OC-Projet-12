-- =============================================================================
-- dwh 002 : règle des 50 % de jours ouvrés avec trajet sportif (idempotente)
--   - gold.trajet_mensuel : conformité mensuelle de chaque salarié au moyen sportif
--   - colonnes de prorata de la prime et nombre de trajets dans les KPI
-- =============================================================================
CREATE TABLE IF NOT EXISTS gold.trajet_mensuel (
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

ALTER TABLE gold.avantage_salarie ADD COLUMN IF NOT EXISTS nb_mois_trajet_conformes INTEGER;
ALTER TABLE gold.avantage_salarie ADD COLUMN IF NOT EXISTS taux_jours_trajet_moyen DOUBLE PRECISION;
ALTER TABLE gold.kpi_global ADD COLUMN IF NOT EXISTS nb_trajets_12m INTEGER;
ALTER TABLE gold.kpi_historique ADD COLUMN IF NOT EXISTS nb_trajets_12m INTEGER;

GRANT SELECT, INSERT, UPDATE, DELETE, TRUNCATE ON gold.trajet_mensuel TO spark_etl;
GRANT SELECT ON gold.trajet_mensuel TO bi_reader;
GRANT SELECT ON gold.trajet_mensuel TO app_writer;
