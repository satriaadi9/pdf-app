# syntax=docker/dockerfile:1.7
FROM python:3.13-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH=/opt/venv/bin:$PATH \
    HOME=/tmp \
    XDG_CACHE_HOME=/tmp/.cache
COPY --from=ghcr.io/astral-sh/uv:0.14 /uv /usr/local/bin/uv
RUN apt-get update && apt-get install -y --no-install-recommends libmagic1t64 \
    && rm -rf /var/lib/apt/lists/*
RUN groupadd -g 10001 app && useradd -u 10001 -g app -M -d /tmp -s /usr/sbin/nologin app \
    && mkdir -p /data/jobs && chown app:app /data/jobs
WORKDIR /srv

FROM base AS web
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    uv sync --locked --no-dev
COPY alembic.ini ./
COPY migrations ./migrations
COPY app ./app
USER app
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", \
     "--proxy-headers", "--no-server-header"]
# Proxies whose X-Forwarded-For uvicorn believes (read right to left). Override in compose/.env.
ENV FORWARDED_ALLOW_IPS=127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16

FROM base AS worker-base
RUN apt-get update && apt-get install -y --no-install-recommends \
        ghostscript qpdf pngquant unpaper \
        libvips42t64 libheif1 libheif-plugin-libde265 libheif-plugin-aomdec libheif-plugin-aomenc \
        tesseract-ocr tesseract-ocr-eng tesseract-ocr-ind \
    && rm -rf /var/lib/apt/lists/*

FROM worker-base AS worker
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    uv sync --locked --no-dev --group worker
COPY app ./app
USER app
CMD ["arq", "app.worker.FastWorker"]

FROM worker-base AS dev
# HEVC encoder only for generating HEIC test samples; production workers just decode
RUN apt-get update && apt-get install -y --no-install-recommends libheif-plugin-x265 \
    && rm -rf /var/lib/apt/lists/*
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    uv sync --locked --group worker --group dev
USER app
