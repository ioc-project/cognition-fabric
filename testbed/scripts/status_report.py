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
        links[field] = f'http://{host}:{published}' + definition.get('path', '')
    return links


def component_urls(catalogue, unit, services, containers, values):
    links = {}
    entry = catalogue['units'][unit]
    for field, definition in entry.get('urls', {}).items():
        source = definition.get('via', unit)
        service = catalogue['units'][source]['service']
        if source != unit and (entry['service'] not in services or service not in services):
            continue
        links.update(unit_urls({'urls': {field: definition}}, services.get(service), containers.get(service), values))
    return links



def run_verifier(env, api_url):
    args = [sys.executable, str(ROOT / 'scripts/cf-verify-registration.py'), '--report-ces', '--api-url', api_url]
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


def registration(rows, env, api_url, *, selected, definition, expected_ces=()):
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
                 'Management API URL must be HTTP(S) without credentials, query or fragment',
                 'Management API credentials require HTTPS except on loopback',
                 'Management API authorization failed', 'Management API request failed',
                 'Management API is unreachable', 'Management API returned an invalid response',
                 'Testbed API check configuration could not be loaded')
        reason = next((message for message in known if result.stderr.strip() == message),
                      'Run uv run --no-project --no-config --no-env-file --python 3.11 '
                      'python scripts/cf-verify-registration.py --report-ces with the same settings exported for details')
        unavailable = result.returncode == 2
        return {'status': 'Unavailable' if unavailable else 'Failed', 'reason': reason}, 33 if unavailable else 31, False
    try:
        row = json.loads(result.stdout)
        if not isinstance(row['cfn_name'], str) or not row['cfn_name'] or not isinstance(row['ces'], list):
            raise ValueError('Invalid registration fields')
        ces = []
        for ce in row['ces']:
            if (any(not isinstance(ce[key], str) for key in ('name', 'version', 'status'))
                    or not isinstance(ce['enabled'], bool)):
                raise ValueError('Invalid CE fields')
            ces.append({'name': ce['name'], 'version': ce['version'],
                        'status': ce['status'].capitalize(), 'enabled': ce['enabled']})
        fields = {'status': 'Registered', 'cfn': row['cfn_name'], 'ces': ces}
    except (ValueError, KeyError, TypeError, AttributeError):
        return {'status': 'Failed', 'reason': 'Management API registration returned an invalid report'}, 31, False
    unready = []
    for name in sorted(set(expected_ces)):
        enabled = [ce for ce in ces if ce['name'] == name and ce['enabled']]
        if len(enabled) != 1 or enabled[0]['status'].lower() != 'online':
            unready.append(name)
    if unready:
        fields['reason'] = 'Selected CEs need one enabled, online version: ' + ', '.join(unready)
    return fields, 31 if unready else 32, not unready


def show_status(catalogue, model, rows, containers, values, env):
    env = dict(env)
    for unit, internal, setting in [('cf.mgmt', 'CFN_NAME', 'IOC_TESTBED__CFN_NAME'),
                                     ('cf.cfn', 'CFN_NAME', 'IOC_TESTBED__CFN_NAME')]:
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
        fields.update(component_urls(catalogue, unit, model['services'], containers, values))
        groups.setdefault(group, []).append((unit, fields, code))
    definition = catalogue['status_checks']['cf.registration']
    api_url = component_urls(catalogue, definition['origin'], model['services'], containers, values).get('api_url')
    selected = {unit for unit, entry in catalogue['units'].items() if entry['service'] in model['services']}
    expected_ces = [model['services'][entry['service']]['environment']['CE_NAME'].replace('$$', '$')
                    for unit, entry in catalogue['units'].items() if unit in selected and unit.startswith('ce.')
                    and 'CE_NAME' in model['services'][entry['service']].get('environment', {})]
    reg_fields, reg_code, reg_ok = registration(rows, env, api_url, selected=selected,
                                               definition=definition, expected_ces=expected_ces)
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
                if field == 'ces' and value:
                    print('    ces:')
                    for ce in value:
                        ce_code = 32 if ce['enabled'] and ce['status'].lower() == 'online' else 31
                        for index, (name, item) in enumerate(ce.items()):
                            text = colorize(scalar(item), ce_code) if name == 'status' else scalar(item)
                            prefix = '- ' if index == 0 else '  '
                            print(f'      {prefix}{scalar(name)}: {text}', flush=True)
                    continue
                text = scalar(value)
                if field == 'status':
                    text = colorize(text, code)
                print(f'    {scalar(field)}: {text}', flush=True)
    return all(row[3] for row in rows) and reg_ok
