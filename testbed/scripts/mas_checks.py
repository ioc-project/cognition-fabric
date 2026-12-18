# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

"""Offline MAS fixtures: Compose rendering and isolated process lifecycles."""

import argparse
import contextlib
import ipaddress
import io
import json
import os
from pathlib import Path
import re
import shutil
import shlex
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
from unittest import mock

import mas

HEADER = '# Copyright 2026 Cisco Systems, Inc. and its affiliates\n#\n# SPDX-License-Identifier: Apache-2.0\n'


def arguments(app, instance, dotenv, identity, settings=()):
    return argparse.Namespace(app=str(app), instance=instance, env_file=str(dotenv),
                              identity_file=str(identity), settings=list(settings), timeout=5)


def fixtures(base):
    app = base / 'assistant-app'
    app.mkdir()
    reference = (mas.ROOT / 'skills/mas-onboard/references/proxy-compose.md').read_text()
    blocks = re.findall(r'```yaml\n(.*?)\n```', reference, re.S)
    if len(blocks) != 1:
        raise AssertionError('Expected one generic Proxy scaffold YAML block')
    scaffold_file = base / 'proxy-scaffold.yaml'
    scaffold_file.write_text(blocks[0] + '\n')
    scaffold = mas.yaml_document(scaffold_file)
    native = {'AI_GATEWAY_BASE_URL': '${AI_GATEWAY_BASE_URL:?Set URL}',
              'AI_GATEWAY_API_KEY': '${AI_GATEWAY_API_KEY:?Set credential}',
              'ASSISTANT_MODEL': '${ASSISTANT_MODEL:?Set model}',
              'OTLP_HTTP_ENDPOINT': 'http://telemetry-relay:4318'}
    agent = {'image': '${ASSISTANT_IMAGE:?Set image}', 'platform': '${ASSISTANT_PLATFORM}',
             'healthcheck': {'test': ['CMD', '/bin/true']}}
    services = scaffold['services']
    services['proxy-network']['networks']['worker-net'] = {'aliases': ['envoy']}
    services.update({
        'coordinator': {**agent, 'environment': {**native, 'A2A_HTTP_URLS': '{"worker":"http://worker:8000"}'},
                        'networks': ['ingress', 'agent-net']},
        'worker': {**agent, 'environment': {**native, 'MCP_SERVER_URL': 'http://tools:8001/mcp'},
                   'networks': ['worker-net']},
        'tools': {**agent, 'network_mode': 'service:proxy-network',
                  'environment': {'OTLP_HTTP_ENDPOINT': 'http://fixture-otlp-relay:4318'},
                  'depends_on': {'mcp-ingress-guard': {'condition': 'service_completed_successfully'}}},
        'api': {'image': '${API_IMAGE}', 'volumes': ['./api.conf:/etc/nginx/conf.d/default.conf:ro'],
                'ports': ['127.0.0.1:${ASSISTANT_API_PORT:-18250}:8080'], 'networks': ['api', 'ingress']},
        'telemetry-relay': {'image': '${TELEMETRY_IMAGE}', 'volumes': ['./telemetry.yaml:/etc/otel.yaml:ro'],
                            'networks': {'default': {'aliases': ['fixture-otlp-relay']},
                                         'platform': {}, 'agent-net': {}, 'worker-net': {}}},
    })
    networks = scaffold['networks']
    for index, name in enumerate(('default', 'api', 'ingress', 'agent-net', 'worker-net')):
        networks.setdefault(name, {})['ipam'] = {'config': [{'subnet': '${ASSISTANT_NETWORK_PREFIX:-10.210.0}.' + str(index * 8) + '/29'}]}
        if name not in ('default', 'api'):
            networks[name]['internal'] = True
    entries = {}
    for name, repository, tag, prefix in [('app', 'alpine', '3.21.3', 'ASSISTANT'),
                                           ('api', 'nginx', '1.27-alpine', 'API'),
                                           ('telemetry', 'otel/opentelemetry-collector-contrib', '0.121.0', 'TELEMETRY')]:
        entries[name] = {'repository': repository, 'tag': tag, 'tag_variable': prefix + '_TAG',
                         'image_variable': prefix + '_IMAGE'}
    for filename, value in [('compose.yaml', {'services': services, 'networks': networks}),
                             ('versions.yaml', {'images': entries}),
                             ('telemetry.yaml', {'receivers': {'otlp': {}}, 'service': {'pipelines': {}}})]:
        (app / filename).write_text(HEADER + json.dumps(value, indent=2) + '\n')
    (app / 'api.conf').write_text(HEADER + 'server { listen 8080; }\n')
    spec = {'version': 1, 'compose_file': 'compose.yaml', 'identity_file': 'identities.json',
            'versions_file': 'versions.yaml', 'prepare_services': ['api', 'telemetry-relay', 'proxy-network', 'mcp-ingress-guard'],
            'platform_variables': ['ASSISTANT_PLATFORM'], 'application_id': 'fixture-assistant',
            'trusted_ingress_peers': {'coordinator': ['api']},
            'readiness': {'service': 'api', 'port': 8080, 'path': '/ready'}}
    (app / 'mas.json').write_text(json.dumps(spec))
    first = base / 'first.env'
    first.write_text("AI_GATEWAY_BASE_URL=https://models.example.invalid/v1\n"
                     "AI_GATEWAY_API_KEY='public-A-$literal#key'\nASSISTANT_MODEL=public-model\n")
    identity = {'workspace': 'default', 'mas_id': '11111111-1111-4111-8111-111111111111',
                'workloads': [{'workload_ref': 'compose:ioc-testbed-mas-fixture-one/service:' + name,
                               'kind': 'agent', 'agent_id': name} for name in ('coordinator', 'worker')] +
                             [{'workload_ref': 'compose:ioc-testbed-mas-fixture-one/service:tools',
                               'kind': 'mcp_server', 'mcp_server_id': '33333333-3333-4333-8333-333333333333'}],
                'external_destinations': [{'setting': 'AI_GATEWAY_BASE_URL', 'agent_id': 'model-provider'}]}
    identity_file = base / 'first-identities.json'
    identity_file.write_text(json.dumps(identity))
    args = arguments(app, 'fixture-one', first, identity_file, ['ASSISTANT_API_PORT=18251'])
    second = base / 'different-app'
    second.mkdir()
    spec = {'version': 1, 'compose_file': 'compose.yaml', 'identity_file': 'identities.json',
            'versions_file': 'versions.yaml', 'prepare_services': ['api'],
            'readiness': {'service': 'api', 'port': 8000, 'path': '/custom-check'}}
    (second / 'mas.json').write_text(json.dumps(spec))
    (second / 'versions.yaml').write_text(HEADER + '''images:
  app:
    repository: alpine
    tag: 3.21.3
    tag_variable: SUPPORT_RELEASE
    image_variable: SUPPORT_IMAGE
''')
    (second / 'compose.yaml').write_text(HEADER + '''services:
  worker:
    image: ${SUPPORT_IMAGE:?Set image}
    networks: [private]
    environment:
      OPENAI_BASE_URL: ${OPENAI_BASE_URL:?Set URL}
      KEY: ${SUPPORT_AUTH_TOKEN:?Set credential}
  api:
    image: ${SUPPORT_IMAGE}
    ports: ["127.0.0.1:${SUPPORT_PORT:-18252}:8000"]
    networks: [api, private]
networks:
  api: {}
  private:
    internal: true
''')
    second_env = second / 'second.env'
    second_env.write_text('OPENAI_BASE_URL=https://other.example.invalid/v1\nSUPPORT_AUTH_TOKEN=public-B-key\nSUPPORT_LABEL=café\n')
    (second / '.env').write_text('UNRELATED="unterminated\n')
    second_identity = {'workspace': 'default', 'mas_id': '22222222-2222-4222-8222-222222222222',
                       'workloads': [{'workload_ref': 'compose:ioc-testbed-mas-fixture-two/service:worker',
                                      'kind': 'agent', 'agent_id': 'supporter'}],
                       'external_destinations': [{'setting': 'OPENAI_BASE_URL', 'agent_id': 'their-model'}]}
    second_id = second / 'identities.json'
    second_id.write_text(json.dumps(second_identity))
    return args, arguments(second, 'fixture-two', second_env, second_id)


