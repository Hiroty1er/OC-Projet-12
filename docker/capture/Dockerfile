# Outil : captures PNG/PDF des tableaux de bord pour les livrables (Playwright + Chromium).
# Script copié dans l'image : modifier capture_dashboards.py puis « docker compose build capture ».
#   docker compose run --rm capture      -> docs/captures/
FROM python:3.12-slim
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
RUN pip install --no-cache-dir playwright==1.55.0 requests==2.32.5 \
 && playwright install --with-deps chromium
WORKDIR /work
COPY docker/capture/capture_dashboards.py /work/capture_dashboards.py
ENTRYPOINT ["python", "capture_dashboards.py", "/out"]
