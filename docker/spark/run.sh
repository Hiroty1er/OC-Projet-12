#!/usr/bin/env bash
# Point d'entrée du conteneur Spark : orchestrateur Python (spark_jobs/pipeline.py)
#   - lance le streaming Redpanda -> bronze -> silver (Spark UI : port 4040) ;
#   - recalcule et contrôle la couche gold dès qu'une source change (Spark UI : port 4041).
# Si le streaming s'arrête, le conteneur s'arrête (et Docker le relance).
set -euo pipefail
cd /opt/sportdata

if [[ "${1:-}" != "" ]]; then exec "$@"; fi   # ex. : run.sh python3 -m pytest tests/spark

exec /opt/spark/bin/spark-submit --master "local[2]" --conf spark.ui.port=4041 spark_jobs/pipeline.py