def configuration(tb, versions, require):
    cli_arguments(tb, require)
    api_failures(require)
    image_acquisition(require)
    (tb.ROOT / '.local').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='mas-fixtures-', dir=tb.ROOT / '.local') as directory:
        base = Path(directory)
        first, second = fixtures(base)
        env = {'IOC_TESTBED__INTERNAL_MAS_METADATA': json.dumps({'images': versions}),
               'AI_GATEWAY_API_KEY': 'ambient-credential-must-not-enter',
               'ASSISTANT_MODEL': 'ambient-model-must-not-enter',
               'COMPOSE_FILE': 'foreign-compose.yaml'}
        with mock.patch.dict(os.environ, env), mock.patch.object(mas, 'native_platform', return_value='linux/arm64'):
            results = [mas.prepare(args, base / args.instance) for args in (first, second)]
        a, b = results
        local_entries = {'app': {'repository': 'example/local', 'tag': 'local-1234',
                                'tag_variable': 'SUPPORT_RELEASE', 'image_variable': 'SUPPORT_IMAGE',
                                'source': 'local', 'image_id': 'sha256:' + 'a' * 64}}
        with mock.patch.dict(os.environ, env), mock.patch.object(mas, 'native_platform', return_value='linux/arm64'), \
                mock.patch.object(mas, 'yaml_versions', return_value=local_entries):
            local = mas.prepare(second, base / 'local-images')
        require(local[3]['services']['worker']['image'] == 'example/local:local-1234' and
                local[4][-1] == {'name': 'app', 'reference': 'example/local:local-1234',
                                  'source': 'local', 'image_id': 'sha256:' + 'a' * 64} and
                all(image['source'] == 'published' for image in local[4][:-1]),
                'prepare must carry app-local pins without changing shared image sources')
        require(a[1]['AI_GATEWAY_API_KEY'] == 'public-A-$literal#key' and
                a[1]['ASSISTANT_MODEL'] == 'public-model', 'Native values or literal dollars changed')
        require('AI_GATEWAY_API_KEY' not in b[1] and 'SUPPORT_AUTH_TOKEN' not in a[1], 'App credentials leaked')
        require(a[0]['readiness_url'] == 'http://127.0.0.1:18251/ready' and
                b[0]['readiness_url'] == 'http://127.0.0.1:18252/custom-check', 'Declarative readiness/port selection')
        require(a[3]['services']['coordinator']['environment']['AI_GATEWAY_API_KEY'] ==
                a[1]['AI_GATEWAY_API_KEY'].replace('$', '$$'),
                'Rendered Compose altered native credential')
        require(a[3]['services']['coordinator']['platform'] == 'linux/arm64', 'Native app platform')
        require(a[3]['services']['tools']['environment']['OTLP_HTTP_ENDPOINT'] == 'http://fixture-otlp-relay:4318',
                'MCP telemetry can resolve a relay from another instance')
        relay = a[3]['services']['telemetry-relay']['networks']
        require('fixture-otlp-relay' in relay['default'].get('aliases', []) and
                'fixture-otlp-relay' not in relay['platform'].get('aliases', []), 'Relay alias is not instance-private')
        app_subnets = network_capacity(a[3], require)
        override = mas.run(mas.compose_args(a[0], tb.ROOT / 'scripts/empty.env') + ['config', '--format', 'json'],
                           values={**a[1], 'ASSISTANT_NETWORK_PREFIX': '10.210.1'})
        other_subnets = network_capacity(json.loads(override.stdout), require)
        require(all(not first.overlaps(second) for first in app_subnets for second in other_subnets),
                'Different app network prefixes must give simultaneous instances disjoint subnets')
        require(b[3]['services']['worker']['environment']['KEY'] == 'public-B-key', 'Second native schema')
        for result in results:
            model = result[3]
            api = model['services']['api']
            require(any(not model['networks'][name].get('internal', False) and
                        not model['networks'][name].get('external', False) for name in api['networks']),
                    'Published API needs a non-internal app network')
        require({name for name, service in a[3]['services'].items() if 'ingress' in service.get('networks', {})} ==
                {'api', 'coordinator'} and a[3]['networks']['ingress']['internal'] and
                'agent-net' in a[3]['services']['coordinator']['networks'],
                'Ingress must connect only the forwarding API and the still-mediated target agent')
        for result in results:
            record, values, identity, model, _, _, spec = result
            native_env = base / (record['project'] + '.env')
            mas.write_environment(native_env, values)
            require(mas.load_dotenv(native_env) == values, 'Private literal dotenv round trip')
            rerender = mas.run(mas.compose_args(record, native_env) + ['config', '--format', 'json'], values=values)
            rerendered = json.loads(rerender.stdout)
            require(rerendered['services'] == model['services'] and rerendered['networks'] == model['networks'],
                    'Private environment rerender changed services or network allocation')
            config = mas.public_config(record, values, spec, base / record['project'])
            require(config['proxy']['project'] == record['project'] and config['proxy']['images'] == 'local' and
                    config['proxy']['compose_files'] == [record['compose_file']] and
                    config['platform']['cf_address'] == values['CF_ENFORCEMENT_ADDRESS'] and
                    'timeout' not in config['proxy'] and 'cfn_url' not in config['platform'],
                    'Public CLI input mapping must use resolved canonical project, file and CFN address')
            expected_images = {setting: versions[artifact]['repository'] + ':' + str(versions[artifact]['tag'])
                               for artifact, setting in mas.PROXY_IMAGES.items()}
            require({key: values[key] for key in expected_images} == expected_images,
                    'Public owner inputs changed the exact selected Proxy image references')
            api = {'agents': [{'agent_id': x['agent_id']} for x in identity['workloads'] if x['kind'] == 'agent'],
                   'mcp_servers': [{'id': x['mcp_server_id']} for x in identity['workloads'] if x['kind'] == 'mcp_server'],
                   'application_id': spec.get('application_id')}
            with mock.patch.object(mas, 'api_json', return_value=api) as request:
                mas.validate_registration(spec, identity)
                base_url = spec.get('cfn_url', 'http://127.0.0.1:9002')
                require(request.call_args_list[0].args[0] == base_url + '/api/internal/diagnostics/health',
                        'CFN preflight must use the published diagnostics health route')
                require(request.call_args_list[1].args[0] == base_url + '/api/multi-agentic-systems/' +
                        identity['mas_id'] + '?metadata=true', 'Expanded public MAS contract not used')
            invalid = json.loads(json.dumps(identity))
            invalid['workloads'][0]['workload_ref'] = 'compose:another-project/service:worker'
            try:
                mas.validate_identity(invalid, record['project'], model)
            except mas.Error:
                pass
            else:
                raise AssertionError('Cross-instance identity mapping accepted')
        for field in ('configs', 'secrets'):
            invalid = json.loads(json.dumps(b[3]))
            invalid[field] = {'unsafe': {'file': '/outside-testbed/credential.txt'}}
            try:
                mas.validate_model(invalid)
            except mas.Error:
                pass
            else:
                raise AssertionError('Outside config/secret source accepted')
        for volume in ({'driver_opts': {'type': 'none', 'o': 'bind', 'device': '/'}}, {'driver': 'foreign-plugin'}):
            invalid = json.loads(json.dumps(b[3]))
            invalid['volumes'] = {'unsafe': volume}
            try:
                mas.validate_model(invalid)
            except mas.Error:
                pass
            else:
                raise AssertionError('Host-backed/custom named volume accepted')
        for mode in ('host', 'container:foreign'):
            invalid = json.loads(json.dumps(b[3]))
            invalid['services']['worker']['network_mode'] = mode
            try:
                mas.validate_model(invalid)
            except mas.Error:
                pass
            else:
                raise AssertionError('Foreign network namespace accepted')
        config_dir = base / 'native-directory'
        config_dir.mkdir()
        valid = json.loads(json.dumps(b[3]))
        valid['services']['worker']['volumes'] = [{'type': 'bind', 'source': str(config_dir), 'target': '/config'}]
        mas.validate_model(valid)
        mas.validate_prerequisites([], b[2], b[3])
        for helpers, model in [(['worker'], b[3]),
                               (['api'], {'services': {**b[3]['services'], 'api': {'depends_on': {'worker': {}}}}}),
                               (['api'], {'services': {**b[3]['services'], 'api': {'links': ['worker:alias']}}})]:
            try:
                mas.validate_prerequisites(helpers, b[2], model)
            except mas.Error:
                pass
            else:
                raise AssertionError('Prerequisites can activate mapped workloads before enrollment')
        for field in ('include', 'extends', 'env_file', 'build'):
            raw = {'services': {'worker': {field: '/outside-testbed/source'}}}
            if field == 'include':
                raw[field] = '/outside-testbed/source'
            try:
                mas.validate_source(raw)
            except mas.Error:
                pass
            else:
                raise AssertionError('Source include/build accepted before rendering')
        refs = mas.image_references({'x': {'repository': 'example/app', 'tag': '1.0',
                                          'tag_variable': 'APP_TAG', 'image_variable': 'APP_IMAGE'}},
                                    {'APP_TAG': '2.0', 'APP_IMAGE': 'example/override:3.0'})
        require(refs['x'] == 'example/override:3.0', 'App image override precedence')
        require('AI_GATEWAY_API_KEY' not in mas.operational_environment(), 'Ambient credentials reached helper commands')
        rejected_envoy = arguments(first.app, first.instance, first.env_file, first.identity_file,
                                    ['IOC_TESTBED__PROXY_ENVOY_TAG=contrib-v1.39.0'])
        with mock.patch.dict(os.environ, env), mock.patch.object(mas, 'native_platform') as daemon:
            try:
                mas.prepare(rejected_envoy, base / 'unsupported-envoy')
            except mas.Error as error:
                require('supports only envoyproxy/envoy:contrib-v1.38.0' in str(error),
                        'Unsupported Envoy selection must produce a specific public limitation')
            else:
                raise AssertionError('Unsupported Envoy image selection accepted')
            daemon.assert_not_called()
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            model = {'services': {'api': {'ports': [{'host_ip': '127.0.0.1',
                                                    'published': listener.getsockname()[1]}]}}}
            try:
                mas.free_ports(model)
            except mas.Error:
                pass
            else:
                raise AssertionError('Occupied MAS port accepted')
        # Source-only relocation never copies caller dotenv, identity or runtime files.
        target = base / 'relocated'
        shutil.copytree(Path(first.app), target,
                        ignore=shutil.ignore_patterns('.env', '*.env', '.env.*', 'private', '__pycache__'))
        relocated = arguments(target, first.instance, first.env_file, first.identity_file)
        with mock.patch.dict(os.environ, env), mock.patch.object(mas, 'native_platform', return_value='linux/arm64'):
            relocated_model = mas.prepare(relocated, base / 'relocated-state')[3]
        def app_settings(model):
            return {name: {key: service.get(key) for key in ('image', 'platform', 'environment')}
                    for name, service in model['services'].items()}
        require(app_settings(relocated_model) == app_settings(a[3]) and relocated_model['networks'] == a[3]['networks'],
                'Relocated app uses an outside source dependency')
        for service in relocated_model['services'].values():
            for mount in service.get('volumes', []):
                if mount.get('type') == 'bind':
                    require(Path(mount['source']).is_relative_to(target), 'Relocated bind still uses original app files')
        long_name = 'a' * 26 + '-' + 'b' * 21
        long_project, _ = mas.instance_paths(long_name)
        long_config = mas.public_config({**a[0], 'project': long_project}, a[1], a[6], base / long_name)
        require(len(long_config['name']) <= 40 and '--' not in long_config['name'] and
                long_config['proxy']['project'] == long_project and
                long_config['name'] != long_project, 'Short CLI names must not change canonical projects')
        with mock.patch.object(mas.proxy_cli, 'call') as command:
            brief = {**a[0], 'tool': {}, 'proxy_config': str(base / 'config.yaml'), 'timeout': 1}
            for action in ('proxy-up', 'proxy-down'):
                mas.proxy(action, brief)
                require(command.call_args.kwargs['timeout'] == 600,
                        'App readiness timeout must not shorten public CLI lifecycle operations')
        real_run = mas.run
        def missing_setting(command, **kwargs):
            if list(command[:2]) == ['docker', 'compose'] and 'config' in command:
                return subprocess.CompletedProcess(command, 1, '',
                    'required variable NATIVE_MODEL is missing a value: public-sensitive-value')
            return real_run(command, **kwargs)
        with mock.patch.dict(os.environ, env), mock.patch.object(mas, 'native_platform', return_value='linux/arm64'), \
                mock.patch.object(mas, 'run', side_effect=missing_setting):
            try:
                mas.prepare(first, base / 'missing-setting')
            except mas.Error as error:
                require('NATIVE_MODEL' in str(error) and 'public-sensitive-value' not in str(error),
                        'Missing native setting diagnostics omitted the key or exposed a value')
            else:
                raise AssertionError('Missing native configuration accepted')
        with mock.patch.object(mas, 'stop_instance', side_effect=ValueError('public-private-value')):
            try:
                mas.retire_instance(base / 'fixture-one')
            except mas.Error as error:
                require('mas:down -- --instance fixture-one' in str(error) and 'public-private-value' not in str(error),
                        'Cleanup recovery commands missing or private cause exposed')
            else:
                raise AssertionError('Cleanup failure was swallowed')
        with tempfile.TemporaryDirectory(prefix='mas-bytecode-', dir=tb.ROOT / 'compose') as generated:
            cache = Path(generated) / '__pycache__'
            cache.mkdir()
            (cache / 'fixture.pyc').write_bytes(b'\xff\x00generated bytecode')
            tb.static_check({})
        ignore_rules = (tb.ROOT / '.gitignore').read_text().splitlines()
        require('*.env' in ignore_rules and '!scripts/empty.env' in ignore_rules and
                ignore_rules.index('!scripts/empty.env') > ignore_rules.index('*.env'),
                'Required empty.env exception must follow the instance dotenv ignore rule')


