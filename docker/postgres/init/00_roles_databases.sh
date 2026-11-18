#!/usr/bin/env bash
# Création des rôles (moindre privilège) et des bases. Exécuté une seule fois
# par l'image postgres lors de l'initialisation du volume.
set -euo pipefail

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres <<-SQL
  -- Rôles applicatifs : un rôle par usage, aucun super-utilisateur.
  CREATE ROLE app_writer     LOGIN PASSWORD '${APP_WRITER_PASSWORD}';
  CREATE ROLE spark_etl      LOGIN PASSWORD '${SPARK_ETL_PASSWORD}';
  CREATE ROLE bi_reader      LOGIN PASSWORD '${BI_READER_PASSWORD}';
  CREATE ROLE grafana_reader LOGIN PASSWORD '${GRAFANA_READER_PASSWORD}';
  CREATE ROLE metabase_app   LOGIN PASSWORD '${METABASE_APP_PASSWORD}';

  CREATE DATABASE sport_source;  -- système opérationnel (RH, paramètres, notifications)
  CREATE DATABASE dwh;           -- entrepôt : couche gold + monitoring
  CREATE DATABASE metabase OWNER metabase_app;  -- base applicative Metabase

  REVOKE ALL ON DATABASE sport_source, dwh, metabase FROM PUBLIC;
  GRANT CONNECT ON DATABASE sport_source TO app_writer, spark_etl;
  GRANT CONNECT ON DATABASE dwh TO app_writer, spark_etl, bi_reader, grafana_reader;
  GRANT CONNECT ON DATABASE metabase TO metabase_app;
SQL

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname sport_source -f /docker-entrypoint-initdb.d/sql/sport_source.sql
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname dwh -f /docker-entrypoint-initdb.d/sql/dwh.sql
