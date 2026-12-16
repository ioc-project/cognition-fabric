#!/bin/sh
# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0
#
# Upstream notice (preserved):
# Copyright (c) 2026 Cisco Systems, Inc. and its affiliates
# SPDX-License-Identifier: Apache-2.0
#
# Modified for the IoC testbed: bound waits and validate the database metadata.
# Upstream: https://github.com/ioc-project/scope/blob/a5eea6b274228c5be51af0c2f94c16d9293608ac/deploy/docker-compose/scripts/clickhouse-setup.sh

set -eu
case "$CLICKHOUSE_DATABASE" in
    ''|[0-9]*|*[!a-z0-9_]*) echo 'Invalid ClickHouse database name' >&2; exit 1;;
esac
ch() {
    clickhouse-client --host "$CLICKHOUSE_HOST" --port "$CLICKHOUSE_PORT" \
        --user "$CLICKHOUSE_USER" --password "$CLICKHOUSE_PASSWORD" \
        --database "$CLICKHOUSE_DATABASE" --connect_timeout 3 --receive_timeout 10 --send_timeout 10 "$@"
}
for table in otel_traces otel_logs; do
    attempt=0
    until [ "$(ch --query "EXISTS TABLE ${CLICKHOUSE_DATABASE}.${table}" 2>/dev/null || true)" = '1' ]; do
        attempt=$((attempt + 1))
        if [ "$attempt" -ge 60 ]; then
            echo "Timed out waiting for ClickHouse table ${table}; check collector and database readiness" >&2
            exit 1
        fi
        sleep 2
    done
done
if ! ch --param_database="$CLICKHOUSE_DATABASE" --query \
    'SELECT count() FROM system.tables WHERE database = {database:String}' >/dev/null 2>&1; then
    echo 'ClickHouse table metadata could not be loaded; inspect task logs IOC_TESTBED__UNIT=infra.clickhouse and resolve the schema error' >&2
    exit 1
fi
ch --multiquery --query "
ALTER TABLE ${CLICKHOUSE_DATABASE}.otel_traces ADD COLUMN IF NOT EXISTS application_id String DEFAULT SpanAttributes['application_id'];
ALTER TABLE ${CLICKHOUSE_DATABASE}.otel_traces ADD COLUMN IF NOT EXISTS session_id String DEFAULT multiIf(position(SpanAttributes['session.id'], '_') > 0, substring(SpanAttributes['session.id'], position(SpanAttributes['session.id'], '_') + 1), SpanAttributes['session.id']);
ALTER TABLE ${CLICKHOUSE_DATABASE}.otel_traces ADD COLUMN IF NOT EXISTS agent_id String DEFAULT SpanAttributes['agent_id'];
ALTER TABLE ${CLICKHOUSE_DATABASE}.otel_traces MODIFY SETTING non_replicated_deduplication_window = 100;
ALTER TABLE ${CLICKHOUSE_DATABASE}.otel_logs ADD COLUMN IF NOT EXISTS EventName String;
"
echo 'SCOPE ClickHouse schema initialized'
