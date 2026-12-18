# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

"""Run independent Docker MAS instances from Compose and canonical identity data."""

import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit
import uuid

from configuration import PLACEHOLDER, is_secret_setting
from literal_env import load as read_literal_environment
import proxy_cli
from testbed import ROOT, Error, contained

PROXY_IMAGES = {
    'proxy-sidecar': 'SIDECAR_IMAGE', 'proxy-wasm': 'TRACEPARENT_WASM_IMAGE',
    'proxy-operator': 'OPERATOR_DOCKER_IMAGE', 'proxy-mcp-guard': 'MCP_GUARD_IMAGE',
    'proxy-envoy': 'ENVOY_IMAGE',
}
PUBLIC_LIFECYCLE_TIMEOUT = 600
PUBLIC_INSPECTION_TIMEOUT = 90
TRANSPORT_KEYS = proxy_cli.TRANSPORT_KEYS
PROXY_DEFAULTS = {
    'CF_ENFORCEMENT_ADDRESS': 'ioc-testbed-cfn:9003',
    'CF_ENFORCEMENT_ALLOW_PLAINTEXT': 'true', 'CF_ENFORCEMENT_TIMEOUT': '2s',
    'ENFORCEMENT_FAILURE_POSTURE': 'fail_closed', 'MAX_MEDIATED_BODY_BYTES': '1048576',
    'AUDIT_CAPTURE_MAX_BYTES': '65536', 'AUDIT_REDACT_PATTERNS': '[]',
    'AUDIT_QUEUE_CAPACITY': '256', 'AUDIT_RPC_TIMEOUT': '2s',
}


class InstanceError(Error):
    pass


def operational_environment():
    return proxy_cli.environment()


def run(args, *, values=None, capture=True, check=True, timeout=30):
    result = proxy_cli.execute(args, cwd=ROOT, timeout=timeout, values=values, capture=capture)
    if check and result.returncode:
        # Compose and Docker stderr can contain rendered application credentials.
        raise Error(f'MAS {args[0]} operation failed (exit {result.returncode}); '
                    'check the selected app configuration and README.md')
    return result


def docker(*args, **kwargs):
    return run(['docker', *args], **kwargs)


def document(path):
    try:
        if path.stat().st_size > 2_000_000:
            raise Error('MAS configuration file is too large')
        value = json.loads(path.read_text())
        if not isinstance(value, dict):
            raise Error('MAS configuration must be a JSON object')
        return value
    except (OSError, ValueError):
        raise Error(f'Cannot read MAS JSON configuration: {path.name}') from None


def private_write(path, text):
    path = contained(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path.parent, 0o700)
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def write_json(path, value):
    private_write(path, json.dumps(value, indent=2) + '\n')


def write_environment(path, values):
    private_write(path, ''.join(f'{key}={json.dumps(value, ensure_ascii=False)}\n' for key, value in sorted(values.items())))


def load_dotenv(path):
    path = contained(path)
    try:
        return read_literal_environment(path)
    except (OSError, ValueError):
        raise Error('Invalid app dotenv; check quoting in the selected file') from None


def yaml_document(path):
    result = run(['task', '--dir', ROOT, '--silent', '_mas_yaml'],
                 values={'IOC_TESTBED__INTERNAL_MAS_YAML_SOURCE': str(path)})
    return json.loads(result.stdout)


def yaml_versions(path):
    return yaml_document(path)['images']


def validate_source(value):
    if not isinstance(value, dict) or not isinstance(value.get('services'), dict):
        raise Error('MAS Compose source must declare services')
    if 'include' in value or any(set(service) & {'build', 'extends', 'env_file'}
                               for service in value['services'].values()):
        raise Error('MAS recipes must use prebuilt images and explicit environments without source includes')


def image_references(entries, values, *, allow_local=False):
    result = {}
    for name, item in entries.items():
        source = item.get('source', 'published')
        if not isinstance(source, str) or source not in ('published', 'local'):
            raise Error(f'Image source must be published or local: {name}')
        if source == 'local':
            if not allow_local:
                raise Error(f'Local images are allowed only in app versions: {name}')
            image_id = item.get('image_id')
            if not isinstance(image_id, str) or not re.fullmatch(r'sha256:[0-9a-f]{64}', image_id):
                raise Error(f'Local image requires image_id as sha256:<64 lowercase hex digits>: {name}')
        elif 'image_id' in item:
            raise Error(f'Published image must not declare image_id: {name}')
        tag = str(values.get(item['tag_variable']) or item['tag'])
        ref = values.get(item['image_variable']) or f'{item["repository"]}:{tag}'
        leaf = ref.rsplit('/', 1)[-1]
        if (not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:/@+-]*', ref)
                or ':' not in leaf or leaf.rsplit(':', 1)[-1] in ('latest', 'main', 'dev')):
            raise Error(f'Explicit image version required: {name}')
        result[name] = ref
    return result