def image_acquisition(require):
    entry = {'repository': 'example/app', 'tag': '1.0', 'tag_variable': 'APP_TAG', 'image_variable': 'APP_IMAGE'}
    pinned = {**entry, 'repository': 'example/local', 'source': 'local', 'image_id': 'sha256:' + 'a' * 64}
    platform = 'linux/amd64'

    def records(entries, values=None, *, allow_local=True):
        refs = mas.image_references(entries, values or {}, allow_local=allow_local)
        return mas.acquisition_records((entries, refs))

    def rejected(operation, message):
        try:
            operation()
        except mas.Error as error:
            require(message in str(error) and 'private-inspect-value' not in str(error),
                    'Image error must explain the entry/condition without exposing Docker output')
        else:
            raise AssertionError('Invalid image acquisition accepted: ' + message)

    local = records({'app': pinned})[0]
    for source in (None, '', 'Local', 'local ', 'registry', 1, [], {}):
        rejected(lambda: records({'app': {**entry, 'source': source}}), 'source must be published or local: app')
    for image_id in (None, '', 'sha256:abc', 'sha256:' + 'A' * 64, 'sha256:' + 'g' * 64, 42, []):
        rejected(lambda: records({'app': {**pinned, 'image_id': image_id}}), 'Local image requires image_id')
    rejected(lambda: records({'app': {**entry, 'source': 'local'}}), 'Local image requires image_id')
    rejected(lambda: records({'shared-proxy': pinned}, allow_local=False), 'only in app versions: shared-proxy')
    for source in ({}, {'source': 'published'}):
        for image_id in (None, '', pinned['image_id']):
            rejected(lambda: records({'app': {**entry, **source, 'image_id': image_id}}),
                     'Published image must not declare image_id: app')
    for tag in ('latest', 'main', 'dev'):
        rejected(lambda: records({'app': {**pinned, 'tag': tag}}), 'Explicit image version required: app')
        rejected(lambda: records({'app': pinned}, {'APP_IMAGE': 'example/override:' + tag}),
                 'Explicit image version required: app')
    published = records({'app': entry})
    explicit = records({'app': {**entry, 'source': 'published'}})
    require(published == explicit, 'Explicit published source changed defaults')
    shared = records({'proxy': {**entry, 'repository': 'example/proxy'}})[0]
    with mock.patch.object(mas, 'docker') as docker:
        mas.qualify_local_images(published, {}, platform)
        docker.assert_not_called()
        mas.acquire_images(records({'app': entry, 'duplicate': entry}), platform)
        require(docker.call_args_list == [mock.call('pull', '--platform', platform, 'example/app:1.0',
                                                   capture=False, timeout=600)],
                'Published pull order, arguments or deduplication changed')
    require(records({'app': pinned, 'duplicate': pinned}) == [local], 'Identical local pin not deduplicated')
    for conflicting in ({**entry, 'repository': pinned['repository']}, {**pinned, 'image_id': 'sha256:' + 'b' * 64}):
        rejected(lambda: records({'app': pinned, 'conflict': conflicting}), 'Conflicting image source or image_id')
    # Conflicts also span the shared and app catalogues, after overrides resolve.
    rejected(lambda: mas.acquisition_records(({'proxy': entry}, {'proxy': local['reference']}),
                                             ({'app': pinned}, {'app': local['reference']})),
             'Conflicting image source or image_id')

    def inspected(*, image_id=pinned['image_id'], os_type='linux', architecture='amd64'):
        return subprocess.CompletedProcess([], 0, json.dumps([{'Id': image_id, 'Os': os_type,
                                                               'Architecture': architecture}]), '')

    with mock.patch.object(mas, 'docker', return_value=inspected()) as docker:
        mas.qualify_local_images([local], {}, platform)
        require(docker.call_args == mock.call('image', 'inspect', local['reference'], check=False, timeout=30),
                'Local qualification must inspect the exact reference with a bounded command')
        docker.reset_mock()
        mas.acquire_images([shared, local, *published], platform)
        require(docker.call_args_list == [
            mock.call('pull', '--platform', platform, shared['reference'], capture=False, timeout=600),
            mock.call('image', 'inspect', local['reference'], check=False, timeout=30),
            mock.call('pull', '--platform', platform, published[0]['reference'], capture=False, timeout=600)],
            'Mixed acquisition must pull published references and only inspect local references in order')
    with mock.patch.object(mas, 'docker', return_value=inspected(architecture='arm64')):
        mas.verify_local_image(local, 'linux/arm64')
    invalid_responses = [
        (subprocess.CompletedProcess([], 1, '', 'private-inspect-value'), 'Local image unavailable: app'),
        (inspected(image_id='sha256:' + 'b' * 64), 'Local image ID mismatch: app'),
        (inspected(architecture='arm64'), 'Local image platform mismatch: app'),
        (inspected(os_type='windows'), 'Local image platform mismatch: app'),
    ]
    for data in ('private-inspect-value', '{}', '[]', '[null]', '[{}, {}]',
                 json.dumps([{'Id': 7, 'Os': 'linux', 'Architecture': 'amd64'}]),
                 json.dumps([{'Id': pinned['image_id'], 'Os': None}])):
        invalid_responses.append((subprocess.CompletedProcess([], 0, data, ''), 'Invalid Docker image inspect response'))
    for response, message in invalid_responses:
        with mock.patch.object(mas, 'docker', return_value=response):
            rejected(lambda: mas.verify_local_image(local, platform), message)
    for values, reference in [({'APP_TAG': 'local-2'}, 'example/local:local-2'),
                              ({'APP_TAG': 'local-2', 'APP_IMAGE': 'other/app:local-3'}, 'other/app:local-3')]:
        overridden = records({'app': pinned}, values)[0]
        require(overridden['reference'] == reference and overridden['image_id'] == pinned['image_id'] and
                overridden['source'] == 'local', 'Override changed local policy/pin or reference precedence')
        with mock.patch.object(mas, 'docker', return_value=inspected()) as docker:
            mas.acquire_images([overridden], platform)
            require(docker.call_args.args == ('image', 'inspect', reference), 'Local override was pulled or not inspected')
        with mock.patch.object(mas, 'docker', return_value=inspected(image_id='sha256:' + 'b' * 64)):
            rejected(lambda: mas.acquire_images([overridden], platform), 'Local image ID mismatch')
    for policy in ({}, {'pull_policy': 'missing'}, {'pull_policy': 'never'}):
        with mock.patch.object(mas, 'docker', return_value=inspected()):
            mas.qualify_local_images([local], {'services': {'worker': {'image': local['reference'], **policy}}}, platform)
    for policy in ('always', 'daily', 'weekly', 'every_1h', 'build', 'unknown', None):
        model = {'services': {'worker': {'image': local['reference'], 'pull_policy': policy}}}
        with mock.patch.object(mas, 'docker') as docker:
            rejected(lambda: mas.qualify_local_images([local], model, platform), 'pull_policy missing, never or omitted')
            docker.assert_not_called()
            mas.qualify_local_images(published, model, platform)
            docker.assert_not_called()


