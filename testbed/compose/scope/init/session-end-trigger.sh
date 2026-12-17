#!/bin/sh
# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0
#
# Upstream notice (preserved):
# Copyright (c) 2026 Cisco Systems, Inc. and its affiliates
# SPDX-License-Identifier: Apache-2.0
#
# Modified for the IoC testbed: bounded startup, credential-safe HTTP, JSON payloads,
# readiness and a durable delivery ledger. Publish/record failures may redeliver.
# Upstream: https://github.com/ioc-project/scope/blob/a5eea6b274228c5be51af0c2f94c16d9293608ac/deploy/docker-compose/scripts/session-end-trigger.sh

set -eu
rm -f /tmp/trigger-ready
case "$CLICKHOUSE_DATABASE" in
    ''|[0-9]*|*[!a-z0-9_]*) echo 'Invalid ClickHouse database name' >&2; exit 1;;
esac
for name in "$DELIVERY_TABLE" "$EXCHANGE_NAME" "$TARGET_QUEUE"; do
    case "$name" in ''|[0-9]*|*[!a-z0-9_]*) echo 'Invalid trigger name' >&2; exit 1;; esac
done
ch() {
    # Queries are supplied as arguments; never consume the polling loop's rows.
    clickhouse-client --host "$CLICKHOUSE_HOST" --port "$CLICKHOUSE_PORT" \
        --user "$CLICKHOUSE_USER" --password "$CLICKHOUSE_PASSWORD" \
        --database "$CLICKHOUSE_DATABASE" --connect_timeout 3 --receive_timeout 10 --send_timeout 10 "$@" </dev/null
}
attempt=0
until ch --query 'SELECT 1' >/dev/null 2>&1; do
    attempt=$((attempt + 1))
    if [ "$attempt" -ge 60 ]; then echo 'Timed out waiting for ClickHouse' >&2; exit 1; fi
    sleep 2
done
# This deployment uses RabbitMQ's default vhost. Authentication stays out of URLs.
[ "$RABBITMQ_VHOST" = '/' ] || { echo 'Unsupported RabbitMQ vhost' >&2; exit 1; }
auth=$(printf '%s:%s' "$RABBITMQ_USER" "$RABBITMQ_PASSWORD" | base64 | tr -d '\n')
rabbitmq_api="http://${RABBITMQ_HOST}:${RABBITMQ_MANAGEMENT_PORT}/api"
http() {
    wget -q --tries=1 -T 10 -O - --header "Authorization: Basic ${auth}" \
        --header 'Content-Type: application/json' "$@" 2>/dev/null
}
attempt=0
until http "${rabbitmq_api}/queues/%2F/${TARGET_QUEUE}" >/dev/null; do
    attempt=$((attempt + 1))
    if [ "$attempt" -ge 60 ]; then
        echo "Timed out waiting for queue ${TARGET_QUEUE}; check its consumer" >&2
        exit 1
    fi
    sleep 2
done
binding="{\"exchanges\":[{\"name\":\"${EXCHANGE_NAME}\",\"type\":\"fanout\",\"durable\":true,\"auto_delete\":false,\"internal\":false,\"arguments\":{}}],\"bindings\":[{\"source\":\"${EXCHANGE_NAME}\",\"destination\":\"${TARGET_QUEUE}\",\"destination_type\":\"queue\",\"routing_key\":\"\",\"arguments\":{}}]}"
attempt=0
until http --post-data "$binding" "${rabbitmq_api}/definitions/%2F" >/dev/null; do
    attempt=$((attempt + 1))
    if [ "$attempt" -ge 5 ]; then echo 'Could not initialize trigger exchange/binding' >&2; exit 1; fi
    sleep 2
done
# Track completed session keys, not a source-clock watermark: OTLP batches can
# arrive out of timestamp order. The empty key marks first-start initialization.
ch --query "CREATE TABLE IF NOT EXISTS ${DELIVERY_TABLE} (session_id String, ended_at DateTime64(9)) ENGINE = MergeTree ORDER BY (session_id, ended_at)"
if [ "$(ch --query "SELECT count() FROM ${DELIVERY_TABLE} WHERE session_id = ''")" = '0' ]; then
    # Seed history and its initialized marker in the same INSERT snapshot.
    ch --query "INSERT INTO ${DELIVERY_TABLE} SELECT DISTINCT session_id, Timestamp FROM otel_traces WHERE SpanName = 'session.end' AND notEmpty(session_id) UNION ALL SELECT '', toDateTime64(0, 9)"
fi
rows_file=/tmp/pending_rows.tsv
echo 'SCOPE session-end trigger started'
while true; do
    # Hex IDs are safe TSV fields and query parameters; JSON encoding stays in CH.
    ch --query "SELECT DISTINCT hex(session_id), toJSONString(toJSONString(map('session_id', session_id))), toString(Timestamp) FROM otel_traces WHERE SpanName = 'session.end' AND notEmpty(session_id) AND (session_id, Timestamp) NOT IN (SELECT session_id, ended_at FROM ${DELIVERY_TABLE}) ORDER BY Timestamp, session_id FORMAT TSVRaw" > "$rows_file"
    batch_ok=1
    while IFS="$(printf '\t')" read -r key payload ts; do
        [ -n "$key" ] || continue
        body="{\"properties\":{\"delivery_mode\":2},\"routing_key\":\"\",\"payload\":${payload},\"payload_encoding\":\"string\"}"
        if ! response=$(http --post-data "$body" "${rabbitmq_api}/exchanges/%2F/${EXCHANGE_NAME}/publish") \
            || ! printf '%s' "$response" | grep -Eq '"routed"[[:space:]]*:[[:space:]]*true'; then
            echo 'Session notification was not routed; retrying unpublished sessions' >&2
            batch_ok=0
            break
        fi
        ch --param_key="$key" --param_ended="$ts" --query "INSERT INTO ${DELIVERY_TABLE} VALUES (unhex({key:String}), {ended:DateTime64(9)})"
    done < "$rows_file"
    if [ "$batch_ok" = '1' ]; then
        touch /tmp/trigger-ready
    else
        rm -f /tmp/trigger-ready
    fi
    sleep "$POLL_INTERVAL_SECONDS"
done
