# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

# Build stage
FROM python:3.11-slim AS builder

COPY --from=ghcr.io/astral-sh/uv:0.13.7 /uv /usr/local/bin/uv

# Install build dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    git \
    && rm -rf /var/lib/apt/lists/*

# Create build user and workspace
RUN useradd -u 1001 app && mkdir /home/app
WORKDIR /home/app

# Copy dependency files
COPY cf-mgmt/pyproject.toml cf-mgmt/uv.lock cf-mgmt/.python-version ./

# Install locked runtime dependencies; source is copied into the runtime stage.
RUN uv sync --locked --no-dev --no-install-project --no-python-downloads --compile-bytecode

# Runtime stage
FROM python:3.11-slim AS runtime

# Link this container image to the GitHub repository
LABEL org.opencontainers.image.source=https://github.com/ioc-project/cognition-fabric

# Install only runtime dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    postgresql-client \
    libatomic1 \
    && rm -rf /var/lib/apt/lists/*

# Create app user and directory
RUN useradd -u 1001 app \
    && mkdir /home/app \
    && chown -R app:app /home/app

WORKDIR /home/app

# Keep the venv at the same path so its interpreter and entry points stay valid.
COPY --from=builder /home/app/.venv /home/app/.venv

# Copy application source, scripts, and Alembic migrations
COPY --chown=app:app cf-mgmt/src/ ./src/
COPY --chown=app:app cf-mgmt/scripts/ ./scripts/
COPY --chown=app:app cf-mgmt/alembic/ ./alembic/
COPY --chown=app:app cf-mgmt/alembic.ini ./
COPY --chown=app:app cf-mgmt/pyproject.toml ./
COPY --chown=app:app cf-mgmt/docker-entrypoint.sh ./

# Make entrypoint executable
RUN chmod +x docker-entrypoint.sh

# Switch to app user
USER app

# Set environment variables
ENV PYTHONPATH="/home/app/src"
ENV PATH="/home/app/.venv/bin:$PATH"

# Use entrypoint script to run initializations if required, then start server
ENTRYPOINT ["/home/app/docker-entrypoint.sh"]