def cli_arguments(tb, require):
    task_metadata = json.loads(os.environ['IOC_TESTBED__INTERNAL_METADATA'])['taskfile']
    template = task_metadata['tasks']['run:full-mas']['env']['IOC_TESTBED__INTERNAL_MAS_ARGUMENTS']
    with tempfile.TemporaryDirectory(prefix='mas-arguments-') as name:
        base = Path(name)
        script = base / 'arguments.py'
        script.write_text(HEADER + 'import json,os\nprint(os.environ["FIXTURE_ARGUMENTS"])\n')
        command = shlex.join(['uv', 'run', '--no-project', '--no-config', '--no-env-file', '--python', '3.11',
                              'python', str(script)])
        (base / 'Taskfile.yml').write_text(HEADER + 'version: "3"\ntasks:\n  argv:\n    silent: true\n    env:\n      FIXTURE_ARGUMENTS: ' +
                                          json.dumps(template) + '\n    cmds:\n    - ' + json.dumps(command) + '\n')
        expected = ['--set', "APP_VALUE=public a'b $literal", '--instance', 'one']
        result = subprocess.run(['task', '--dir', str(base), 'argv', '--', *expected],
                                env=mas.operational_environment(), capture_output=True, text=True, timeout=30)
        require(result.returncode == 0 and json.loads(result.stdout) == expected,
                'Task arguments changed spaces, quotes or literal dollars')


