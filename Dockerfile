FROM python:3.12-slim-bookworm

RUN apt-get update \
    && apt-get install -y --no-install-recommends libreoffice-calc fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 converter \
    && install -d -m 0700 -o converter -g converter /app/instance /app/instance/presets

WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app/ app/
RUN chmod -R a+rX /app/app

USER converter
EXPOSE 8000
# Один процесс разделяет лимит конвертаций между потоками обработки запросов.
CMD ["gunicorn", "--bind=0.0.0.0:8000", "--workers=1", "--threads=4", "--timeout=150", "app:create_app()"]
