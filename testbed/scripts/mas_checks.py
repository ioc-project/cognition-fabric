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


def fixtures(tb, base, versions):
    app = tb.ROOT / 'samples/mas/noa-a2a'
    first = base / 'first.env'
    first.write_text("AI_GATEWAY_BASE_URL=https://models.example.invalid/v1\n"
                     "AI_GATEWAY_API_KEY='public-A-$literal#key'\nNOA_LLM_MODEL=public-model\n")
    identity = json.loads((app / 'identities.example.json').read_text())
    identity['mas_id'] = '11111111-1111-4111-8111-111111111111'
    for item in identity['workloads']:
        item['workload_ref'] = item['workload_ref'].replace('trip-one', 'fixture-one')
        if item['kind'] == 'mcp_server':
            item['mcp_server_id'] = '33333333-3333-4333-8333-333333333333'
    identity_file = base / 'first-identities.json'
    identity_file.write_text(json.dumps(identity))
    args = arguments(app, 'fixture-one', first, identity_file, ['NOA_API_PORT=18251'])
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
    networks: [private]
networks:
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
    (tb.ROOT / '.local').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='mas-fixtures-', dir=tb.ROOT / '.local') as directory:
        base = Path(directory)
        first, second = fixtures(tb, base, versions)
        env = {'IOC_TESTBED__INTERNAL_MAS_METADATA': json.dumps({'images': versions}),
               'AI_GATEWAY_API_KEY': 'ambient-credential-must-not-enter',
               'NOA_LLM_MODEL': 'ambient-model-must-not-enter',
               'COMPOSE_FILE': 'foreign-compose.yaml'}
        with mock.patch.dict(os.environ, env), mock.patch.object(mas, 'native_platform', return_value='linux/arm64'):
            results = [mas.prepare(args, base / args.instance) for args in (first, second)]
        a, b = results
        require(a[1]['AI_GATEWAY_API_KEY'] == 'public-A-$literal#key' and
                a[1]['NOA_LLM_MODEL'] == 'public-model', 'Native values or literal dollars changed')
        require('AI_GATEWAY_API_KEY' not in b[1] and 'SUPPORT_AUTH_TOKEN' not in a[1], 'App credentials leaked')
        require(a[0]['readiness_url'] == 'http://127.0.0.1:18251/ready' and
                b[0]['readiness_url'] == 'http://127.0.0.1:18252/custom-check', 'Declarative readiness/port selection')
        require(a[3]['services']['noa-moderator']['environment']['AI_GATEWAY_API_KEY'] ==
                a[1]['AI_GATEWAY_API_KEY'].replace('$', '$$'),
                'Rendered Compose altered native credential')
        require(a[3]['services']['noa-moderator']['platform'] == 'linux/arm64', 'Native app platform')
        require(a[3]['services']['noa-mcp']['environment']['OTLP_HTTP_ENDPOINT'] == 'http://noa-otlp-relay:4318',
                'MCP telemetry can resolve a relay from another instance')
        relay = a[3]['services']['telemetry-relay']['networks']
        require('noa-otlp-relay' in relay['default'].get('aliases', []) and
                'noa-otlp-relay' not in relay['platform'].get('aliases', []), 'Relay alias is not instance-private')
        noa_subnets = network_capacity(a[3], require)
        override = mas.run(mas.compose_args(a[0], tb.ROOT / 'scripts/empty.env') + ['config', '--format', 'json'],
                           values={**a[1], 'NOA_NETWORK_PREFIX': '10.203.1'})
        other_subnets = network_capacity(json.loads(override.stdout), require)
        require(all(not first.overlaps(second) for first in noa_subnets for second in other_subnets),
                'Different NOA network prefixes must give simultaneous instances disjoint subnets')
        require(b[3]['services']['worker']['environment']['KEY'] == 'public-B-key', 'Second native schema')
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
        shutil.copytree(tb.ROOT / 'samples/mas/noa-a2a', target,
                        ignore=shutil.ignore_patterns('.env', '*.env', '.env.*', 'private', '__pycache__'))
        relocated = arguments(target, first.instance, first.env_file, first.identity_file)
        with mock.patch.dict(os.environ, env), mock.patch.object(mas, 'native_platform', return_value='linux/arm64'):
            relocated_model = mas.prepare(relocated, base / 'relocated-state')[3]
        require(relocated_model['services']['noa-moderator']['image'] == a[3]['services']['noa-moderator']['image'],
                'Relocated app uses an outside source dependency')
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
        with tempfile.TemporaryDirectory(prefix='mas-bytecode-', dir=tb.ROOT / 'samples/mas') as generated:
            cache = Path(generated) / '__pycache__'
            cache.mkdir()
            (cache / 'fixture.pyc').write_bytes(b'\xff\x00generated bytecode')
            tb.static_check({}, include_samples=True)
        ignore_rules = (tb.ROOT / '.gitignore').read_text().splitlines()
        require('*.env' in ignore_rules and '!scripts/empty.env' in ignore_rules and
                ignore_rules.index('!scripts/empty.env') > ignore_rules.index('*.env'),
                'Required empty.env exception must follow the instance dotenv ignore rule')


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
        require(subnet.version == 4 and subnet.prefixlen == 29, 'NOA-owned networks must use /29 allocations')
        endpoints = [service for service in model['services'].values()
                     if not service.get('network_mode') and name in service.get('networks', {})]
        require(len(endpoints) <= subnet.num_addresses - 3, 'NOA network lacks capacity for declared containers')
        subnets.append(subnet)
    require(len(subnets) == 7 and all(not first.overlaps(second) for index, first in enumerate(subnets)
                                    for second in subnets[index + 1:]), 'NOA needs seven distinct small subnets')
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
mas.docker=lambda *a,**k: subprocess.CompletedProcess(a,1 if instance=='missing-network' and a[:2]==('network','inspect') else 0,'','')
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
    return record,{'APP_KEY':'public-'+instance,'CF_ENFORCEMENT_ADDRESS':'cfn.example:9003'}, {'mas_id':instance}, {}, ['example/image:1.0'],'linux/amd64',{}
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
