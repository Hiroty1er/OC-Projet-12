-- =============================================================================
-- Base opérationnelle "sport_source" (= "Data System" de l'architecture)
-- Implémentation physique du MCD (docs/mcd.drawio)
-- =============================================================================
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
ALTER DATABASE sport_source SET idle_in_transaction_session_timeout = '60s';

CREATE SCHEMA ref;    -- référentiels (BU, contrats, moyens de déplacement, sports)
CREATE SCHEMA rh;     -- données RH sensibles
CREATE SCHEMA sport;  -- notifications Slack + consentements Strava (les activités sont dans Redpanda)
CREATE SCHEMA param;  -- paramètres métier versionnés

-- ----------------------------------------------------------------- Référentiels
CREATE TABLE ref.business_unit (
    id_bu    SMALLSERIAL PRIMARY KEY,
    libelle  TEXT NOT NULL UNIQUE
);

CREATE TABLE ref.type_contrat (
    id_contrat SMALLSERIAL PRIMARY KEY,
    libelle    TEXT NOT NULL UNIQUE
);

CREATE TABLE ref.moyen_deplacement (
    id_moyen            SMALLSERIAL PRIMARY KEY,
    libelle             TEXT NOT NULL UNIQUE,
    est_sportif         BOOLEAN NOT NULL,
    -- 'marche' | 'velo' : catégorie utilisée pour le seuil de distance (paramètre)
    categorie_distance  TEXT CHECK (categorie_distance IN ('marche', 'velo'))
);

CREATE TABLE ref.sport (
    id_sport       SMALLSERIAL PRIMARY KEY,
    libelle        TEXT NOT NULL UNIQUE,
    avec_distance  BOOLEAN NOT NULL
);

-- ------------------------------------------------------------------------ RH
CREATE TABLE rh.salarie (
    id_salarie        INTEGER PRIMARY KEY,
    nom               TEXT NOT NULL,
    prenom            TEXT NOT NULL,
    date_naissance    DATE NOT NULL,
    date_embauche     DATE NOT NULL,
    salaire_brut      INTEGER NOT NULL CHECK (salaire_brut > 0),
    nb_jours_cp       SMALLINT NOT NULL CHECK (nb_jours_cp >= 0),
    adresse_domicile  TEXT NOT NULL,
    id_bu             SMALLINT NOT NULL REFERENCES ref.business_unit,
    id_contrat        SMALLINT NOT NULL REFERENCES ref.type_contrat,
    id_moyen          SMALLINT NOT NULL REFERENCES ref.moyen_deplacement,
    id_sport_declare  SMALLINT REFERENCES ref.sport,
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- synchronisation nocturne : un salarié absent du fichier RH est conservé et signalé
    present_dans_fichier BOOLEAN NOT NULL DEFAULT true,
    vu_le             TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (date_embauche > date_naissance)
);

-- Historique des versions (ajout seul) : une ligne par changement de contenu
CREATE TABLE rh.salarie_historique (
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
CREATE INDEX salarie_historique_id_salarie_idx ON rh.salarie_historique (id_salarie, id_version DESC);

CREATE TABLE rh.validation_trajet (
    id_validation      BIGSERIAL PRIMARY KEY,
    id_salarie         INTEGER NOT NULL REFERENCES rh.salarie ON DELETE CASCADE,
    adresse_source     TEXT,
    adresse_geocodee   TEXT,
    score_geocodage    DOUBLE PRECISION,
    distance_km        DOUBLE PRECISION CHECK (distance_km >= 0),
    duree_s            INTEGER CHECK (duree_s >= 0),
    provider           TEXT NOT NULL,
    seuil_km           DOUBLE PRECISION,
    statut             TEXT NOT NULL CHECK (statut IN ('conforme', 'anomalie', 'non_concerne', 'erreur')),
    date_calcul        TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ON rh.validation_trajet (id_salarie, date_calcul DESC);

-- -------------------------------------------------------------------- Sport
-- Les activités Strava (simulation, « live » ou API) sont publiées directement dans
-- Redpanda (topic strava.activites), puis historisées dans Delta Lake (bronze / silver).
CREATE TABLE sport.notification_slack (
    id_notification  BIGSERIAL PRIMARY KEY,
    id_activite      TEXT NOT NULL UNIQUE,      -- identifiant de l'événement Strava
    message          TEXT NOT NULL,
    date_envoi       TIMESTAMPTZ NOT NULL DEFAULT now(),
    statut           TEXT NOT NULL CHECK (statut IN ('envoye', 'dry_run', 'erreur'))
);

-- Mode API Strava réelle : consentement OAuth de chaque salarié (jeton de rafraîchissement)
CREATE TABLE sport.strava_consentement (
    id_salarie            INTEGER PRIMARY KEY REFERENCES rh.salarie,
    athlete_id            BIGINT NOT NULL UNIQUE,
    refresh_token         TEXT NOT NULL,           -- secret : jamais journalisé ni exporté
    scope                 TEXT NOT NULL,
    consenti_le           TIMESTAMPTZ NOT NULL DEFAULT now(),
    revoque_le            TIMESTAMPTZ,
    derniere_activite_le  TIMESTAMPTZ               -- filigrane du collecteur (paramètre after)
);

-- --------------------------------------------------------------- Paramètres
CREATE TABLE param.parametre (
    cle          TEXT NOT NULL,
    date_effet   DATE NOT NULL,
    valeur       TEXT NOT NULL,
    description  TEXT,
    PRIMARY KEY (cle, date_effet)
);

-- Valeur en vigueur pour chaque paramètre
CREATE VIEW param.parametre_courant AS
SELECT DISTINCT ON (cle) cle, valeur, date_effet, description
FROM param.parametre
WHERE date_effet <= current_date
ORDER BY cle, date_effet DESC;

INSERT INTO param.parametre (cle, date_effet, valeur, description) VALUES
 ('taux_prime',              '2025-01-01', '0.05', 'Prime sportive : part du salaire brut annuel'),
 ('nb_jours_bien_etre',      '2025-01-01', '5',    'Jours bien-être accordés'),
 ('min_activites_bien_etre', '2025-01-01', '15',   'Nombre minimal d''activités sur 12 mois glissants'),
 ('max_km_marche',           '2025-01-01', '15',   'Distance max domicile-travail pour Marche/running (km)'),
 ('max_km_velo',             '2025-01-01', '25',   'Distance max domicile-travail pour Vélo/Trottinette/Autres (km)'),
 ('jours_ouvres_annuels',    '2025-01-01', '218',  'Jours ouvrés par an (coût d''une journée = salaire / jours)'),
 ('exclure_anomalies_prime', '2025-01-01', 'true', 'Exclure de la prime les déclarations incohérentes'),
 ('adresse_entreprise',      '2025-01-01', '1362 Av. des Platanes, 34970 Lattes', 'Adresse du siège'),
 ('taux_min_jours_trajet',   '2025-01-01', '0.5',  'Prime : part minimale des jours ouvrés du mois avec un trajet sportif enregistré (Strava)');

-- ----------------------------------------------------------------- Sécurité
GRANT USAGE ON SCHEMA ref, rh, sport, param TO app_writer;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA ref, rh, sport, param TO app_writer;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA ref, rh, sport TO app_writer;

-- Historique RH en ajout seul : ni modification ni suppression d'une version
REVOKE UPDATE, DELETE, TRUNCATE ON rh.salarie_historique FROM app_writer;

-- Spark : lecture des paramètres uniquement (le reste passe par MinIO / Redpanda)
GRANT USAGE ON SCHEMA param TO spark_etl;
GRANT SELECT ON ALL TABLES IN SCHEMA param TO spark_etl;
