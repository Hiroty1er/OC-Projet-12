# Outil : extraits de données à chaque étape du pipeline (lecture seule, sans JVM : Delta lu avec delta-rs).
# Script copié dans l'image : modifier export_data_sample.py puis « docker compose build sample ».
#   docker compose run --rm sample      -> ../data_sample/
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp
COPY docker/sample/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
WORKDIR /work
COPY docker/sample/ /work/
ENTRYPOINT ["python", "export_data_sample.py", "/out"]