def acquisition_records(*catalogues):
    result = {}
    for entries, references in catalogues:
        for name, reference in references.items():
            item = entries[name]
            record = {'name': name, 'reference': reference, 'source': item.get('source', 'published'),
                      'image_id': item.get('image_id')}
            previous = result.get(reference)
            if previous and (previous['source'], previous['image_id']) != (record['source'], record['image_id']):
                raise Error(f'Conflicting image source or image_id for entries: {previous["name"]}, {name}')
            result.setdefault(reference, record)
    return list(result.values())


def verify_local_image(image, platform):
    name = image['name']
    result = docker('image', 'inspect', image['reference'], check=False, timeout=30)
    if result.returncode:
        raise Error(f'Local image unavailable: {name}; build/load it into the current Docker context before launch')
    try:
        data = json.loads(result.stdout)
        if not isinstance(data, list) or len(data) != 1 or not isinstance(data[0], dict):
            raise ValueError()
        data = data[0]
        if (not isinstance(data.get('Id'), str) or not re.fullmatch(r'sha256:[0-9a-f]{64}', data['Id'])
                or any(not isinstance(data.get(key), str) or not data[key] for key in ('Os', 'Architecture'))):
            raise ValueError()
    except (ValueError, TypeError):
        raise Error(f'Invalid Docker image inspect response for local image: {name}') from None
    if data['Id'] != image['image_id']:
        raise Error(f'Local image ID mismatch: {name}; inspect the image and explicitly update its image_id if intended')
    if data['Os'] + '/' + data['Architecture'] != platform:
        raise Error(f'Local image platform mismatch: {name}; build/load it for {platform}')


def qualify_local_images(images, model, platform):
    local = {image['reference'] for image in images if image['source'] == 'local'}
    for name, service in model.get('services', {}).items():
        if (service.get('image') in local and 'pull_policy' in service
                and service['pull_policy'] not in ('missing', 'never')):
            raise Error(f'Local image service requires pull_policy missing, never or omitted: {name}')
    for image in images:
        if image['source'] == 'local':
            verify_local_image(image, platform)


def acquire_images(images, platform):
    for image in images:
        if image['source'] == 'local':
            verify_local_image(image, platform)
        else:
            docker('pull', '--platform', platform, image['reference'], capture=False, timeout=600)


def native_platform():
    value = docker('info', '--format', '{{.OSType}}/{{.Architecture}}').stdout.strip()
    value = {'linux/aarch64': 'linux/arm64', 'linux/x86_64': 'linux/amd64'}.get(value, value)
    if value not in ('linux/amd64', 'linux/arm64'):
        raise Error('MAS runtime requires a Linux amd64 or arm64 Docker daemon')
    return value


def instance_paths(instance):
    if not re.fullmatch(r'[a-z][a-z0-9-]{0,47}', instance):
        raise Error('Instance names must use 1–48 lowercase letters, digits or hyphens, starting with a letter')
    expected = ROOT / '.local/mas' / instance
    state = contained(expected)
    if state != expected:
        raise Error('MAS instance state must not alias another directory through symlinks')
    return 'ioc-testbed-mas-' + instance, state


@contextmanager
def instance_lock(state, *, wait=0):
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(state, 0o700)
    with contained(state / 'launcher.lock').open('a') as stream:
        os.fchmod(stream.fileno(), 0o600)
        deadline = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise Error('This MAS instance has another launcher operation in progress') from None
                time.sleep(.1)
        yield


def app_path(app, value, *, exists=True):
    if not isinstance(value, str) or not value:
        raise Error('App file references must be nonempty strings')
    return contained(app / value, exists=exists)


