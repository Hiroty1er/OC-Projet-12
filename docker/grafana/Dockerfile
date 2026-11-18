# Grafana + configuration provisionnée (source PostgreSQL, alertes, tableaux de bord).
# Modifier une règle ou un tableau de bord puis : docker compose build grafana && docker compose up -d grafana
FROM grafana/grafana:12.2.1

COPY docker/grafana/provisioning/ /etc/grafana/provisioning/
COPY docker/grafana/dashboards/ /etc/grafana/dashboards
