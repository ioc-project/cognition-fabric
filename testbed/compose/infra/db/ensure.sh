#!/bin/sh
# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

set -eu
# An explicit empty host lets libpq select its default local Unix socket.
export PGHOST="${POSTGRES_HOST-127.0.0.1}" PGPORT="${POSTGRES_PORT:-5432}"
export PGUSER="$POSTGRES_USER" PGDATABASE="$POSTGRES_DB"
export PGPASSWORD="$POSTGRES_PASSWORD" PGCONNECT_TIMEOUT=3
attempt=0
until response=$(psql -X -v ON_ERROR_STOP=1 -c 'SELECT 1' 2>&1); do
    case "$response" in
        *'password authentication failed'*|*'no password supplied'*)
            echo 'Configured IOC_TESTBED__SCALE_DB_USER / IOC_TESTBED__SCALE_DB_PASSWORD rejected. Run task check for diagnostics. task delete permanently removes retained testbed data.' >&2
            exit 1
            ;;
    esac
    attempt=$((attempt + 1))
    if [ "$attempt" -ge 30 ]; then echo 'Postgres initialization timed out' >&2; exit 1; fi
    sleep 2
done
for database in $IOC_TESTBED__INTERNAL_DATABASES; do
    case "$database" in ''|*[!a-z0-9_]*) echo 'Invalid database name' >&2; exit 1;; esac
    exists=$(psql -X -v ON_ERROR_STOP=1 -v name="$database" -At <<'SQL'
SELECT 1 FROM pg_database WHERE datname = :'name';
SQL
)
    if [ "$exists" != '1' ]; then createdb -- "$database"; fi
done
echo 'Application databases ready'
