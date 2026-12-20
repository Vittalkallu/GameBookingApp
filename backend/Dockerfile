# CourtBook API image. Build context: backend/.
# Runs as any UID with group 0 (OpenShift's restricted SCC), listens on 8000.

FROM ghcr.io/astral-sh/uv:0.13.17 AS uv

FROM mirror.gcr.io/library/python:3.13-slim-trixie AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app/backend
# Dependencies first so code changes don't reinstall them.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY alembic.ini ./
COPY migrations ./migrations
COPY app ./app

FROM mirror.gcr.io/library/python:3.13-slim-trixie
ENV PATH=/app/backend/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    APP_ENV=prod \
    LOG_DIR=/tmp/courtbook-logs \
    STORAGE_DIR=/data/media \
    FORWARDED_ALLOW_IPS=127.0.0.1
# Layout mirrors the repo (settings resolve paths from /app). Writable dirs belong to group 0
# so an arbitrary UID can use them.
COPY --from=build /app /app
RUN mkdir -p /data/media \
    && chgrp -R 0 /data && chmod -R g=u /data
WORKDIR /app/backend
USER 1001:0
EXPOSE 8000
# One process: the rate limiter and scheduled jobs live in memory. --proxy-headers trusts
# X-Forwarded-* only from FORWARDED_ALLOW_IPS (the web container's nginx sets them).
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --no-access-log --proxy-headers --forwarded-allow-ips \"$FORWARDED_ALLOW_IPS\""]