def load_app(args):
    if not args.app:
        raise Error('Launch requires --app pointing to a MAS app bundle directory')
    app = contained(args.app)
    spec = document(app_path(app, 'mas.json'))
    allowed = {'version', 'compose_file', 'identity_file', 'versions_file', 'prepare_services',
               'readiness', 'trusted_ingress_peers', 'cfn_url', 'proxy_environment',
               'platform_variables', 'application_id', 'management_url', 'scope_url'}
    if spec.get('version') != 1 or set(spec) - allowed:
        raise Error('Unsupported MAS descriptor fields or version; see README.md')
    for field in ('compose_file', 'versions_file', 'identity_file'):
        app_path(app, spec[field], exists=field != 'identity_file')
    values = load_dotenv(contained(args.env_file, exists=True) if args.env_file else app / '.env')
    for override in args.settings:
        key, separator, value = override.partition('=')
        if not separator:
            raise Error('--set requires KEY=VALUE')
        values[key] = value
    protected = set(TRANSPORT_KEYS) | set(PROXY_IMAGES.values()) | set(PROXY_DEFAULTS)
    for key, value in values.items():
        if (not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', key) or key in protected
                or key.startswith(('COMPOSE_', 'RUNTIME_', 'DOCKER_', 'PYTHON', 'OPERATOR_'))):
            raise Error(f'App configuration cannot override launcher controls: {key}')
        if any(ord(char) < 32 and char not in '\n\r\t' for char in value):
            raise Error(f'Unsupported control character in app setting: {key}')
        if is_secret_setting(key.upper()) and (not value.strip() or PLACEHOLDER.fullmatch(value.strip())):
            raise Error(f'Set a non-placeholder credential in the app configuration: {key}')
    identity_path = contained(args.identity_file, exists=True) if args.identity_file else app_path(app, spec['identity_file'])
    return app, spec, values, document(identity_path)


def validate_identity(identity, project, model):
    try:
        uuid.UUID(identity['mas_id'])
        if not isinstance(identity.get('workspace'), str) or not identity['workspace']:
            raise ValueError()
        workloads = identity['workloads']
        if not isinstance(workloads, list) or not workloads:
            raise ValueError()
        seen = set()
        for item in workloads:
            prefix = f'compose:{project}/service:'
            ref = item['workload_ref']
            if not isinstance(ref, str) or not ref.startswith(prefix) or ref in seen:
                raise ValueError()
            service = ref[len(prefix):]
            if service not in model['services']:
                raise ValueError()
            seen.add(ref)
            if item['kind'] == 'agent':
                if not isinstance(item['agent_id'], str) or not item['agent_id']:
                    raise ValueError()
                for network in model['services'][service].get('networks', {}):
                    if model.get('networks', {}).get(network, {}).get('external'):
                        raise Error('Mapped agents must use private mediated networks')
            elif item['kind'] == 'mcp_server':
                uuid.UUID(item['mcp_server_id'])
            else:
                raise ValueError()
        for item in identity.get('external_destinations', []):
            if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', item['setting']) or not item['agent_id']:
                raise ValueError()
    except (KeyError, ValueError, TypeError, AttributeError):
        raise Error('Invalid canonical identity mapping; check UUIDs and the instance project/service references') from None


def api_json(url, *, operation='Public CFN API'):
    try:
        with urllib.request.urlopen(url, timeout=3) as response:
            value = json.loads(response.read(2_000_001))
            if not isinstance(value, dict):
                raise ValueError()
            return value
    except urllib.error.HTTPError as error:
        status = error.code
        error.close()
        raise Error(f'{operation} returned HTTP {status}; check the app cfn_url and task status') from None
    except (OSError, http.client.HTTPException):
        raise Error(f'{operation} unavailable; check the app cfn_url and task status') from None
    except ValueError:
        raise Error(f'{operation} returned invalid JSON') from None


def validate_registration(spec, identity):
    base = spec.get('cfn_url', 'http://127.0.0.1:9002').rstrip('/')
    if not base.startswith(('http://', 'https://')):
        raise Error('cfn_url must be an HTTP(S) URL')
    api_json(base + '/api/internal/diagnostics/health', operation='CFN health check')
    mas = api_json(base + '/api/multi-agentic-systems/' + identity['mas_id'] + '?metadata=true',
                   operation='CFN MAS onboarding check')
    agents = {item.get('agent_id') for item in mas.get('agents') or []}
    servers = {item.get('id') for item in mas.get('mcp_servers') or []}
    for item in identity['workloads']:
        key = 'agent_id' if item['kind'] == 'agent' else 'mcp_server_id'
        if item[key] not in (agents if key == 'agent_id' else servers):
            raise Error('Canonical mapped agent/MCP identity is absent from the onboarded MAS')
    if spec.get('application_id') and mas.get('application_id') != spec['application_id']:
        raise Error('Onboarded MAS application_id does not match the app descriptor tracing identity')


