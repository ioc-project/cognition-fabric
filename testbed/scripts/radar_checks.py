# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

"""Offline RADAR integration checks using public fixtures and Compose config only."""

import contextlib
import io
import json
import subprocess
import tempfile
from pathlib import Path
from unittest import mock


def exporter_config(model):
    source = model['services']['event-exporter']['configs'][0]['source']
    return source, json.loads(model['configs'][source]['content'].replace('$$', '$'))


def selection_and_configuration(tb, catalogue, versions, fixtures, require):
    for ces, expected in [('template', {'ce.template'}), ('radar', {'ce.radar', 'ce.radar-ui'}),
            ('template,radar', {'ce.template', 'ce.radar', 'ce.radar-ui'}),
            ('template,demo,radar', {'ce.template', 'ce.demo', 'ce.radar', 'ce.radar-ui'}), ('', set())]:
        model, selected, *_ = tb.render(catalogue, versions, {**fixtures, 'IOC_TESTBED__CES': ces})
        require({u for u in selected if u.startswith('ce.')} == expected, 'RADAR selector ownership')
        tb.validate_configuration(catalogue, fixtures, selected)
    try:
        tb.select(catalogue, {'IOC_TESTBED__CES': 'radar-ui'})
    except tb.Error:
        pass
    else:
        raise AssertionError('Companion UI was accepted as an independent CE')
    model, selected, *_ = tb.render(catalogue, versions, fixtures)
    backend = model['services']['ce-radar']
    env = backend['environment']
    require(env['IOCCE_PORT'] == '9100' and env['IOCCE_GRPC_PORT'] == '50052', 'RADAR listen ports')
    require(env['IOCCE_DETECTOR_MODEL'] == 'public-radar-model' and env['OPENAI_API_KEY'] == 'public-radar-key',
            'RADAR provider mapping reused SCOPE values')
    require(env['OPENAI_BASE_URL'] == 'https://api.openai.com/v1', 'RADAR provider default')
    require(env['IOCCE_CFN_URL'] == 'http://ioc-testbed-cfn:9002'
            and env['IOCCE_SCOPE_API_BASE_URL'] == 'http://ioc-testbed-scope-api:8000', 'RADAR API boundaries')
    require(not {'CE_TYPE', 'IOCCE_DEFAULT_CE_ID', 'IOCCE_EVALUATE_DECISION'} & env.keys(), 'RADAR identity/type override')
    require(set(backend['depends_on']) == {'cfn', 'scope-api'}, 'RADAR prerequisites')
    ui = model['services']['ce-radar-ui']
    require(all(service.get('cap_drop') == ['ALL'] and service.get('security_opt') == ['no-new-privileges:true']
                for service in (backend, ui)), 'Upstream RADAR container hardening')
    require(not any(tb.is_secret_setting(key) for key in ui['environment']), 'Credentials in UI environment')
    require(ui['healthcheck']['test'] == ['CMD', 'wget', '-q', '--spider', 'http://127.0.0.1:8080/'], 'UI probe')
    require(all(p['host_ip'] == '127.0.0.1' for service in (backend, ui) for p in service['ports']), 'RADAR exposure')
    require({str(p['target']) for p in backend['ports']} == {'9100', '50052'}, 'RADAR container publication')
    for missing in ('IOC_TESTBED__CE_RADAR_LLM_MODEL_NAME', 'IOC_TESTBED__CE_RADAR_LLM_GATEWAY_API_KEY'):
        values = {**fixtures, missing: ''}
        try:
            tb.validate_configuration(catalogue, values, selected)
        except tb.Error as error:
            require(missing in str(error) and 'public-radar-key' not in str(error), 'RADAR value-free diagnostic')
        else:
            raise AssertionError('RADAR accepted a missing required provider setting')
        default, chosen, *_ = tb.render(catalogue, versions, {**values, 'IOC_TESTBED__CES': 'template'})
        tb.validate_configuration(catalogue, values, chosen)
        require('ce-radar' not in default['services'], 'Default Template now starts RADAR')
        for excluded in ('ce.radar', 'ce.radar,ce.radar-ui'):
            partial, chosen, external, _ = tb.render(catalogue, versions, {**values, 'IOC_TESTBED__EXCLUDE': excluded})
            tb.validate_configuration(catalogue, values, chosen)
            require('ce.radar' in external and 'ce-radar' not in partial['services'], 'External detector selection')
            require(exporter_config(partial)[1]['rules'], 'External detector lost callbacks')
    for excluded in ('ce.radar-ui', 'cf', 'scope', 'cf.cfn,scope.api'):
        partial, _, external, deferred = tb.render(catalogue, versions, {**fixtures, 'IOC_TESTBED__EXCLUDE': excluded})
        require(all(catalogue['units'][u]['service'] not in partial['services'] for u in external | deferred),
                'RADAR started an excluded prerequisite')
        require(all(set(s.get('depends_on', {})) <= partial['services'].keys() for s in partial['services'].values()),
                'RADAR dependency retained an excluded service')
    changed, *_ = tb.render(catalogue, versions, {**fixtures,
        'IOC_TESTBED__CE_RADAR_TAG': 'custom', 'IOC_TESTBED__CE_RADAR_UI_TAG': 'custom-ui',
        'IOC_TESTBED__CE_RADAR_HTTP_PORT': '19100', 'IOC_TESTBED__CE_RADAR_GRPC_PORT': '51052',
        'IOC_TESTBED__CE_RADAR_UI_PORT': '19101', 'IOC_TESTBED__SCOPE_API_PORT': '18081',
        'IOC_TESTBED__CF_MGMT_PORT': '19000', 'IOC_TESTBED__CE_RADAR_LLM_GATEWAY_BASE_URL': 'https://models.example.test/v1'})
    require(changed['services']['ce-radar']['image'].endswith(':custom')
            and changed['services']['ce-radar-ui']['image'].endswith(':custom-ui'), 'RADAR image tag overrides')
    require(changed['services']['ce-radar']['environment']['OPENAI_BASE_URL'] == 'https://models.example.test/v1',
            'RADAR provider endpoint override')
    ui_env = changed['services']['ce-radar-ui']['environment']
    require(ui_env['IOCCE_UI_SCOPE_API_URL'] == 'http://localhost:18081'
            and ui_env['IOCCE_UI_MGMT_API_URL'] == 'http://localhost:19000/api', 'UI API host ports')
    changed, *_ = tb.render(catalogue, versions, {**fixtures,
        'IOC_TESTBED__CF_UI_BROWSER_API_URL': 'https://management.example.test/cf/',
        'IOC_TESTBED__CE_RADAR_IMAGE': 'example.org/radar:fixed',
        'IOC_TESTBED__CE_RADAR_UI_IMAGE': 'example.org/radar-ui:fixed'})
    require(changed['services']['ce-radar-ui']['environment']['IOCCE_UI_MGMT_API_URL'] == 'https://management.example.test/cf/api',
            'RADAR UI ignored the existing Management browser override')
    require(changed['services']['ce-radar']['image'] == 'example.org/radar:fixed'
            and changed['services']['ce-radar-ui']['image'] == 'example.org/radar-ui:fixed', 'RADAR full image overrides')
    changed, *_ = tb.render(catalogue, versions, {**fixtures,
        'IOC_TESTBED__CF_UI_BROWSER_API_URL': 'https://management.example.test/cf/',
        'IOC_TESTBED__CE_RADAR_UI_MGMT_API_URL': 'https://ui-management.example.test/api',
        'IOC_TESTBED__CE_RADAR_UI_SCOPE_API_URL': 'https://ui-scope.example.test'})
    ui_env = changed['services']['ce-radar-ui']['environment']
    require(ui_env['IOCCE_UI_MGMT_API_URL'] == 'https://ui-management.example.test/api'
            and ui_env['IOCCE_UI_SCOPE_API_URL'] == 'https://ui-scope.example.test', 'Explicit RADAR UI destinations')
    for setting in ('IOC_TESTBED__CE_RADAR_UI_SCOPE_API_URL', 'IOC_TESTBED__CF_UI_BROWSER_API_URL'):
        try:
            tb.render(catalogue, versions, {**fixtures, setting: 'https://user:PRIVATE_SENTINEL@example.test'})
        except tb.Error as error:
            require(setting in str(error) and 'PRIVATE_SENTINEL' not in str(error),
                    'Browser URL diagnostic hid the source setting or exposed credentials')
        else:
            raise AssertionError('RADAR UI accepted credentials in a browser API URL')


