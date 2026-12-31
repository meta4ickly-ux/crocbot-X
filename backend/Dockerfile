# NOTE ("our code" Phase 1, Dec 2026): python:3.12-slim stays on
# Docker Hub — no verified GHCR equivalent exists for the official
# Python image. Mirror it to a self-hosted registry / GHCR org
# namespace before switching; do not invent a ghcr.io path.
# Pinned by digest (M-16): resolved Dec 9, 2026 from Docker Hub.
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    CROCBOT_ENV=prod CROCBOT_ALLOW_INSECURE_DEV_AUTH=false

RUN apt-get update && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/app ./app
COPY web /web

# Non-root, data volume for SQLite + run logs.
RUN useradd -m crocbot && mkdir -p /app/data && chown -R crocbot:crocbot /app
USER crocbot

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
    CMD curl -fsS http://127.0.0.1:8000/health || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2", "--no-reload", "--forwarded-allow-ips", "127.0.0.1"]
