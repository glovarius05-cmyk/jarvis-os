# Stage 1: Build React + TypeScript + Tailwind dashboard
FROM node:22-slim AS frontend-builder
WORKDIR /build/dashboard
COPY dashboard/package*.json ./
RUN npm ci
COPY dashboard/ ./
RUN npm run build

# Stage 2: Hardened non-root Python runtime
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    JARVIS_HOST=0.0.0.0 \
    JARVIS_PORT=7777 \
    JARVIS_STATE_DIR=/data/state \
    JARVIS_BRAINS_DIR=/brains \
    JARVIS_ENV=production

RUN apt-get update \
    && apt-get upgrade -y \
    && apt-get install -y --no-install-recommends git curl fonts-dejavu-core tesseract-ocr tesseract-ocr-eng \
        tesseract-ocr-rus tesseract-ocr-bel tesseract-ocr-pol \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 jarvis \
    && useradd --uid 10001 --gid 10001 --create-home --shell /usr/sbin/nologin jarvis

WORKDIR /app
COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt

COPY backend/ ./backend/
COPY prompts/ ./prompts/
COPY system/ ./system/
COPY cli/ ./cli/
COPY --from=frontend-builder /build/dashboard/dist ./dashboard/dist

RUN mkdir -p /data/state /brains \
    && chown -R jarvis:jarvis /app /data/state /brains \
    && chmod 750 /data/state /brains

USER jarvis
VOLUME ["/data/state", "/brains"]
EXPOSE 7777

STOPSIGNAL SIGTERM

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -fsS http://127.0.0.1:7777/health || exit 1

CMD ["uvicorn", "app.main:app", "--app-dir", "backend", "--host", "0.0.0.0", "--port", "7777", "--workers", "1", "--timeout-graceful-shutdown", "25"]
