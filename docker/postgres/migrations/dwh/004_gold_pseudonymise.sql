-- =============================================================================
-- dwh 004 : couche gold pseudonymisée (idempotente, rejouable)
--   RGPD (minimisation) : en aval de la base source, les salariés ne sont identifiés
--   que par id_salarie. Le nom et le prénom restent dans sport_source.rh (source RH)
--   et ne sont plus copiés ni dans le lakehouse, ni dans dwh.gold, ni dans Metabase.
-- =============================================================================
ALTER TABLE gold.avantage_salarie DROP COLUMN IF EXISTS nom, DROP COLUMN IF EXISTS prenom;
ALTER TABLE gold.trajet_mensuel DROP COLUMN IF EXISTS nom, DROP COLUMN IF EXISTS prenom;
ALTER TABLE gold_staging.avantage_salarie DROP COLUMN IF EXISTS nom, DROP COLUMN IF EXISTS prenom;
ALTER TABLE gold_staging.trajet_mensuel DROP COLUMN IF EXISTS nom, DROP COLUMN IF EXISTS prenom;
