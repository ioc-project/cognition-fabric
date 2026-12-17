# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

"""Exercise the trigger's real shell/JSON/checkpoint handling with public clients."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def run_checks(tb, require):
    header = '# Copyright 2026 Cisco Systems, Inc. and its affiliates\n#\n# SPDX-License-Identifier: Apache-2.0\n'
    with tempfile.TemporaryDirectory(prefix='ioc-testbed-trigger-') as directory:
        work = Path(directory)
        client = work / 'client'
        client.write_text('#!' + sys.executable + '\n' + header + r'''
import base64, json, os, pathlib, sys, urllib.parse
args = sys.argv[1:]
mode = os.environ['TRIGGER_FIXTURE_MODE']
log = pathlib.Path(os.environ['TRIGGER_FIXTURE_LOG'])
def record(value):
    with log.open('a') as stream: stream.write(json.dumps(value) + '\n')
if pathlib.Path(sys.argv[0]).name == 'clickhouse-client':
    query = args[args.index('--query') + 1]
    if query.startswith('SELECT count'): print('1')
    elif query.startswith('SELECT max'): print('2026-01-01 00:00:00.000000000')
    elif query.startswith('SELECT DISTINCT'):
        for index, value in enumerate(['public"session\tline\n$literal\\', 'public-second-session'], 1):
            session = json.dumps({'session_id': value})
            print(value.encode().hex() + '\t' + json.dumps(session) + '\t2026-01-01 00:00:0' + str(index) + '.000000000')
    elif query.startswith('INSERT'):
        # Like ClickHouse INSERT VALUES, consume stdin if the caller leaves it attached.
        if sys.stdin.read(): sys.exit(27)
        record({'checkpoint': query, 'key': next((a for a in args if a.startswith('--param_key=')), '')})
elif pathlib.Path(sys.argv[0]).name == 'wget':
    url = args[-1]
    if urllib.parse.urlsplit(url).username is not None: sys.exit(92)
    headers = [args[i+1] for i, a in enumerate(args) if a == '--header']
    auth = next(h for h in headers if h.startswith('Authorization: Basic '))
    if base64.b64decode(auth.removeprefix('Authorization: Basic ')).decode() != 'fixture:' + os.environ['RABBITMQ_PASSWORD']: sys.exit(93)
    if '/definitions/' in url and mode == 'binding-error': sys.exit(1)
    if '/publish' in url:
        body = json.loads(args[args.index('--post-data') + 1])
        if body['properties'].get('delivery_mode') != 2: sys.exit(94)
        record({'session': json.loads(body['payload'])})
        if mode == 'http-error': sys.exit(1)
        print(json.dumps({'routed': mode != 'unrouted'}))
    else: print('{}')
''')
        client.chmod(0o700)
        for name in ('clickhouse-client', 'wget'):
            (work / name).symlink_to(client)
        (work / 'sleep').write_text('#!' + sys.executable + '\n' + header +
                                   "import sys\nsys.exit(99 if sys.argv[1] == '3' else 0)\n")
        (work / 'sleep').chmod(0o700)
        script = work / 'trigger.sh'
        script.write_text((tb.ROOT / 'compose/scope/init/session-end-trigger.sh').read_text()
                          .replace('/tmp/', str(work) + '/'))
        for mode in ('ok', 'unrouted', 'http-error', 'binding-error'):
            log = work / 'calls.jsonl'
            log.write_text('')
            env = {**os.environ, 'PATH': str(work) + os.pathsep + os.environ['PATH'],
                   'TRIGGER_FIXTURE_MODE': mode, 'TRIGGER_FIXTURE_LOG': str(log),
                   'CLICKHOUSE_DATABASE': 'default', 'CLICKHOUSE_HOST': 'fixture',
                   'CLICKHOUSE_PORT': '9000', 'CLICKHOUSE_USER': 'fixture',
                   'CLICKHOUSE_PASSWORD': 'public-fixture', 'DELIVERY_TABLE': 'session_end_trigger_delivery',
                   'RABBITMQ_HOST': 'fixture', 'RABBITMQ_MANAGEMENT_PORT': '15672',
                   'RABBITMQ_USER': 'fixture', 'RABBITMQ_PASSWORD': 'public$"quote:\nline',
                   'RABBITMQ_VHOST': '/', 'TARGET_QUEUE': 'new_session_to_norm',
                   'EXCHANGE_NAME': 'new_session_to_norm', 'POLL_INTERVAL_SECONDS': '3'}
            result = subprocess.run(['sh', str(script)], env=env, text=True, capture_output=True, timeout=15)
            records = [json.loads(line) for line in log.read_text().splitlines()]
            checkpoints = [r for r in records if 'checkpoint' in r]
            if checkpoints:
                require(bytes.fromhex(checkpoints[0]['key'].partition('=')[2]).decode() ==
                        'public\"session\tline\n$literal\\', 'Trigger recorded the wrong session key')
            require(len(checkpoints) == (2 if mode == 'ok' else 0),
                    'Trigger consumed pending rows or advanced a failed batch')
            if mode == 'ok':
                require(bytes.fromhex(checkpoints[1]['key'].partition('=')[2]).decode() == 'public-second-session',
                        'Trigger lost the second session in a batch')
            require((work / 'trigger-ready').exists() == (mode == 'ok'), 'Trigger readiness did not reflect delivery')
            require('public$' not in result.stdout + result.stderr, 'Trigger leaked broker credentials')
            require(result.returncode == (1 if mode == 'binding-error' else 99), 'Trigger fixture failed before its expected stop')
            if mode != 'binding-error':
                require(next(r['session'] for r in records if 'session' in r) ==
                        {'session_id': 'public"session\tline\n$literal\\'}, 'Trigger corrupted a session identifier')
