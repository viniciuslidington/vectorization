# syntax=docker/dockerfile:1
FROM node:24-bookworm-slim AS frontend
WORKDIR /build
ENV NEXT_TELEMETRY_DISABLED=1
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/app ./app
COPY frontend/features ./features
COPY frontend/lib ./lib
COPY frontend/next.config.ts frontend/tsconfig.json ./
RUN npm run build

FROM python:3.12-slim-bookworm AS python-build
COPY --from=ghcr.io/astral-sh/uv:0.12.5 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_PYTHON_DOWNLOADS=0
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --all-extras --no-dev --no-install-project
COPY src ./src
RUN uv sync --locked --all-extras --no-dev --no-editable

FROM python:3.12-slim-bookworm
RUN apt-get update \
    && apt-get install -y --no-install-recommends libseccomp2 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY --from=python-build /app/.venv /app/.venv
COPY --from=frontend /build/out /app/frontend/out
USER 10001:10001
ENV PORT=8080
EXPOSE 8080
CMD ["sh", "-c", "exec /app/.venv/bin/uvicorn --factory logo_vectorization.product.api:create_hosted_app --host 0.0.0.0 --port \"$PORT\" --workers 1 --no-proxy-headers --no-access-log --limit-concurrency 32"]
