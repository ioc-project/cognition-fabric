# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

"""Read-only grouped status presentation and CF registration summary."""

import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
from urllib.parse import urlsplit, urlunsplit

from console import colorize

ROOT = Path(__file__).resolve().parents[1]
GROUPS = ('cf', 'scope', 'ces', 'infra', 'initialization')


def scalar(value):
    """Emit safe YAML scalars, including API-reported strings and URLs."""
    if value is None:
        return 'null'
    if isinstance(value, str) and value == value.strip() and re.fullmatch(r'[A-Za-z][A-Za-z0-9 .()_-]*', value) and value.lower() not in {
            'true', 'false', 'null', 'yes', 'no', 'on', 'off', 'y', 'n'}:
        return value
    return json.dumps(value, ensure_ascii=True)


def public_url(value):
    """Browser links never display embedded credentials, queries or fragments."""
    try:
        parsed = urlsplit(value)
        if parsed.scheme not in ('http', 'https') or not parsed.hostname:
            return None
        host = parsed.hostname
        if ':' in host:
            host = '[' + host + ']'
        if parsed.port is not None:
            host += ':' + str(parsed.port)
        return urlunsplit((parsed.scheme, host, parsed.path, '', ''))
    except ValueError:
        return None


def unit_urls(entry, service, container, values):
    links = {}
    for field, definition in entry.get('urls', {}).items():
        override = values.get(definition.get('override', ''))
        if override:
            url = public_url(override)
            if url:
                links[field] = url
                continue
        port = str(definition['port'])
        bindings = ((container or {}).get('NetworkSettings', {}).get('Ports') or {}).get(port + '/tcp') or []
        if bindings:
            published = bindings[0]['HostPort']
            host = bindings[0].get('HostIp', '127.0.0.1')
        else:
            binding = next((p for p in (service or {}).get('ports', [])
                            if str(p['target']) == port and p.get('published')), None)
            if not binding:
                continue
            published, host = binding['published'], binding.get('host_ip', '127.0.0.1')
        if host in ('127.0.0.1', '0.0.0.0', '::', '::1', ''):
            host = 'localhost'
        elif ':' in host:
            host = '[' + host + ']'
        links[field] = f'http://{host}:{published}'
    return links



def run_verifier(env, api_url):
    args = [sys.executable, str(ROOT / 'scripts/cf-verify-registration.py'), '--report', '--api-url', api_url]
    process = subprocess.Popen(args, cwd=ROOT, env=env, text=True, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, start_new_session=True)
    try:
        stdout, stderr = process.communicate(timeout=20)
    except BaseException:
        # Only the process group created for this read-only API check is signalled.
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.communicate()
        raise
    return subprocess.CompletedProcess(args, process.returncode, stdout, stderr)


