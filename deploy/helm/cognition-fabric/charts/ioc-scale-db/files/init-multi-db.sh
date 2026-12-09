#!/bin/bash

# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

set -e

# Runs inside the ioc-scale-db container on first init (empty PGDATA).
# Idempotent: the ensure-databases Job can race the official entrypoint's
# temporary server and create these databases first.
ensure_db() {
  db_name="$1"
  if psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc \
    "SELECT 1 FROM pg_database WHERE datname='${db_name}'" | grep -q 1; then
    echo "Database '${db_name}' already exists"
  else
    echo "Creating database '${db_name}'"
    psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "CREATE DATABASE ${db_name}"
  fi
}

ensure_db cfn_mgmt
ensure_db cognition_store
ensure_db cfn_audit

echo "Databases 'cfn_mgmt', 'cognition_store' and 'cfn_audit' ready"
