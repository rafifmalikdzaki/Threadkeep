# Multi-stage production Dockerfile for Threadkeep
# Single deployable image with independent commands:
#   threadkeep-api | threadkeep-worker | threadkeep-relay | threadkeep

# Use the same digest in both stages. The local interpreter remains in .python-version.
ARG PYTHON_IMAGE=python:3.13.18-slim-bookworm@sha256:e7eb637a371cde6969075753238611dfda78dc9eeea4b5790708ebf4f1addee7
FROM ${PYTHON_IMAGE} AS builder

COPY --from=ghcr.io/astral-sh/uv:0.13.7@sha256:96f40d3904aad8d0bd010539001d36c8e2188b981e1334471a90c4a1d93bb490 /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=0 \
    UV_PYTHON=/usr/local/bin/python

WORKDIR /app

# Copy lockfile and workspace manifests first for layer caching
COPY pyproject.toml uv.lock README.md ./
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

FROM ${PYTHON_IMAGE} AS runtime

# uv builds the complete application environment in the builder. Keep the
# runtime free of the base image installer, its bundled wheel and vendored code.
RUN rm -rf /usr/local/lib/python3.13/ensurepip \
    /usr/local/lib/python3.13/site-packages/pip \
    /usr/local/lib/python3.13/site-packages/pip-*.dist-info \
    /usr/local/bin/pip /usr/local/bin/pip3 /usr/local/bin/pip3.13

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
