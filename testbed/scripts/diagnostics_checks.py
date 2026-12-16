# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

"""Public fixtures for read-only credential diagnostics."""

import base64
import contextlib
import io
import json
import subprocess
from unittest import mock

import diagnostics as dg


def run_checks(tb, catalogue, versions, fixtures, require):
    model, selected, *_ = tb.render(catalogue, versions, fixtures)
    containers = {}
    for unit in selected:
        entry = catalogue['units'][unit]
        settings = dg.environment(model['services'][entry['service']])
        containers[entry['service']] = {
            'Id': 'public-' + unit,
            'State': {'Status': 'exited', 'ExitCode': 0} if entry['role'] == 'job' else {'Status': 'running'},
            'Config': {'Env': [key + '=' + value for key, value in settings.items()],
                       'Labels': {'com.docker.compose.project': 'ioc-testbed',
                                  'com.docker.compose.service': entry['service']}},
            'NetworkSettings': {'Networks': {'ioc-testbed': {'IPAddress': '172.28.0.2',
                                                            'Aliases': ['ioc-testbed-db']}},
                                'Ports': {str(port) + '/tcp': [{'HostIp': '127.0.0.1', 'HostPort': str(port)}]
                                          for port in [9001, 15672, 8123, 7474]}}}
    database = containers['db']
    success = subprocess.CompletedProcess([], 0, '1\n', '')
    with mock.patch.object(dg, 'run', return_value=success) as invoke:
        dg.database_probe(model, database)
    require(len(invoke.call_args_list) == 4, 'Bootstrap and application databases must all be checked')
    for call in invoke.call_args_list:
        args = call.args[0]
        require(args[args.index('-h') + 1] == '172.28.0.2', 'Authentication used trusted loopback/socket')
        require(call.kwargs['env']['PGPASSWORD'] == fixtures['IOC_TESTBED__SCALE_DB_PASSWORD'], 'Configured password was not used')
        require(fixtures['IOC_TESTBED__SCALE_DB_PASSWORD'] not in args, 'Password reached host command arguments')
    failure = subprocess.CompletedProcess([], 2, '', 'PRIVATE_SENTINEL password authentication failed')
    with mock.patch.object(dg, 'run', return_value=failure):
        try:
            dg.database_probe(model, database)
        except dg.DiagnosticError as error:
            require('IOC_TESTBED__SCALE_DB_PASSWORD' in str(error) and 'PRIVATE_SENTINEL' not in str(error), 'Authentication diagnostic leaked stderr')
        else:
            raise AssertionError('Rejected database credentials passed diagnostics')

    def http_response(data):
        response = mock.MagicMock()
        response.__enter__.return_value.read.return_value = data
        return response

    opener = mock.Mock()
    opener.open.return_value = http_response(b'{"name":"testbed"}')
    with mock.patch.object(dg, 'build_opener', return_value=opener):
        dg.rabbit_probe(model, containers['rabbitmq'])
    request = opener.open.call_args.args[0]
    expected = base64.b64encode(('testbed:' + fixtures['IOC_TESTBED__SCOPE_RABBITMQ_PASSWORD']).encode()).decode()
    require(request.get_header('Authorization') == 'Basic ' + expected, 'RabbitMQ check omitted configured credentials')
    require(request.full_url == 'http://127.0.0.1:15672/api/whoami', 'RabbitMQ check used a non-authenticated health endpoint')
    require(dg.NoRedirect().redirect_request(None, None, 302, '', {}, 'http://other.invalid') is None, 'Credential redirects allowed')
    with mock.patch.object(dg, 'request', return_value=b'not JSON'):
        try:
            dg.json_request('http://127.0.0.1')
        except dg.DiagnosticError:
            pass
        else:
            raise AssertionError('Malformed API response accepted')

    with mock.patch.object(dg, 'request', return_value=b'4\n') as invoke:
        dg.clickhouse_metadata_probe(model, containers['clickhouse'])
    require('param_database=default' in invoke.call_args.args[0]
            and 'system.tables' in invoke.call_args.kwargs['body']
            and '{database:String}' in invoke.call_args.kwargs['body'],
            'ClickHouse metadata check omitted the parameterized database scope')
    with mock.patch.object(dg, 'request', side_effect=dg.DiagnosticError('PRIVATE_SENTINEL')):
        try:
            dg.clickhouse_metadata_probe(model, containers['clickhouse'])
        except dg.DiagnosticError as error:
            require('metadata' in str(error) and 'PRIVATE_SENTINEL' not in str(error),
                    'Metadata failure was hidden or exposed private server diagnostics')
        else:
            raise AssertionError('Unloadable metadata passed diagnostics')
    with mock.patch.object(dg, 'request', return_value=b'Code: 1'):
        try:
            dg.clickhouse_metadata_probe(model, containers['clickhouse'])
        except dg.DiagnosticError:
            pass
        else:
            raise AssertionError('Invalid metadata response passed diagnostics')

    with mock.patch.object(tb, 'project_containers', return_value=list(containers.values())), \
            contextlib.ExitStack() as stack:
        for unit in dg.PROBES:
            stack.enter_context(mock.patch.dict(dg.PROBES, {unit: mock.Mock()}))
        stack.enter_context(mock.patch.object(dg, 'admin_probe'))
        stack.enter_context(mock.patch.object(dg, 'clickhouse_metadata_probe'))
        results, _ = dg.diagnose(tb, catalogue, model, selected)
        require(all(row.ok for row in results), 'Valid credential fixtures failed')
        with mock.patch.object(dg, 'clickhouse_metadata_probe', side_effect=dg.DiagnosticError('Table metadata failed')):
            failed, _ = dg.diagnose(tb, catalogue, model, selected)
        require(any(row.name == 'infra.clickhouse table metadata' and not row.ok for row in failed)
                and any(row.name == 'infra.clickhouse authentication' and row.ok for row in failed),
                'Valid ClickHouse credentials concealed a broken schema')
        containers['cf-ui']['Config']['Env'] = ['NEXTAUTH_SECRET=old-public-fixture']
        results, _ = dg.diagnose(tb, catalogue, model, selected)
        require(any(row.name == 'cf.ui secret configuration' and not row.ok for row in results),
                'Changed session secret was not detected')
        require(not any('PRIVATE_SENTINEL' in row.detail for row in results), 'Diagnostic detail exposed private data')
        worker = containers['scope-ingestion']
        worker['Config']['Env'] = [entry if not entry.startswith('OPENAI_API_KEY=') else 'OPENAI_API_KEY=old-public-key'
                                   for entry in worker['Config']['Env']]
        results, _ = dg.diagnose(tb, catalogue, model, selected)
        require(any(row.name == 'scope.ingestion secret configuration' and not row.ok for row in results),
                'Regex secret detection missed a changed native API key')


    calls = []
    def ui_json(url, **kwargs):
        calls.append(url)
        if url.endswith('/providers'):
            return {'credentials': {'type': 'credentials'}}
        if url.endswith('/csrf'):
            return {'csrfToken': 'public-csrf'}
        return {}
    with mock.patch.object(dg, 'json_request', side_effect=ui_json), mock.patch.object(dg, 'request') as invoke:
        try:
            dg.admin_probe(model, containers['cf-ui'])
        except dg.DiagnosticError as error:
            require('IOC_TESTBED__CF_MGMT_ADMIN_USER_PASSWORD' in str(error), 'Admin password failure lacks the setting name')
        else:
            raise AssertionError('Empty public login session accepted')
    require(any(call.args[0].endswith('/signout') for call in invoke.call_args_list), 'Diagnostic UI session was not discarded')
    def rejected_login(url, **kwargs):
        if '/callback/' in url:
            raise dg.CredentialsRejected('public-fixture-rejection')
        return b'{}'
    with mock.patch.object(dg, 'json_request', side_effect=ui_json), \
            mock.patch.object(dg, 'request', side_effect=rejected_login):
        try:
            dg.admin_probe(model, containers['cf-ui'])
        except dg.DiagnosticError as error:
            require('current password' in str(error) and 'task delete' in str(error),
                    'HTTP authorization rejection lacks the supported current-password/reset guidance')
        else:
            raise AssertionError('Rejected admin login passed diagnostics')
