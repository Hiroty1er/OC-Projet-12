-- =============================================================================
-- dwh 003 : publication atomique de la couche gold (idempotente, rejouable)
--   Spark écrit d'abord la couche gold calculée dans gold_staging (invisible de
--   Metabase), Soda la contrôle, puis une SEULE transaction remplace le contenu
--   de gold.* : les RH ne voient jamais une table vide, partielle ou un mélange
--   de deux versions. Toute nouvelle colonne de gold.* doit aussi être ajoutée ici.
-- =============================================================================
CREATE SCHEMA IF NOT EXISTS gold_staging;
REVOKE ALL ON SCHEMA gold_staging FROM PUBLIC;

CREATE TABLE IF NOT EXISTS gold_staging.avantage_salarie (LIKE gold.avantage_salarie);
CREATE TABLE IF NOT EXISTS gold_staging.kpi_global (LIKE gold.kpi_global);
CREATE TABLE IF NOT EXISTS gold_staging.activite_mensuelle (LIKE gold.activite_mensuelle);
CREATE TABLE IF NOT EXISTS gold_staging.trajet_mensuel (LIKE gold.trajet_mensuel);

GRANT USAGE ON SCHEMA gold_staging TO spark_etl;
GRANT SELECT, INSERT, DELETE, TRUNCATE ON ALL TABLES IN SCHEMA gold_staging TO spark_etl;