def network_capacity(model, require):
    subnets = []
    for name, definition in model['networks'].items():
        if definition.get('external'):
            require(name == 'platform' and definition.get('name') == 'ioc-testbed' and
                    not definition.get('ipam', {}).get('config'), 'Shared platform allocation must stay external')
            continue
        subnet = ipaddress.ip_network(definition['ipam']['config'][0]['subnet'])
        require(subnet.version == 4 and subnet.prefixlen == 29, 'Fixture app networks must use /29 allocations')
        endpoints = [service for service in model['services'].values()
                     if not service.get('network_mode') and name in service.get('networks', {})]
        require(len(endpoints) <= subnet.num_addresses - 3, 'Fixture network lacks capacity for declared containers')
        subnets.append(subnet)
    require(len(subnets) == 5 and all(not first.overlaps(second) for index, first in enumerate(subnets)
                                    for second in subnets[index + 1:]), 'Fixture app needs five distinct small subnets')
    return subnets


def api_failures(require):
    error = urllib.error.HTTPError('http://fixture/health', 404, 'Not Found', {}, io.BytesIO(b'private-response-value'))
    with mock.patch.object(mas.urllib.request, 'urlopen', side_effect=error):
        try:
            mas.api_json('http://fixture/health', operation='CFN health check')
        except mas.Error as failure:
            require('CFN health check returned HTTP 404' in str(failure) and
                    'private-response-value' not in str(failure), 'CFN HTTP error must identify operation/status only')
        else:
            raise AssertionError('CFN HTTP failure accepted')
    for failure in (urllib.error.URLError('refused'), mas.http.client.BadStatusLine('private-response-value')):
        with mock.patch.object(mas.urllib.request, 'urlopen', side_effect=failure):
            try:
                mas.api_json('http://fixture/health', operation='CFN health check')
            except mas.Error as error:
                require(str(error) == 'CFN health check unavailable; check the app cfn_url and task status',
                        'CFN unavailable/protocol failure must use the operation-specific safe error')
            else:
                raise AssertionError('CFN unavailable/protocol failure accepted')
    with mock.patch.object(mas.urllib.request, 'urlopen', return_value=io.BytesIO(b'invalid-json')):
        try:
            mas.api_json('http://fixture/metadata', operation='CFN MAS onboarding check')
        except mas.Error as failure:
            require(str(failure) == 'CFN MAS onboarding check returned invalid JSON', 'CFN response error is ambiguous')
        else:
            raise AssertionError('Invalid CFN JSON accepted')


