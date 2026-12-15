# AOSE Character Builder — production image.
#
# Two stages: Node builds the Svelte front end into aose/web/static/app, then
# the Python image copies that bundle in. Node is not needed at runtime (server
# rendering is test-only). The editable install keeps PROJECT_ROOT at /app, so
# data/, examples/, templates/ and static/ resolve exactly as they do in a local
# checkout — a non-editable install would drop those non-Python files, since
# pyproject.toml declares no package-data.
#
# WeasyPrint / the "pdf" extra is intentionally NOT installed: server-side PDF
# has never worked and is deferred. /character/{id}/pdf degrades to a clear
# "unavailable" message via aose/web/pdf.py.
FROM node:22-slim AS frontend

WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
# vite writes the browser bundle to ../aose/web/static/app
RUN npm run build:client

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    AOSE_STATE_DIR=/data

WORKDIR /app

COPY . /app
COPY --from=frontend /src/aose/web/static/app /app/aose/web/static/app

RUN pip install --no-cache-dir -e ".[web]" \
    && useradd --create-home --uid 1000 aose \
    && mkdir -p /data \
    && chown -R aose:aose /app /data

USER aose

EXPOSE 8000

# The slim image has no curl; urllib is already there.
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=4).status == 200 else 1)"

# --proxy-headers is required: without it the app sees http behind Caddy and
# gets the request scheme wrong. --forwarded-allow-ips=* is safe because the
# port is published only to 127.0.0.1 on the host, so only the proxy reaches it.
CMD ["uvicorn", "aose.web.app:app", \
     "--host", "0.0.0.0", "--port", "8000", \
     "--proxy-headers", "--forwarded-allow-ips=*"]
