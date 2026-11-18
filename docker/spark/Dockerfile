# Spark 3.5 + Delta Lake + connecteurs Kafka (Redpanda), S3 (MinIO) et JDBC (PostgreSQL)
# + orchestrateur Python du cycle gold (étape -> test) et contrôles Soda
#   (PostgreSQL pour gold, DataFrame Spark pour la couche silver ; plugins Soda
#   installés sans dépendances pour réutiliser le pyspark de l'image).
#
# Le code est COPIÉ dans l'image (aucun montage) : modifier un job puis
#   docker compose build spark   (les tests Spark s'exécutent pendant le build)
FROM apache/spark:3.5.7-python3 AS runtime

USER root
ARG MAVEN=https://repo1.maven.org/maven2
RUN set -eux; cd /opt/spark/jars; \
    for jar in \
      io/delta/delta-spark_2.12/3.3.2/delta-spark_2.12-3.3.2.jar \
      io/delta/delta-storage/3.3.2/delta-storage-3.3.2.jar \
      org/apache/spark/spark-sql-kafka-0-10_2.12/3.5.7/spark-sql-kafka-0-10_2.12-3.5.7.jar \
      org/apache/spark/spark-token-provider-kafka-0-10_2.12/3.5.7/spark-token-provider-kafka-0-10_2.12-3.5.7.jar \
      org/apache/kafka/kafka-clients/3.4.1/kafka-clients-3.4.1.jar \
      org/apache/commons/commons-pool2/2.11.1/commons-pool2-2.11.1.jar \
      org/apache/hadoop/hadoop-aws/3.3.4/hadoop-aws-3.3.4.jar \
      com/amazonaws/aws-java-sdk-bundle/1.12.262/aws-java-sdk-bundle-1.12.262.jar \
      org/postgresql/postgresql/42.7.4/postgresql-42.7.4.jar ; do \
        curl -fsSL -O "$MAVEN/$jar"; \
    done

COPY docker/spark/requirements.txt /tmp/requirements.txt
RUN pip3 install --no-cache-dir -r /tmp/requirements.txt \
 && pip3 install --no-cache-dir --no-deps delta-spark==3.3.2 \
 && pip3 install --no-cache-dir --no-deps soda-core-spark==3.5.6 soda-core-spark-df==3.5.6

ENV PYTHONPATH=/opt/spark/python:/opt/spark/python/lib/py4j-0.10.9.7-src.zip:/opt/sportdata:/opt/sportdata/src \
    PYSPARK_PYTHON=python3 \
    PYTHONDONTWRITEBYTECODE=1 \
    SPORTDATA_HOME=/opt/sportdata \
    TZ=Europe/Paris

COPY docker/spark/conf/ /opt/spark/conf/
COPY docker/spark/run.sh /opt/sportdata/run.sh
# Code partagé avec l'image app (monitoring, orchestration étape -> test, Soda) + règles Soda
COPY src/sportdata/ /opt/sportdata/src/sportdata/
COPY quality/ /opt/sportdata/quality/
COPY spark_jobs/ /opt/sportdata/spark_jobs/
RUN mkdir -p /opt/sportdata/checkpoints \
 && chmod +x /opt/sportdata/run.sh && chown -R spark:spark /opt/sportdata

USER spark
WORKDIR /opt/sportdata

# ---------------------------------------------------------------------------
# Tests Spark exécutés à chaque build (calcul gold, contrôles, orchestrateur, MERGE silver)
FROM runtime AS tests
COPY tests/spark/ /opt/sportdata/tests/spark/
RUN SPARK_LOCAL_IP=127.0.0.1 python3 -m pytest -q tests/spark -p no:cacheprovider && touch /tmp/tests_spark_ok

# Image finale = image testée
FROM runtime
COPY --from=tests /tmp/tests_spark_ok /tmp/tests_spark_ok
ENTRYPOINT ["/opt/sportdata/run.sh"]