WORKER = HEADER + """import argparse,json,os,signal,subprocess,sys,time
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import mas
base,instance,action=Path(sys.argv[2]),sys.argv[3],sys.argv[4]
mas.ROOT=base
state=base/'.local/mas'/instance
def fake_run(args,**kwargs):
    if 'up' in args:
        (state/'helpers').touch()
        if instance=='helper-fail': raise mas.Error('App helper startup failed')
    if 'down' in args: (state/'helpers').unlink(missing_ok=True)
    return subprocess.CompletedProcess(args,0,'','')
mas.run=fake_run
def docker(*args,**kwargs):
    if args==('network','inspect','ioc-testbed'):
        return subprocess.CompletedProcess(args,1 if instance=='missing-network' else 0,'','')
    if args==('pull','--platform','linux/amd64','example/image:1.0'):
        return subprocess.CompletedProcess(args,0,'','')
    raise AssertionError('Unexpected fixture Docker call')
mas.docker=docker
mas.ownership=lambda *a,**k: None
mas.free_ports=lambda *a: None
mas.validate_registration=lambda *a: None
mas.wait_ready=lambda *a: (state/'ready').touch()
mas.proxy_cli.ensure_tool=lambda: {'version':'public-fixture'}
def prepare(args,state):
    record={'version':2,'generation':str(time.time_ns()),'project':'ioc-testbed-mas-'+instance,
            'app_directory':str(base),'compose_file':str(base/'compose.yaml'),'active':False,
            'prepare_services':['api'],'readiness_url':'http://127.0.0.1:8125/custom-check',
            'timeout':5,'helpers_start_attempted':False,'proxy_up_attempted':False,
            'proxy_config':str(state/'proxy-inputs/setup.yaml')}
    images=[{'name':'app','reference':'example/image:1.0','source':'published','image_id':None}]
    return record,{'APP_KEY':'public-'+instance,'CF_ENFORCEMENT_ADDRESS':'cfn.example:9003'}, {'mas_id':instance}, {}, images,'linux/amd64',{}
mas.prepare=prepare
def proxy(action,record,**kwargs):
    marker=state/'enrolled'
    if action=='doctor': return {'ready':instance!='bad-doctor'}
    if action=='compatibility': return {'status':'needs-verification'}
    if action=='proxy-up':
        marker.touch()
        if instance in ('bad-up','bad-up-down'): raise mas.Error('Public startup failed')
        if instance=='early':
            (state/'starting').touch()
            while True: time.sleep(.05)
    if action=='proxy-down':
        if instance in ('bad-down','bad-up-down'): raise mas.Error('Public retirement failed')
        time.sleep(.6)
        marker.unlink(missing_ok=True)
        (state/'retired').touch()
    if action=='status': return {'opaque_public_result':True}
    return {}
mas.proxy=proxy
sys.exit(mas.main([action,'--instance',instance]))
"""

