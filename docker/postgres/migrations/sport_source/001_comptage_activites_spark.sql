-- =============================================================================
-- sport_source 001 : (historique) fonction sport.nb_activites() utilisée par
-- test_silver pour réconcilier silver avec la table sport.activite.
-- Remplacée par 002 : les activités Strava sont publiées directement dans
-- Redpanda et test_silver se réconcilie avec le journal bronze. Cette migration
-- ne fait plus rien (conservée pour la numérotation) ; 002 supprime la fonction.
-- =============================================================================
SELECT 1;
