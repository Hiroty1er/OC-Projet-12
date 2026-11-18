-- =============================================================================
-- sport_source 002 (idempotente, rejouée à chaque démarrage)
--   1. Activités Strava publiées directement dans Redpanda (topic strava.activites) :
--      fin du CDC Debezium -> suppression de la publication, du slot de réplication
--      (sinon PostgreSQL conserverait le WAL indéfiniment), de la fonction de
--      comptage et de la table sport.activite (données simulées, régénérées dans
--      Redpanda). Les notifications Slack déjà envoyées sont conservées.
--   2. Synchronisation nocturne des fichiers RH : historique des versions en
--      ajout seul (rh.salarie_historique) et suivi des salariés absents du fichier.
--   3. Règle des 50 % de jours ouvrés avec trajet sportif (paramètre).
--   4. Consentements Strava (mode API réelle, jetons OAuth par salarié).
-- =============================================================================

-- 1. ------------------------------------------------------------- fin du CDC
DROP PUBLICATION IF EXISTS dbz_publication;
SELECT pg_drop_replication_slot(slot_name) FROM pg_replication_slots
 WHERE slot_name = 'dbz_sport_activite' AND NOT active;
DROP FUNCTION IF EXISTS sport.nb_activites();

ALTER TABLE sport.notification_slack DROP CONSTRAINT IF EXISTS notification_slack_id_activite_fkey;
ALTER TABLE sport.notification_slack ALTER COLUMN id_activite TYPE TEXT USING id_activite::text;
DROP TABLE IF EXISTS sport.activite;

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'debezium') THEN
    REVOKE ALL ON SCHEMA sport FROM debezium;
    REVOKE CONNECT ON DATABASE sport_source FROM debezium;
    ALTER ROLE debezium NOLOGIN NOREPLICATION;
  END IF;
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'spark_etl') THEN
    REVOKE ALL ON SCHEMA sport FROM spark_etl;
  END IF;
END $$;

-- 2. ------------------------------------------- synchronisation RH (append-only)
ALTER TABLE rh.salarie ADD COLUMN IF NOT EXISTS present_dans_fichier BOOLEAN NOT NULL DEFAULT true;
ALTER TABLE rh.salarie ADD COLUMN IF NOT EXISTS vu_le TIMESTAMPTZ NOT NULL DEFAULT now();

CREATE TABLE IF NOT EXISTS rh.salarie_historique (
    id_version         BIGSERIAL PRIMARY KEY,
    id_salarie         INTEGER NOT NULL REFERENCES rh.salarie,
    nom                TEXT NOT NULL,
    prenom             TEXT NOT NULL,
    date_naissance     DATE NOT NULL,
    date_embauche      DATE NOT NULL,
    salaire_brut       INTEGER NOT NULL,
    nb_jours_cp        SMALLINT NOT NULL,
    adresse_domicile   TEXT NOT NULL,
    business_unit      TEXT NOT NULL,
    type_contrat       TEXT NOT NULL,
    moyen_deplacement  TEXT NOT NULL,
    sport_declare      TEXT,
    empreinte          TEXT NOT NULL,          -- sha256 des valeurs métier
    charge_le          TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS salarie_historique_id_salarie_idx ON rh.salarie_historique (id_salarie, id_version DESC);

-- ajout seul : le pipeline peut insérer et lire, jamais modifier ni supprimer une version
GRANT SELECT, INSERT ON rh.salarie_historique TO app_writer;
REVOKE UPDATE, DELETE, TRUNCATE ON rh.salarie_historique FROM app_writer;
GRANT USAGE, SELECT ON SEQUENCE rh.salarie_historique_id_version_seq TO app_writer;

-- 3. ----------------------------------------------------------------- paramètre
INSERT INTO param.parametre (cle, date_effet, valeur, description) VALUES
 ('taux_min_jours_trajet', '2025-01-01', '0.5',
  'Prime : part minimale des jours ouvrés du mois avec un trajet sportif enregistré (Strava)')
ON CONFLICT DO NOTHING;

-- 4. -------------------------------------------------- consentements Strava (API)
CREATE TABLE IF NOT EXISTS sport.strava_consentement (
    id_salarie            INTEGER PRIMARY KEY REFERENCES rh.salarie,
    athlete_id            BIGINT NOT NULL UNIQUE,
    refresh_token         TEXT NOT NULL,           -- secret : jamais journalisé ni exporté
    scope                 TEXT NOT NULL,
    consenti_le           TIMESTAMPTZ NOT NULL DEFAULT now(),
    revoque_le            TIMESTAMPTZ,
    derniere_activite_le  TIMESTAMPTZ               -- filigrane du collecteur (paramètre after)
);
GRANT SELECT, INSERT, UPDATE ON sport.strava_consentement TO app_writer;
