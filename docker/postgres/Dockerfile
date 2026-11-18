# PostgreSQL 16 + scripts d'initialisation (premier démarrage du volume : rôles, bases, schémas).
# Les migrations idempotentes (évolutions d'une base existante) sont appliquées
# par le conteneur sportdata-init (image app).
# Modifier un script puis : docker compose build postgres
FROM postgres:16

COPY docker/postgres/init/ /docker-entrypoint-initdb.d/
RUN chmod +x /docker-entrypoint-initdb.d/*.sh