def registration(rows, env, api_url, *, selected, definition):
    if definition['subject'] not in selected:
        return {'status': 'Not applicable', 'reason': definition['subject'] + ' is not selected'}, 90, True
    missing = set(definition['requires']) - selected
    if missing:
        return {'status': 'Not checked', 'reason': 'Required components not selected: ' + ', '.join(sorted(missing))}, 90, True
    mgmt_row = next((row for row in rows if row[0] == definition['origin']), None)
    if not mgmt_row or not mgmt_row[3] or not api_url:
        return {'status': 'Unavailable', 'reason': 'Management API is not ready'}, 33, False
    try:
        result = run_verifier(env, api_url)
    except (OSError, subprocess.TimeoutExpired):
        return {'status': 'Unavailable', 'reason': 'Management API registration check could not complete'}, 33, False
    if result.returncode:
        # Task and HTTP errors may contain private values; only fixed messages are shown.
        known = ('Expected one configured CFN in Management API',
                 'Management API does not report an enabled CFN',
                 'Management API does not report one Default Workspace for the CFN',
                 'Management API workspace association is inconsistent',
                 'Expected one configured CE on the CFN in Management API',
                 'Management API reports several CE versions with the configured name',
                 'Management API URL must be HTTP(S) without credentials, query or fragment',
                 'Management API credentials require HTTPS except on loopback',
                 'Management API authorization failed', 'Management API request failed',
                 'Management API is unreachable', 'Management API returned an invalid response',
                 'Testbed API check configuration could not be loaded')
        reason = next((message for message in known if result.stderr.strip() == message),
                      'Run uv run --no-project --no-config --no-env-file --python 3.11 '
                      'python scripts/cf-verify-registration.py with the same settings exported for details')
        unavailable = result.returncode == 2
        return {'status': 'Unavailable' if unavailable else 'Failed', 'reason': reason}, 33 if unavailable else 31, False
    try:
        row = json.loads(result.stdout)
        required = ('workspace', 'cfn_name', 'cfn_id', 'ce_name', 'ce_version', 'ce_status')
        if (any(not isinstance(row[key], str) or not row[key] for key in required)
                or not isinstance(row['ce_enabled'], bool)
                or (row['last_seen'] is not None and not isinstance(row['last_seen'], str))):
            raise ValueError('Invalid registration fields')
        fields = {'status': 'Registered', 'source': 'Management API', 'workspace': row['workspace'],
                  'cfn': row['cfn_name'], 'cfn_id': row['cfn_id'], 'ce': row['ce_name'], 'ce_version': row['ce_version'],
                  'ce_status': row['ce_status'].capitalize(), 'ce_enabled': row['ce_enabled'],
                  'last_seen': row['last_seen']}
    except (ValueError, KeyError, TypeError, AttributeError):
        return {'status': 'Failed', 'reason': 'Management API registration returned an invalid report'}, 31, False
    online = row['ce_enabled'] and row['ce_status'].lower() == 'online'
    return fields, 32 if online else 31, online


def show_status(catalogue, model, rows, containers, values, env):
    env = dict(env)
    for unit, internal, setting in [('cf.mgmt', 'CFN_NAME', 'IOC_TESTBED__CFN_NAME'),
                                     ('cf.cfn', 'CFN_NAME', 'IOC_TESTBED__CFN_NAME'),
                                     ('ce.template', 'CE_NAME', 'IOC_TESTBED__CE_TEMPLATE_NAME')]:
        entry = catalogue['units'].get(unit)
        service = model['services'].get(entry['service'], {}) if entry else {}
        value = service.get('environment', {}).get(internal)
        if value is not None:
            effective = value.replace('$$', '$')
            if not env.get(setting):
                # Compose applies defaults to explicit empty overrides as well.
                env[setting] = effective
    groups = {name: [] for name in GROUPS}
    for unit, status, code, ready in rows:
        entry = catalogue['units'][unit]
        group = 'initialization' if entry['role'] == 'job' else unit.split('.')[0]
        if group == 'ce':
            group = 'ces'
        fields = {'status': status}
        fields.update(unit_urls(entry, model['services'].get(entry['service']), containers.get(entry['service']), values))
        groups.setdefault(group, []).append((unit, fields, code))
    definition = catalogue['status_checks']['cf.registration']
    mgmt_entry = catalogue['units'][definition['origin']]
    mgmt_service = mgmt_entry.get('service')
    api_url = unit_urls(mgmt_entry, model['services'].get(mgmt_service), containers.get(mgmt_service), values).get('api_url')
    selected = {unit for unit, entry in catalogue['units'].items() if entry['service'] in model['services']}
    reg_fields, reg_code, reg_ok = registration(rows, env, api_url, selected=selected, definition=definition)
    groups['cf'].append(('registration', reg_fields, reg_code))
    first = True
    for group, entries in groups.items():
        if not entries:
            continue
        if not first:
            print()
        first = False
        print(scalar(group) + ':')
        for unit, fields, code in entries:
            key = scalar(unit)
            print('  ' + key + ':')
            for field, value in fields.items():
                text = scalar(value)
                if field in ('status', 'ce_status'):
                    text = colorize(text, code)
                print(f'    {scalar(field)}: {text}', flush=True)
    return all(row[3] for row in rows) and reg_ok