def compose_args(record, env_file):
    return ['docker', 'compose', '--project-directory', record['app_directory'],
            '--project-name', record['project'], '--env-file', str(env_file),
            '-f', record['compose_file'], '--profile', 'envoy']


def ownership(project, app, *, stopped=False):
    ids = docker('ps', '-aq', '--filter', 'label=com.docker.compose.project=' + project).stdout.split()
    if not ids:
        return
    projection = ('{"directory":{{json (index .Config.Labels "com.docker.compose.project.working_dir")}},'
                  '"running":{{json .State.Running}}}')
    rows = docker('inspect', '--format', projection, *ids).stdout.splitlines()
    for line in rows:
        item = json.loads(line)
        if item['directory'] != str(app):
            raise Error('MAS project is owned by another checkout/workflow')
        if stopped and item['running']:
            raise Error('MAS instance is already running; stop the named instance before restarting')


def validate_model(model):
    for kind in ('configs', 'secrets'):
        for item in model.get(kind, {}).values():
            if item.get('file'):
                contained(item['file'], exists=True)
    for item in model.get('volumes', {}).values():
        if item and (item.get('driver_opts') or item.get('driver') not in (None, 'local')):
            raise Error('MAS named volumes must not use host-bind or custom driver options')
    for service in model['services'].values():
        if service.get('build') or service.get('container_name'):
            raise Error('MAS services require prebuilt images and project-scoped container names')
        if service.get('network_mode', '').startswith(('host', 'container:')):
            raise Error('MAS services cannot join host or foreign container network namespaces')
        if service.get('volumes_from'):
            raise Error('MAS services must declare contained mounts instead of inheriting container filesystems')
        image_references({'service': {'repository': '', 'tag': 'unused', 'tag_variable': '_',
                                     'image_variable': 'image'}}, {'image': service.get('image', '')})
        for mount in service.get('volumes', []):
            if mount.get('type') == 'bind':
                if not contained(mount['source']).exists():
                    raise Error('MAS bind source must be an existing contained file/directory')
        for port in service.get('ports', []):
            if port.get('published') and port.get('host_ip') not in ('127.0.0.1', '::1'):
                raise Error('MAS published ports must bind to loopback')


def readiness_url(spec, model):
    ready = spec['readiness']
    ports = model['services'][ready['service']].get('ports', [])
    selected = [p for p in ports if str(p['target']) == str(ready['port']) and p.get('published')]
    if len(selected) != 1 or not str(ready['path']).startswith('/'):
        raise Error('Readiness must identify one published service port and an HTTP path')
    port = selected[0]
    host = '[::1]' if port.get('host_ip') == '::1' else '127.0.0.1'
    return f'http://{host}:{int(port["published"])}{ready["path"]}'


def free_ports(model):
    for service in model['services'].values():
        for port in service.get('ports', []):
            if not port.get('published'):
                continue
            family = socket.AF_INET6 if port.get('host_ip') == '::1' else socket.AF_INET
            try:
                with socket.socket(family) as listener:
                    listener.bind((port.get('host_ip') or '127.0.0.1', int(port['published'])))
            except OSError:
                raise Error('A selected MAS host port is occupied; configure a free port in this app instance') from None


def proxy(action, record, *, arguments=()):
    timeout = PUBLIC_LIFECYCLE_TIMEOUT if action in ('proxy-up', 'proxy-down') else PUBLIC_INSPECTION_TIMEOUT
    return proxy_cli.call(record['tool'], record['proxy_config'], action,
                          arguments=arguments, timeout=timeout)


def read_record(state):
    record = document(contained(state / 'instance.json', exists=True))
    expected, _ = instance_paths(state.name)
    if record.get('version') != 2 or record.get('project') != expected:
        raise Error('Unsupported MAS instance metadata format or installation scope')
    contained(record['app_directory'])
    contained(record['compose_file'], exists=True)
    if contained(record['proxy_config']) != state / 'proxy-inputs/setup.yaml':
        raise Error('Saved MAS public CLI configuration is outside its instance scope')
    return record


