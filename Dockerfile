FROM node:24-bookworm-slim AS web
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/index.html frontend/vite.config.js ./
COPY frontend/src ./src
COPY frontend/public ./public
RUN npm run build

FROM ghcr.io/astral-sh/uv:0.11.29 AS uv
FROM python:3.12-slim-bookworm
WORKDIR /app
COPY --from=uv /uv /usr/local/bin/uv
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project --no-cache
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    APP_ENV=production COOKIE_SECURE=1 EVAL_ENABLED=0 AUTO_OUTREACH=0 \
    WEB_CONCURRENCY=1 OLLAMA_MODEL="" DATABASE_URL=sqlite:////data/queue.sqlite
COPY backend/app ./app
COPY --from=web /build/dist ./dist
CMD ["python", "-m", "app.railway"]
