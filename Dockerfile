# Multi-stage production Dockerfile for Threadkeep
# Single deployable image with independent commands:
#   threadkeep-api | threadkeep-worker | threadkeep-relay | threadkeep

FROM python:3.13.5-slim-bookworm AS builder

COPY --from=ghcr.io/astral-sh/uv:0.13.7 /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=0

WORKDIR /app

# Copy lockfile and workspace manifests first for layer caching
COPY pyproject.toml uv.lock .python-version README.md ./
COPY packages/core/pyproject.toml packages/core/pyproject.toml
COPY packages/runtime/pyproject.toml packages/runtime/pyproject.toml
COPY packages/adapters/pyproject.toml packages/adapters/pyproject.toml
COPY apps/api/pyproject.toml apps/api/pyproject.toml
COPY apps/worker/pyproject.toml apps/worker/pyproject.toml
COPY apps/relay/pyproject.toml apps/relay/pyproject.toml
COPY apps/cli/pyproject.toml apps/cli/pyproject.toml

# Install locked production dependencies only (no dev/test/eval/docs groups)
RUN uv sync --locked --no-dev --no-install-workspace --all-packages

# Copy source trees and install workspace packages non-editably
COPY packages ./packages
COPY apps ./apps
COPY prompts ./prompts
COPY migrations ./migrations
COPY alembic.ini ./alembic.ini

RUN uv sync --locked --no-dev --no-editable --all-packages

FROM python:3.13.5-slim-bookworm AS runtime

# Support arbitrary non-root UIDs (Kubernetes restricted & OpenShift compatible)
RUN groupadd -g 10001 threadkeep \
    && useradd -u 10001 -g 10001 -M -s /usr/sbin/nologin threadkeep \
    && mkdir -p /app /tmp/threadkeep-artifacts \
    && chown -R 10001:0 /app /tmp/threadkeep-artifacts \
    && chmod -R g=u /app /tmp/threadkeep-artifacts

WORKDIR /app

COPY --from=builder --chown=10001:0 /app/.venv /app/.venv
COPY --from=builder --chown=10001:0 /app/prompts /app/prompts
COPY --from=builder --chown=10001:0 /app/migrations /app/migrations
COPY --from=builder --chown=10001:0 /app/alembic.ini /app/alembic.ini

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    THREADKEEP_ARTIFACT_DIR="/tmp/threadkeep-artifacts"

USER 10001:0

EXPOSE 8000 9091
CMD ["threadkeep-api"]
