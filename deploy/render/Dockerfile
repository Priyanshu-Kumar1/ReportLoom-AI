# ReportLoom AI demo on Render (free web service): Django API + the exported website in one small container.
# The language model is a hosted API called server-side (AI_API_KEY lives only in Render's environment).

# ---- 1. build the Next.js site (static export) ----
FROM node:20-slim AS site
WORKDIR /site
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build            # next.config: output 'export'  ->  /site/out

# ---- 2. runtime ----
FROM python:3.11-slim
RUN useradd -m -u 1000 user && mkdir -p /app/data && chown -R user:user /app
WORKDIR /app
COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt
COPY backend/ /app/backend/
COPY --from=site /site/out /app/site
COPY start.sh /app/start.sh
RUN chmod +x /app/start.sh && chown -R user:user /app

USER user
ENV DJANGO_DEBUG=0 \
    SITE_DIR=/app/site \
    USE_SQLITE=1 \
    SQLITE_PATH=/app/data/db.sqlite3 \
    COOKIE_DOMAIN="" \
    AI_CACHE_DIR=/app/data/cache \
    AI_FAST_TIMEOUT=90 \
    AI_MAX_PARALLEL_SECTIONS=2 \
    AI_MIN_FREE_RAM_MB=40 \
    AI_MIN_FREE_DISK_GB=0.2
CMD ["/app/start.sh"]
