-- =============================================================================
-- sport_source 003 (idempotente, rejouée à chaque démarrage)
--   Saisie manuelle RH des activités et trajets (data/raw/saisie_activites_rh.xlsx),
--   en attendant Strava : état de la dernière publication de chaque ligne dans
--   Redpanda (topic strava.activites), pour ne publier que les différences
--   (ligne nouvelle -> c, modifiée -> u, supprimée du fichier -> d).
--   Aucune donnée d'activité n'est stockée ici : seulement l'empreinte de la ligne.
-- =============================================================================
CREATE TABLE IF NOT EXISTS sport.saisie_activite (
    n_saisie     INTEGER PRIMARY KEY CHECK (n_saisie > 0),   -- « N° saisie » du fichier
    id_activite  TEXT NOT NULL UNIQUE,                       -- identifiant de l'événement (uuid5)
    id_salarie   INTEGER NOT NULL REFERENCES rh.salarie,
    empreinte    TEXT NOT NULL,                              -- sha256 du contenu publié
    publie_le    TIMESTAMPTZ NOT NULL DEFAULT now(),
    annule_le    TIMESTAMPTZ                                 -- ligne supprimée du fichier (op d publiée)
);
GRANT SELECT, INSERT, UPDATE ON sport.saisie_activite TO app_writer;
