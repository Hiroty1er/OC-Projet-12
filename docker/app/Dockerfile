# Image Python du pipeline : initialisation sportdata-init (migrations SQL, étapes + tests,
# provisioning Metabase), générateur Strava-like, notifier Slack, contrôles qualité Soda.
#
# Le code est COPIÉ dans l'image (aucun montage) : modifier un script puis
#   docker compose build init   (les tests unitaires s'exécutent pendant le build)
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src HOME=/tmp
WORKDIR /app

# client PostgreSQL de la MÊME version majeure que le serveur (16), depuis le dépôt officiel PGDG :
# un pg_dump plus récent écrit un format que le pg_restore du serveur ne sait pas relire
RUN apt-get update \
 && apt-get install -y --no-install-recommends postgresql-common ca-certificates \
 && /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh -y \
 && apt-get install -y --no-install-recommends postgresql-client-16 \
 && rm -rf /var/lib/apt/lists/*

COPY docker/app/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

COPY src/ /app/src/
COPY quality/ /app/quality/
COPY docker/postgres/migrations/ /app/migrations/
COPY tests/ /app/tests/
COPY pyproject.toml /app/pyproject.toml

RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin sportdata \
 && mkdir -p /app/metabase_export && chown sportdata /app/metabase_export
USER sportdata

# ---------------------------------------------------------------------------
# Tests unitaires exécutés à chaque build : une régression bloque la construction
# de l'image (la configuration docker / Grafana est aussi testée).
FROM runtime AS tests
COPY docker-compose.yml .env.example /app/
COPY docker/ /app/docker/
RUN pytest -q tests/unit && touch /tmp/tests_unitaires_ok

# Image finale = image testée
FROM runtime
COPY --from=tests /tmp/tests_unitaires_ok /tmp/tests_unitaires_ok