def validate_prerequisites(helpers, identity, model):
    if not isinstance(helpers, list) or any(x not in model['services'] for x in helpers):
        raise Error('prepare_services must list existing helper services')
    mapped = {item['workload_ref'].split('/service:', 1)[1] for item in identity['workloads']}
    if mapped & set(helpers):
        raise Error('Mapped workloads must be activated by the Proxy controller, not prepare_services')
    prerequisites = set(helpers)
    pending = list(helpers)
    while pending:
        service = model['services'][pending.pop()]
        dependencies = set(service.get('depends_on', {}))
        dependencies.update(link.split(':', 1)[0] for link in service.get('links', []))
        for field in ('network_mode', 'ipc', 'pid'):
            mode = service.get(field, '')
            if mode.startswith('service:'):
                dependencies.add(mode.removeprefix('service:'))
        if dependencies & mapped:
            raise Error('Helper service dependencies must not start mapped workloads before enrollment')
        pending.extend(dependencies - prerequisites)
        prerequisites.update(dependencies)


def prepare(args, state):
    app, spec, values, identity = load_app(args)
    validate_source(yaml_document(app_path(app, spec['compose_file'])))
    project, _ = instance_paths(args.instance)
    shared = json.loads(os.environ['IOC_TESTBED__INTERNAL_MAS_METADATA'])['images']
    shared = {key: shared[key] for key in PROXY_IMAGES}
    app_versions = yaml_versions(app_path(app, spec['versions_file']))
    shared_images = image_references(shared, values)
    app_images = image_references(app_versions, values, allow_local=True)
    images = acquisition_records((shared, shared_images), (app_versions, app_images))
    if shared_images['proxy-envoy'] != 'envoyproxy/envoy:contrib-v1.38.0':
        raise Error('ioc-proxy-cli 0.8.2 supports only envoyproxy/envoy:contrib-v1.38.0; '
                    'remove the different Envoy image/tag override')
    platform = native_platform()
    for key in spec.get('platform_variables', []):
        if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', key):
            raise Error('Invalid platform variable in app descriptor')
        values[key] = platform
    for key, ref in app_images.items():
        values[app_versions[key]['image_variable']] = ref
    proxy = {**PROXY_DEFAULTS, **spec.get('proxy_environment', {})}
    if set(proxy) != set(PROXY_DEFAULTS) or any(not isinstance(v, str) for v in proxy.values()):
        raise Error('Unsupported Proxy configuration field/value')
    if proxy['ENFORCEMENT_FAILURE_POSTURE'] != 'fail_closed':
        raise Error('The MAS runtime requires fail_closed enforcement')
    values.update(proxy)
    values.update({PROXY_IMAGES[key]: ref for key, ref in shared_images.items()})
    values.update(COMPOSE_ENV_FILES='', ENFORCEMENT_PLATFORM=platform,
                  RUNTIME_ENVOY_TRUSTED_INGRESS_PEERS=json.dumps(spec.get('trusted_ingress_peers', {})))
    for destination in identity.get('external_destinations', []):
        if not values.get(destination['setting']):
            raise Error('Missing native app setting referenced by external_destinations')
    record = {'version': 2, 'generation': str(uuid.uuid4()), 'project': project, 'app_directory': str(app),
              'compose_file': str(app_path(app, spec['compose_file'])), 'active': False,
              'timeout': args.timeout, 'helpers_start_attempted': False, 'proxy_up_attempted': False,
              'proxy_config': str(state / 'proxy-inputs/setup.yaml')}
    # Never publish rendered Compose or provider credentials to the terminal.
    result = run(compose_args(record, ROOT / 'scripts/empty.env') +
                 ['config', '--format', 'json'], values=values, check=False)
    if result.returncode:
        missing = sorted(set(re.findall(r'required variable ([A-Za-z_][A-Za-z0-9_]*) is missing a value', result.stderr)))
        if missing:
            raise Error('Missing native app setting(s): ' + ', '.join(missing))
        raise Error('Native app Compose configuration is invalid; check the selected app settings and recipe')
    model = json.loads(result.stdout)
    validate_model(model)
    validate_identity(identity, project, model)
    ready = readiness_url(spec, model)
    helpers = spec.get('prepare_services', [])
    validate_prerequisites(helpers, identity, model)
    record.update(readiness_url=ready, prepare_services=helpers)
    return record, values, identity, model, images, platform, spec


