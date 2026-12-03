# Simple single-stage image: a multi-stage build adds nothing for a pure-Python app.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DB_PATH=/data/jobs.db

WORKDIR /app

# Dependencies first so this layer is cached until requirements.txt changes
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Non-root user; /data holds the SQLite database (mount a volume to keep users and applications)
RUN useradd --create-home appuser && mkdir /data && chown -R appuser /app /data
USER appuser

VOLUME /data
EXPOSE 8000

# Gunicorn serves the app and static files directly (no Nginx).
# --preload creates and seeds the database once, before workers start.
CMD ["gunicorn", "--preload", "--bind", "0.0.0.0:8000", "--workers", "2", "--access-logfile", "-", "app:app"]