def exporter_rules(tb, catalogue, versions, fixtures, require):
    model, *_ = tb.render(catalogue, versions, fixtures)
    name, config = exporter_config(model)
    require(config['rules'] == [{'rule': 'type startsWith "topology.session."',
                                'callback_url': 'http://ioc-testbed-ce-radar:9100/callback'}], 'RADAR lifecycle rule')
    require(not model['services']['event-exporter'].get('volumes'), 'Exporter still uses the default bind')
    default, *_ = tb.render(catalogue, versions, {**fixtures, 'IOC_TESTBED__CES': 'template'})
    require(exporter_config(default)[1]['rules'] == [] and exporter_config(default)[0] != name, 'Selector config reload')
    changed, *_ = tb.render(catalogue, versions, {**fixtures, 'IOC_TESTBED__CE_RADAR_HOST': 'external-radar'})
    require(exporter_config(changed)[1]['rules'][0]['callback_url'] == 'http://external-radar:9100/callback'
            and exporter_config(changed)[0] != name, 'Advertised host config reload')
    custom, *_ = tb.render(catalogue, versions, {**fixtures,
        'IOC_TESTBED__SCOPE_EVENT_EXPORTER_CONFIG_FILE': './compose/scope/event-exporter/config.yaml'})
    require('configs' not in custom['services']['event-exporter'] and custom['services']['event-exporter']['volumes'],
            'Explicit custom file is not authoritative')
    empty, *_ = tb.render(catalogue, versions, {**fixtures, 'IOC_TESTBED__SCOPE_EVENT_EXPORTER_CONFIG_FILE': ''})
    require(exporter_config(empty) == (name, config), 'Empty custom file did not use the base')
    try:
        tb.render(catalogue, versions, {**fixtures, 'IOC_TESTBED__CE_RADAR_HOST': 'bad host'})
    except tb.Error as error:
        require('IOC_TESTBED__CE_RADAR_HOST' in str(error), 'Derived callback error hid its host setting')
    else:
        raise AssertionError('Malformed advertised RADAR host accepted')
    for callback in ('file:///callback', 'https://user:PRIVATE_SENTINEL@example.test/callback',
                     'https://example.test/callback?token=PRIVATE_SENTINEL', 'https://example.test/#fragment',
                     'http://bad host/callback', 'http://example.test:0/callback'):
        try:
            tb.render(catalogue, versions, {**fixtures, 'IOC_TESTBED__CE_RADAR_CALLBACK_URL': callback})
        except tb.Error as error:
            require('PRIVATE_SENTINEL' not in str(error), 'Callback diagnostic exposed credentials')
        else:
            raise AssertionError('Unsupported RADAR callback URL accepted')
    original = tb.command
    for base in ({'rules': None, 'other': {'setting': 'public'}},
                 {'rules': [{'rule': 'type startsWith "other."', 'callback_url': 'http://other/callback'}]}, config):
        def command(args, **kwargs):
            if args[-1] == '_exporter_config':
                return subprocess.CompletedProcess(args, 0, json.dumps(base), '')
            return original(args, **kwargs)
        with mock.patch.object(tb, 'command', side_effect=command):
            with_radar, *_ = tb.render(catalogue, versions, fixtures)
            without_radar, *_ = tb.render(catalogue, versions, {**fixtures, 'IOC_TESTBED__CES': 'template'})
        augmented = exporter_config(with_radar)[1]
        retained = exporter_config(without_radar)[1]
        require(retained == {**base, 'rules': base.get('rules') or []}, 'Base rules changed on deselection')
        require(augmented.get('other') == base.get('other'), 'Base configuration mapping discarded')
        require(len(augmented['rules']) == (len(base.get('rules') or []) + (0 if base == config else 1)),
                'RADAR base rule preservation/deduplication')
    values = {**fixtures, 'IOC_TESTBED__CE_RADAR_LLM_GATEWAY_API_KEY': 'public$literal',
              'IOC_TESTBED__CE_RADAR_CALLBACK_URL': 'https://callback.example.test/with$dollar'}
    model, *_ = tb.render(catalogue, versions, values)
    with tempfile.TemporaryDirectory(prefix='ioc-testbed-radar-') as directory:
        saved = Path(directory) / 'compose.json'
        saved.write_text(json.dumps(model))
        reloaded = json.loads(tb.command(tb.compose_args([saved]) + ['config', '--format', 'json'],
                                        env=tb.compose_env({}), capture=True).stdout)
        tb.validate_model(reloaded)
    require(reloaded == model, 'RADAR provider/config literal-dollar round trip')