def public_config(record, values, spec, state):
    name = state.name
    # Public CLI validation limits installation names to 40 characters.
    if len(name) > 40:
        name = name[:27].rstrip('-') + '-' + hashlib.sha256(name.encode()).hexdigest()[:12]
    return {
        'schema_version': 1, 'name': name, 'adapter': 'envoy', 'infra': 'docker-compose',
        'state_directory': str(state / 'proxy-state'),
        'platform': {'mode': 'external', 'management_url': spec.get('management_url', 'http://127.0.0.1:9000'),
                     'oxp_url': spec.get('scope_url', 'http://127.0.0.1:8081'),
                     'cf_address': values['CF_ENFORCEMENT_ADDRESS']},
        'mas': {'mode': 'existing', 'identity_file': str(state / 'identities.json')},
        'ce': {'mode': 'none'},
        'proxy': {'images': 'local', 'project': record['project'], 'compose_files': [record['compose_file']],
                  'env_file': str(state / 'installation.env'),
                  'check_compatibility': True},
    }


def preflight(record):
    doctor = proxy('doctor', record)
    if not isinstance(doctor, dict) or doctor.get('ready') is not True:
        raise Error('Proxy doctor is not ready; check the selected app inputs and required tools')
    compatibility = proxy('compatibility', record)
    if not isinstance(compatibility, dict) or compatibility.get('status') != 'needs-verification':
        raise Error('Proxy compatibility did not accept the app inputs; inspect public CLI diagnostics')
    proxy('plan', record, arguments=['--action', 'proxy-up'])