def lifecycle(tb, require):
    with tempfile.TemporaryDirectory(prefix='mas-processes-', dir=tb.ROOT / '.local') as directory:
        base = Path(directory)
        (base / 'compose.yaml').write_text(HEADER + 'services: {}\n')
        local_startup(base, require)
        worker = base / 'worker.py'
        worker.write_text(WORKER)
        command = shlex.join(['uv', 'run', '--no-project', '--no-config', '--no-env-file', '--python', '3.11',
                              'python', str(worker), str(tb.ROOT / 'scripts'), str(base)])
        taskfile = base / 'Taskfile.yml'
        taskfile.write_text(HEADER + 'version: "3"\ntasks:\n  launch:\n    silent: true\n    cmds:\n    - ' +
                            json.dumps(command + ' {{.INSTANCE}} up') + '\n')
        children = []
        try:
            for name in ('one', 'two'):
                process = subprocess.Popen(['task', '--taskfile', taskfile, 'launch', 'INSTANCE=' + name],
                                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
                children.append(process)
            deadline = time.monotonic() + 10
            while not all((base / '.local/mas' / name / 'ready').exists() for name in ('one', 'two')):
                if time.monotonic() > deadline or any(p.poll() is not None for p in children):
                    raise AssertionError('Concurrent MAS fixture did not reach readiness')
                time.sleep(.05)
            first, second = children
            for name, other in [('one', 'two'), ('two', 'one')]:
                env = (base / '.local/mas' / name / 'installation.env').read_text()
                require('public-' + name in env and 'public-' + other not in env, 'Instance handoff credentials crossed')
            duplicate = subprocess.run([sys.executable, '-B', worker, str(tb.ROOT / 'scripts'), str(base), 'two', 'up'],
                                       capture_output=True, text=True, timeout=5)
            require(duplicate.returncode == 1, 'Active instance name could be taken over')
            started = time.monotonic()
            os.killpg(first.pid, signal.SIGINT)
            first.wait(timeout=10)
            require((base / '.local/mas/one/retired').exists(), 'Task returned before SIGINT retirement finished')
            out, err = first.communicate(timeout=10)
            require(time.monotonic() - started >= .5, 'SIGINT returned before bounded cleanup')
            require((base / '.local/mas/one/retired').exists(), 'SIGINT retirement did not finish')
            require(second.poll() is None and (base / '.local/mas/two/enrolled').exists(), 'Stopping A stopped B')
            other_terminal = subprocess.Popen([sys.executable, '-B', worker, str(tb.ROOT / 'scripts'), str(base), 'two', 'down'],
                                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            second.communicate(timeout=10)
            other_terminal.communicate(timeout=10)
            require(second.returncode == 0 and other_terminal.returncode == 0,
                    'Concurrent terminal shutdown reports a spurious foreground lock error')
            again = subprocess.run([sys.executable, '-B', worker, str(tb.ROOT / 'scripts'), str(base), 'one', 'down'],
                                   capture_output=True, text=True, timeout=5)
            require(again.returncode == 0, 'Repeated shutdown was not idempotent')
            require((base / '.local/mas/one/instance.json').exists(), 'Shutdown erased retained native inputs')
            early = subprocess.Popen(['task', '--taskfile', taskfile, 'launch', 'INSTANCE=early'],
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
            children.append(early)
            deadline = time.monotonic() + 10
            while not (base / '.local/mas/early/starting').exists():
                if time.monotonic() > deadline or early.poll() is not None:
                    raise AssertionError('Startup-interrupt fixture did not reach enrollment')
                time.sleep(.05)
            os.killpg(early.pid, signal.SIGINT)
            early.wait(timeout=10)
            require((base / '.local/mas/early/retired').exists(), 'Partial startup returned before retirement finished')
            early.communicate(timeout=5)
            for name, message in [('missing-network', 'task up'), ('bad-up', 'Instance cleanup completed'),
                                  ('helper-fail', 'App helper startup failed'), ('bad-doctor', 'Proxy doctor is not ready')]:
                failure = subprocess.run([sys.executable, '-B', worker, str(tb.ROOT / 'scripts'), str(base), name, 'up'],
                                         capture_output=True, text=True, timeout=5)
                require(failure.returncode == 1 and message in failure.stderr, 'Actionable startup recovery omitted')
            both = subprocess.run([sys.executable, '-B', worker, str(tb.ROOT / 'scripts'), str(base), 'bad-up-down', 'up'],
                                  capture_output=True, text=True, timeout=5)
            require(both.returncode == 1 and 'Public startup failed' in both.stderr and
                    'Public retirement failed' in both.stderr and
                    (base / '.local/mas/bad-up-down/helpers').exists(),
                    'Startup plus cleanup failure must preserve both causes and app helpers')
            require(not (base / '.local/mas/helper-fail/helpers').exists() and
                    not (base / '.local/mas/helper-fail/retired').exists(),
                    'Failure before proxy-up must clean app helpers without Proxy retirement')
            refused = subprocess.Popen(['task', '--taskfile', taskfile, 'launch', 'INSTANCE=bad-down'],
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
            children.append(refused)
            deadline = time.monotonic() + 10
            while not (base / '.local/mas/bad-down/ready').exists():
                if refused.poll() is not None or time.monotonic() > deadline:
                    raise AssertionError('Failed-retirement fixture did not become ready')
                time.sleep(.02)
            os.killpg(refused.pid, signal.SIGINT)
            _, error = refused.communicate(timeout=10)
            require(refused.returncode != 0 and 'Public retirement failed' in error and
                    (base / '.local/mas/bad-down/helpers').exists() and
                    (base / '.local/mas/bad-down/enrolled').exists(),
                    'Failed public retirement must preserve app helpers and report failure')
        finally:
            for process in children:
                if process.poll() is None:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.communicate(timeout=5)


def local_startup(base, require):
    for fail_first in (True, False):
        instance = 'local-first' if fail_first else 'local-recheck'
        state = base / '.local/mas' / instance
        record = {'version': 2, 'generation': 'fixture', 'project': 'ioc-testbed-mas-' + instance,
                  'app_directory': str(base), 'compose_file': str(base / 'compose.yaml'),
                  'active': False, 'proxy_up_attempted': False, 'helpers_start_attempted': False,
                  'prepare_services': ['api'], 'readiness_url': 'http://127.0.0.1:8125/ready',
                  'proxy_config': str(state / 'proxy-inputs/setup.yaml')}
        mas.write_json(state / 'instance.json', record)
        saved = {state / 'instance.json': (state / 'instance.json').read_bytes()}
        for path in (state / 'installation.env', state / 'identities.json', Path(record['proxy_config'])):
            mas.private_write(path, 'FIXTURE=previous\n')
            saved[path] = path.read_bytes()
        images = [{'name': 'proxy', 'reference': 'example/proxy:1.0', 'source': 'published', 'image_id': None},
                  {'name': 'app', 'reference': 'example/local:1.0', 'source': 'local', 'image_id': 'sha256:' + 'a' * 64}]
        prepared = (record, {'CF_ENFORCEMENT_ADDRESS': 'fixture:9003'}, {}, {}, images, 'linux/amd64', {})
        events = []
        inspections = 0

        def docker(*args, **kwargs):
            nonlocal inspections
            events.append(('docker', args))
            if args[:2] == ('image', 'inspect'):
                inspections += 1
                image_id = 'sha256:' + ('b' if fail_first or inspections == 2 else 'a') * 64
                return subprocess.CompletedProcess(args, 0, json.dumps([{'Id': image_id, 'Os': 'linux',
                                                                          'Architecture': 'amd64'}]), '')
            if args in (('network', 'inspect', 'ioc-testbed'),
                        ('pull', '--platform', 'linux/amd64', 'example/proxy:1.0')):
                return subprocess.CompletedProcess(args, 0, '', '')
            raise AssertionError('Unexpected Docker operation during local startup')

        real_write = mas.private_write

        def write(path, content):
            events.append(('write', Path(path).name))
            real_write(path, content)

        def ensure_tool():
            events.append(('ensure_tool',))
            return {'version': 'public-fixture'}

        def preflight(*args):
            events.append(('preflight',))

        with mock.patch.object(mas, 'ROOT', base), mock.patch.object(mas, 'prepare', return_value=prepared), \
                mock.patch.object(mas, 'docker', side_effect=docker), \
                mock.patch.object(mas, 'private_write', side_effect=write), \
                mock.patch.object(mas.proxy_cli, 'ensure_tool', side_effect=ensure_tool), \
                mock.patch.object(mas, 'preflight', side_effect=preflight), \
                mock.patch.object(mas, 'ownership'), mock.patch.object(mas, 'free_ports'), \
                mock.patch.object(mas, 'validate_registration'), mock.patch.object(mas, 'run') as helper, \
                mock.patch.object(mas, 'proxy') as proxy, contextlib.redirect_stdout(io.StringIO()):
            try:
                mas.up(argparse.Namespace(instance=instance))
            except mas.Error as error:
                require('Local image ID mismatch: app' in str(error), 'Local startup failure was obscured')
            else:
                raise AssertionError('Local image mismatch reached activation')
            helper.assert_not_called()
            proxy.assert_not_called()
        inspect = ('docker', ('image', 'inspect', 'example/local:1.0'))
        if fail_first:
            require(events == [inspect] and all(path.read_bytes() == content for path, content in saved.items()),
                    'First local failure must precede tool/preflight/pulls and leave all saved inputs unchanged')
        else:
            require(events[0] == inspect and inspections == 2 and
                    events.index(('ensure_tool',)) < events.index(('write', 'identities.json')) <
                    events.index(('preflight',)) <
                    events.index(('docker', ('pull', '--platform', 'linux/amd64', 'example/proxy:1.0'))) <
                    events.index(inspect, 1), 'Local acquisition recheck did not follow preflight/published pulls')
