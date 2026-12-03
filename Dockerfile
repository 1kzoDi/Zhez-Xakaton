# Multi-stage Dockerfile for Yellow Line Guard (FastAPI + SQLite + React SPA on port 8000)
# NOTE: GPU execution inside Docker has NOT been tested on the development host;
# the container runs with verified CPU fallback (CPUExecutionProvider) by default.

# --- Stage 1: Build Production React SPA ---
FROM node:22-alpine AS frontend-builder
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# --- Stage 2: Python Runtime + FastAPI + AI Inference ---
FROM python:3.13-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    YLG_DATABASE_PATH=/app/data/ylg.sqlite3 \
    YLG_EVIDENCE_DIR=/app/data/evidence_store \
    YLG_MODELS_DIR=/app/models \
    YLG_FRONTEND_DIST_DIR=/app/frontend/dist \
    YLG_DISPLAY_TIMEZONE=Asia/Almaty

RUN apt-get update && apt-get install -y --no-install-recommends \
        ffmpeg \
        libgl1 \
        libglib2.0-0 \
        curl \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 ylg \
    && useradd --uid 10001 --gid ylg --create-home --shell /usr/sbin/nologin ylg

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY src/ ./src/
COPY scripts/ ./scripts/
COPY --from=frontend-builder /build/frontend/dist ./frontend/dist

RUN mkdir -p /app/data/evidence_store /app/models \
    && chown -R ylg:ylg /app/data /app/models \
    && chmod 0700 /app/data /app/data/evidence_store

USER ylg
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/api/v1/health || exit 1

CMD ["python", "-m", "uvicorn", "backend.app:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