def wait_ready(url, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                if response.status == 200:
                    return
        except (OSError, ValueError):
            pass
        time.sleep(0.5)
    raise Error('MAS application did not become ready before timeout')


def stop_instance(state):
    record = read_record(state)
    values = load_dotenv(state / 'installation.env')
    if record['proxy_up_attempted']:
        proxy('proxy-down', record)
        record['proxy_up_attempted'] = False
        record['helpers_start_attempted'] = True
        record['active'] = False
        write_json(state / 'instance.json', record)
    if record['helpers_start_attempted']:
        ownership(record['project'], record['app_directory'])
        run(compose_args(record, state / 'installation.env') + ['down'], values=values, timeout=180)
        record['helpers_start_attempted'] = False
    record['active'] = False
    write_json(state / 'instance.json', record)
    print(f'{state.name}: app stopped; Proxy-owned resources follow upstream retention', flush=True)


@contextmanager
def retirement_signals():
    previous = {sig: signal.signal(sig, signal.SIG_IGN) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        yield
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def recovery_error(instance, cause=None):
    if isinstance(cause, InstanceError):
        return cause
    detail = str(cause) + '. ' if isinstance(cause, Error) else ''
    return InstanceError(detail + f'MAS startup/cleanup incomplete. Inspect task mas:status -- --instance {instance}; '
                 f'task proxy:logs -- --instance {instance}; '
                 f'task mas:down -- --instance {instance}. '
                 'See README.md#mas-troubleshooting')


def retire_instance(state):
    with retirement_signals():
        try:
            stop_instance(state)
        except (Error, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
            raise recovery_error(state.name, error) from None


def up(args):
    _, state = instance_paths(args.instance)
    with instance_lock(state):
        if (state / 'instance.json').is_file():
            previous = read_record(state)
            if previous['active'] or previous['proxy_up_attempted'] or previous['helpers_start_attempted']:
                raise Error('MAS instance has an unfinished run; use mas:down with this instance before restarting')
        record, values, identity, model, images, platform, spec = prepare(args, state)
        qualify_local_images(images, model, platform)
        ownership(record['project'], record['app_directory'], stopped=True)
        free_ports(model)
        if docker('network', 'inspect', 'ioc-testbed', check=False).returncode:
            raise Error('Shared network ioc-testbed is unavailable; start the configured platform with task up')
        validate_registration(spec, identity)
        record['tool'] = proxy_cli.ensure_tool()
        write_json(state / 'identities.json', identity)
        write_environment(state / 'installation.env', values)
        write_json(Path(record['proxy_config']), public_config(record, values, spec, state))
        write_json(state / 'instance.json', record)
        preflight(record)
        try:
            acquire_images(images, platform)
            if record['prepare_services']:
                record['helpers_start_attempted'] = True
                write_json(state / 'instance.json', record)
                run(compose_args(record, state / 'installation.env') +
                    ['up', '-d', '--no-build', '--pull', 'never', *record['prepare_services']],
                    values=values, capture=False, timeout=180)
            record['proxy_up_attempted'] = True
            write_json(state / 'instance.json', record)
            proxy('proxy-up', record)
            wait_ready(record['readiness_url'], args.timeout)
            record['active'] = True
            write_json(state / 'instance.json', record)
            print(f'{args.instance}: ready at {record["readiness_url"]}; Ctrl+C stops this instance', flush=True)
        except KeyboardInterrupt:
            retire_instance(state)
            return
        except (Error, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
            startup = str(error) if isinstance(error, Error) else 'MAS startup operation failed'
            try:
                retire_instance(state)
            except Error as cleanup:
                raise InstanceError(startup + '. Cleanup also failed: ' + str(cleanup)) from None
            raise Error(startup + '. Instance cleanup completed; correct the startup error and retry') from None
    # Release the startup lock so a second terminal can stop this instance.
    try:
        while True:
            time.sleep(.5)
            current = read_record(state)
            if current['generation'] != record['generation'] or not current['active']:
                return
    except KeyboardInterrupt:
        pass
    finally:
        with retirement_signals():
            try:
                with instance_lock(state, wait=1200):
                    current = read_record(state)
                    # Another terminal may already have retired/restarted this name.
                    if current['generation'] == record['generation'] and current['active']:
                        retire_instance(state)
            except (Error, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
                raise recovery_error(state.name, error) from None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('up', 'status', 'logs', 'down', 'yaml-source', 'yaml-json'))
    parser.add_argument('--app')
    parser.add_argument('--instance')
    parser.add_argument('--env-file')
    parser.add_argument('--identity-file')
    parser.add_argument('--set', dest='settings', action='append', default=[])
    parser.add_argument('--timeout', type=int, default=180, help='App readiness wait only (1–600 seconds)')
    parser.add_argument('--tail', type=int, default=100, help='Public Proxy log snapshot size (1–10000)')
    try:
        forwarded = json.loads(os.environ.get('IOC_TESTBED__INTERNAL_MAS_ARGUMENTS', '[]'))
        if forwarded is None:
            forwarded = []
        if not isinstance(forwarded, list) or any(not isinstance(item, str) for item in forwarded):
            raise ValueError()
    except (ValueError, TypeError):
        parser.error('Invalid internal argument handoff')
    args = parser.parse_args(sys.argv[1:] + forwarded if argv is None else argv)
    try:
        if args.action == 'yaml-source':
            path = contained(os.environ['IOC_TESTBED__INTERNAL_MAS_YAML_SOURCE'], exists=True)
            if path.suffix not in ('.yaml', '.yml'):
                raise Error('Expected an app YAML source')
            print(path.read_text())
            return 0
        if args.action == 'yaml-json':
            print(os.environ['IOC_TESTBED__INTERNAL_MAS_YAML_JSON'])
            return 0
        if not args.instance or not 1 <= args.timeout <= 600 or not 1 <= args.tail <= 10000:
            raise Error('Provide --instance, a timeout from 1 to 600 seconds and a tail from 1 to 10000')
        _, state = instance_paths(args.instance)
        if args.action == 'up':
            def terminate(signum, frame):
                raise KeyboardInterrupt()
            signal.signal(signal.SIGTERM, terminate)
            up(args)
        elif not (state / 'instance.json').is_file():
            print(f'{args.instance}: not started')
        elif args.action == 'down':
            with instance_lock(state):
                retire_instance(state)
        else:
            record = read_record(state)
            if args.action == 'logs':
                output = proxy('logs', record, arguments=['--component', 'proxy', '--tail', str(args.tail)])
                print(json.dumps(output, indent=2))
            else:
                status = proxy('status', record)
                location = urlsplit(record['readiness_url'])
                print(json.dumps({'instance': args.instance, 'project': record['project'],
                                  'url': f'{location.scheme}://{location.netloc}', 'proxy': status}, indent=2))
        return 0
    except KeyboardInterrupt:
        return 130
    except (Error, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        error = sys.exc_info()[1]
        print('mas: ' + (str(error) if isinstance(error, Error) else
                        'Operation failed; inspect instance configuration and README.md'), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
