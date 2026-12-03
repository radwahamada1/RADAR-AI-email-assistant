# syntax=docker/dockerfile:1.7
# Build context: repository root (the backend depends on the workspace package ml/).
#   docker build -f backend/Dockerfile -t radar-backend .
# Behind a TLS-intercepting proxy, pass its CA as a build secret (never baked into the image):
#   docker build --secret id=extra_ca,src=/path/to/ca.pem ...

FROM python:3.12-slim AS builder
ARG UV_VERSION=0.11.32
RUN --mount=type=secret,id=extra_ca,required=false \
    if [ -s /run/secrets/extra_ca ]; then export PIP_CERT=/run/secrets/extra_ca; fi; \
    pip install --no-cache-dir --disable-pip-version-check "uv==${UV_VERSION}"
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /src

# Dependency layer: only manifests + lockfile, so code changes don't reinstall dependencies.
COPY pyproject.toml uv.lock ./
COPY backend/pyproject.toml backend/pyproject.toml
COPY ml/pyproject.toml ml/pyproject.toml
COPY ml/src ml/src
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=secret,id=extra_ca,required=false \
    if [ -s /run/secrets/extra_ca ]; then export SSL_CERT_FILE=/run/secrets/extra_ca; fi; \
    uv sync --frozen --no-dev --package radar-backend --no-install-project --no-editable

COPY backend backend
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=secret,id=extra_ca,required=false \
    if [ -s /run/secrets/extra_ca ]; then export SSL_CERT_FILE=/run/secrets/extra_ca; fi; \
    uv sync --frozen --no-dev --package radar-backend --no-editable

FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/opt/venv/bin:$PATH
RUN groupadd --system radar && useradd --system --gid radar --home-dir /app --shell /usr/sbin/nologin radar
COPY --from=builder /opt/venv /opt/venv
WORKDIR /app
COPY --chown=root:root backend/alembic.ini backend/alembic.ini
COPY --chown=root:root backend/migrations backend/migrations
# Classifier artifacts (JSON weights + registry with SHA-256; no pickle). Read-only for the app user.
COPY --chown=root:root ml/artifacts/registry.json ml/artifacts/registry.json
COPY --chown=root:root ml/artifacts/radar-clf-1.0.0-synthetic ml/artifacts/radar-clf-1.0.0-synthetic
ENV RADAR_CLASSIFIER_REGISTRY=/app/ml/artifacts/registry.json
WORKDIR /app/backend
USER radar
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=2).status == 200 else 1)"
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-server-header"]
