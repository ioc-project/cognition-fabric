# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

"""Read-only credential diagnostics through published interfaces."""

import base64
from dataclasses import dataclass
from http.cookiejar import CookieJar
from http.client import HTTPException
import json
import os
import re
import subprocess
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, HTTPCookieProcessor, ProxyHandler, Request, build_opener

from console import colorize


class DiagnosticError(Exception):
    pass


class CredentialsRejected(DiagnosticError):
    pass


@dataclass
class Result:
    name: str
    ok: bool
    detail: str


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def run(args, *, env=None, data=None, timeout=15):
    try:
        return subprocess.run(args, env=env, input=data, text=True, capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        raise DiagnosticError('Command unavailable or timed out; inspect Docker connectivity') from None


def environment(service):
    return {key: str(value).replace('$$', '$') for key, value in service.get('environment', {}).items()}


def startup_environment(container):
    return dict(item.split('=', 1) for item in container.get('Config', {}).get('Env', []) if '=' in item)


def owned(container, service):
    labels = container.get('Config', {}).get('Labels', {})
    if (labels.get('com.docker.compose.project') != 'ioc-testbed'
            or labels.get('com.docker.compose.service') != service
            or container.get('State', {}).get('Status') != 'running'):
        raise DiagnosticError('Selected managed container is not running; run task up with the same selectors')


def origin(container, port):
    bindings = (container.get('NetworkSettings', {}).get('Ports') or {}).get(str(port) + '/tcp') or []
    binding = next((p for p in bindings if p.get('HostIp') == '127.0.0.1'), None)
    if not binding or not re.fullmatch(r'[0-9]{1,5}', binding.get('HostPort', '')):
        raise DiagnosticError('Managed service has no loopback HTTP publication; inspect task status and task logs')
    published = int(binding['HostPort'])
    if not 0 < published < 65536:
        raise DiagnosticError('Invalid managed HTTP publication')
    return f'http://127.0.0.1:{published}'


def request(url, *, user=None, password=None, body=None, form=False, opener=None):
    headers = {'Accept': 'application/json'}
    if user is not None:
        credential = base64.b64encode((user + ':' + password).encode()).decode()
        headers['Authorization'] = 'Basic ' + credential
    if body is not None:
        if form:
            headers['Content-Type'] = 'application/x-www-form-urlencoded'
            body = urlencode(body).encode()
        elif isinstance(body, dict):
            headers['Content-Type'] = 'application/json'
            body = json.dumps(body).encode()
        else:
            headers['Content-Type'] = 'text/plain'
            body = body.encode()
    opener = opener or build_opener(ProxyHandler({}), NoRedirect())
    try:
        with opener.open(Request(url, data=body, headers=headers), timeout=5) as response:
            data = response.read(1024 * 1024 + 1)
        if len(data) > 1024 * 1024:
            raise DiagnosticError('Public API response exceeded the diagnostic limit')
        return data
    except HTTPError as error:
        error.close()
        if error.code in (401, 403):
            raise CredentialsRejected('Configured credentials rejected; inspect task status and task logs') from None
        raise DiagnosticError('Public API check failed; inspect task status and task logs') from None
    except (OSError, URLError, HTTPException, ValueError):
        raise DiagnosticError('Public API unavailable; inspect task status and task logs') from None


def json_request(*args, **kwargs):
    try:
        return json.loads(request(*args, **kwargs))
    except (ValueError, UnicodeError):
        raise DiagnosticError('Public API returned an invalid response') from None


def database_client(model, container):
    client = environment(model['services']['db-init'])
    network = container.get('NetworkSettings', {}).get('Networks', {}).get('ioc-testbed', {})
    address = network.get('IPAddress')
    aliases = set(network.get('Aliases') or []) | {'ioc-testbed-db', address}
    if not address or client['POSTGRES_HOST'] not in aliases or client['POSTGRES_PORT'] != '5432':
        raise DiagnosticError('DB diagnostics require the managed ioc-testbed DB endpoint on its container port')
    # TCP to the network address must authenticate; the local socket/loopback may trust all passwords.
    client['POSTGRES_HOST'] = address
    return client


def database_probe(model, container):
    client = database_client(model, container)
    child = dict(os.environ, PGPASSWORD=client['POSTGRES_PASSWORD'])
    databases = [client['POSTGRES_DB'], *client['IOC_TESTBED__INTERNAL_DATABASES'].split()]
    for database in dict.fromkeys(databases):
        result = run(['docker', 'exec', '-e', 'PGPASSWORD', '-e', 'PGCONNECT_TIMEOUT=3',
                      '-e', 'PGSSLMODE=disable', container['Id'], 'psql', '-X', '-w',
                      '-h', client['POSTGRES_HOST'], '-p', client['POSTGRES_PORT'],
                      '-U', client['POSTGRES_USER'], '-d', database, '-At', '-c', 'SELECT 1'], env=child)
        if result.returncode or result.stdout.strip() != '1':
            if 'password authentication failed' in result.stderr:
                raise DiagnosticError('IOC_TESTBED__SCALE_DB_PASSWORD or IOC_TESTBED__SCALE_DB_USER rejected; task delete can reset retained testbed data')
            if 'does not exist' in result.stderr:
                raise DiagnosticError('Configured database or account is missing; inspect task status and task logs')
            raise DiagnosticError('Database TCP check failed; inspect task status and task logs')


def rabbit_probe(model, container):
    settings = environment(model['services']['rabbitmq'])
    row = json_request(origin(container, 15672) + '/api/whoami',
                       user=settings['RABBITMQ_DEFAULT_USER'], password=settings['RABBITMQ_DEFAULT_PASS'])
    if not isinstance(row, dict) or row.get('name') != settings['RABBITMQ_DEFAULT_USER']:
        raise DiagnosticError('RabbitMQ did not confirm the configured account')


def clickhouse_probe(model, container):
    settings = environment(model['services']['clickhouse'])
    data = request(origin(container, 8123) + '/', user=settings['CLICKHOUSE_USER'],
                   password=settings['CLICKHOUSE_PASSWORD'], body='SELECT 1 FORMAT TSV')
    if data.strip() != b'1':
        raise DiagnosticError('ClickHouse authenticated query failed; inspect task status and task logs')


def clickhouse_metadata_probe(model, container):
    settings = environment(model['services']['clickhouse'])
    url = origin(container, 8123) + '/?' + urlencode({'param_database': settings['CLICKHOUSE_DB']})
    try:
        data = request(url, user=settings['CLICKHOUSE_USER'], password=settings['CLICKHOUSE_PASSWORD'],
                       body='SELECT count() FROM system.tables WHERE database = {database:String} FORMAT TSV')
    except DiagnosticError:
        raise DiagnosticError('ClickHouse table metadata could not be loaded; inspect task logs IOC_TESTBED__UNIT=infra.clickhouse and resolve the schema error') from None
    if not re.fullmatch(rb'[0-9]+', data.strip()):
        raise DiagnosticError('ClickHouse metadata query returned an invalid result')


def neo4j_query(container, password, statement, *, database='neo4j', parameters=None):
    data = json_request(origin(container, 7474) + '/db/' + quote(database, safe='') + '/tx/commit',
                        user='neo4j', password=password,
                        body={'statements': [{'statement': statement, 'parameters': parameters or {}}]})
    if not isinstance(data, dict) or data.get('errors') != [] or not isinstance(data.get('results'), list):
        raise DiagnosticError('Neo4j authentication or query failed; inspect task status and task logs')
    return data['results']


def neo4j_probe(model, container):
    settings = environment(model['services']['scope-api']) if 'scope-api' in model['services'] else {}
    password = environment(model['services']['neo4j'])['NEO4J_AUTH'].partition('/')[2]
    rows = neo4j_query(container, password, 'RETURN 1', database=settings.get('NEO4J_DATABASE', 'neo4j'))
    try:
        if rows[0]['data'][0]['row'] != [1]:
            raise ValueError()
    except (KeyError, IndexError, TypeError, ValueError):
        raise DiagnosticError('Neo4j authenticated query returned an invalid result') from None


def admin_probe(model, container):
    base = origin(container, 9001)
    opener = build_opener(ProxyHandler({}), NoRedirect(), HTTPCookieProcessor(CookieJar()))
    providers = json_request(base + '/api/auth/providers', opener=opener)
    if not isinstance(providers, dict) or not any(p.get('type') == 'credentials' for p in providers.values() if isinstance(p, dict)):
        raise DiagnosticError('Published UI does not expose a supported credentials login check')
    provider = next(key for key, p in providers.items() if isinstance(p, dict) and p.get('type') == 'credentials')
    if not re.fullmatch('[a-zA-Z0-9_-]+', provider):
        raise DiagnosticError('Published UI returned an invalid login provider')
    response = json_request(base + '/api/auth/csrf', opener=opener)
    csrf = response.get('csrfToken') if isinstance(response, dict) else None
    if not isinstance(csrf, str) or not csrf:
        raise DiagnosticError('Public UI login CSRF token unavailable')
    password = environment(model['services']['cf-mgmt'])['ADMIN_USER_PASSWORD']
    try:
        request(base + '/api/auth/callback/' + provider, opener=opener, form=True,
                body={'csrfToken': csrf, 'username': 'admin', 'password': password, 'json': 'true', 'callbackUrl': base})
        session = json_request(base + '/api/auth/session', opener=opener)
        if not isinstance(session, dict) or not isinstance(session.get('user'), dict) or not session['user']:
            raise DiagnosticError('IOC_TESTBED__CF_MGMT_ADMIN_USER_PASSWORD login rejected; set it to the admin account\'s current password, or use task delete to start fresh')
    except CredentialsRejected:
        raise DiagnosticError('IOC_TESTBED__CF_MGMT_ADMIN_USER_PASSWORD login rejected; set it to the admin account\'s current password, or use task delete to start fresh') from None
    finally:
        # Discard the diagnostic session through the public auth API.
        try:
            request(base + '/api/auth/signout', opener=opener, form=True,
                    body={'csrfToken': csrf, 'json': 'true', 'callbackUrl': base})
        except DiagnosticError:
            pass


PROBES = {'infra.db': database_probe, 'infra.rabbitmq': rabbit_probe,
          'infra.clickhouse': clickhouse_probe, 'infra.neo4j': neo4j_probe}
BOOTSTRAP_SETTINGS = {'infra.db': {'POSTGRES_PASSWORD'},
                      'infra.rabbitmq': {'RABBITMQ_DEFAULT_PASS'},
                      'infra.neo4j': {'NEO4J_AUTH'},
                      'cf.mgmt': {'ADMIN_USER_PASSWORD'}}


def diagnose(tb, catalogue, model, selected, *, containers=None):
    if containers is None:
        containers = tb.project_containers()
    by_service = {c['Config']['Labels']['com.docker.compose.service']: c for c in containers}
    results = []
    for unit in sorted(selected):
        entry = catalogue['units'][unit]
        container = by_service.get(entry['service'])
        ready = bool(container and tb.healthy(container['State'], entry['role']))
        results.append(Result(unit + ' readiness', ready,
                              'Ready' if ready else 'Managed service or initialization is not ready; inspect task status and task logs'))
        if entry['role'] == 'job' or not ready:
            continue
        desired = environment(model['services'][entry['service']])
        actual = startup_environment(container)
        # Account validity is checked by logging in, not by comparing old bootstrap inputs.
        names = {key for key in desired if tb.is_secret_setting(key)} - BOOTSTRAP_SETTINGS.get(unit, set())
        if names:
            matches = all(desired[key] == actual.get(key) for key in names)
            results.append(Result(unit + ' secret configuration', matches,
                                  'Matches effective configuration' if matches else 'Running secret configuration differs; inspect task status and task logs'))
        probe = PROBES.get(unit)
        if probe:
            try:
                owned(container, entry['service'])
                probe(model, container)
                results.append(Result(unit + ' authentication', True, 'Authenticated'))
            except DiagnosticError as error:
                results.append(Result(unit + ' authentication', False, str(error)))
                continue
            if unit == 'infra.clickhouse':
                try:
                    clickhouse_metadata_probe(model, container)
                    results.append(Result(unit + ' table metadata', True, 'Loaded'))
                except DiagnosticError as error:
                    results.append(Result(unit + ' table metadata', False, str(error)))
    if {'cf.mgmt', 'cf.ui'} <= selected:
        container = by_service.get('cf-ui')
        try:
            owned(container or {}, 'cf-ui')
            admin_probe(model, container)
            results.append(Result('cf.mgmt admin login', True, 'Authenticated through UI public API'))
        except DiagnosticError as error:
            results.append(Result('cf.mgmt admin login', False, str(error)))
    return results, by_service


def report(results):
    for row in results:
        mark = colorize('✓' if row.ok else '✗', 32 if row.ok else 31)
        print(f'  {row.name:<48} {row.detail}  {mark}', flush=True)
    return all(row.ok for row in results)