def registration_status(tb, catalogue, versions, fixtures, require):
    import status_report
    values = {**fixtures, 'IOC_TESTBED__CE_RADAR_NAME': 'renamed-radar', 'IOC_TESTBED__CE_RADAR_HTTP_PORT': '19100',
              'IOC_TESTBED__CE_RADAR_UI_PORT': '19101'}
    model, selected, external, deferred = tb.render(catalogue, versions, values)
    template = {'name': 'template-ce', 'version': 'public', 'status': 'online', 'enabled': True}
    radar = {'name': 'renamed-radar', 'version': '1.0.0', 'status': 'online', 'enabled': True}
    for ces, expected in [([template, radar], True), ([template], False),
                          ([template, {**radar, 'status': 'offline'}], False),
                          ([template, {**radar, 'enabled': False}], False)]:
        rows = [(unit, 'Healthy', 32, True) for unit in selected]
        result = subprocess.CompletedProcess([], 0, json.dumps({'cfn_name': 'testbed-cfn', 'ces': ces}), '')
        with mock.patch.object(status_report, 'run_verifier', return_value=result), contextlib.redirect_stdout(io.StringIO()) as out:
            ready = status_report.show_status(catalogue, model, rows, {}, values, {})
        require(ready == expected, 'RADAR was skipped by registration expectations')
        text = out.getvalue()
        require('  ce.radar:\n' in text and 'http://localhost:19100' in text
                and '  ce.radar-ui:\n' in text and 'http://localhost:19101' in text, 'RADAR status URLs missing')
        require('public-radar-key' not in text, 'RADAR status disclosed a provider key')
    excluded, selected, *_ = tb.render(catalogue, versions, {**values, 'IOC_TESTBED__EXCLUDE': 'ce.radar'})
    rows = [(unit, 'Healthy', 32, True) for unit in selected]
    with mock.patch.object(status_report, 'run_verifier', return_value=subprocess.CompletedProcess(
            [], 0, json.dumps({'cfn_name': 'testbed-cfn', 'ces': [template]}), '')), contextlib.redirect_stdout(io.StringIO()):
        require(status_report.show_status(catalogue, excluded, rows, {}, values, {}), 'Excluded RADAR still required registration')
