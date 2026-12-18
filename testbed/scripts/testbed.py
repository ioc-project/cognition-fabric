# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

"""Published-image Compose testbed. Task provides native YAML and dotenv parsing."""

import errno
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import socket
import shlex
import sys
import tempfile
import time
from urllib.parse import urlsplit

from console import colorize
from configuration import (is_secret_setting, required_settings, validate_spec, configuration_issues,
                           issue_details, report_configuration)

ROOT = Path(__file__).resolve().parents[1]
PROJECT = 'ioc-testbed'
ACTIONS = {'up', 'init', 'health', 'down', 'status', 'status:watch', 'logs', 'pull', 'delete', 'config', 'check', 'check:offline'}


class Error(Exception):
    pass


def contained(path, *, exists=False):
    path = Path(path)
    if '..' in path.parts:
        raise Error('Parent traversal is not allowed in testbed paths')
    resolved = (ROOT / path).resolve()
    if not resolved.is_relative_to(ROOT):
        raise Error('File reference resolves outside testbed/')
    if exists and not resolved.is_file():
        raise Error(f'Required file missing: {resolved.relative_to(ROOT)}')
    return resolved


def metadata():
    data = json.loads(os.environ['IOC_TESTBED__INTERNAL_METADATA'])
    catalogue, versions = data['catalogue'], data['versions']['images']
    units = catalogue['units']
    if not isinstance(units, dict) or not units:
        raise Error('components.yaml must define units')
    for unit, item in units.items():
        if item['role'] not in ('daemon', 'job') or item['image'] not in versions:
            raise Error(f'Invalid catalogue entry: {unit}')
        if not re.fullmatch('[a-z][a-z0-9-]*', item['service']) or item['service'].startswith(PROJECT + '-'):
            raise Error(f'Use a short Compose service name without the project prefix: {unit}')
        if set(item['requires']) - units.keys():
            raise Error(f'Unknown prerequisites: {unit}')
        selector = item.get('ce_selector')
        if unit.startswith('ce.'):
            if (not isinstance(selector, str) or not re.fullmatch('[a-z][a-z0-9-]*', selector)
                    or 'ce.' + selector not in units
                    or units['ce.' + selector].get('ce_selector') != selector
                    or not units['ce.' + selector].get('registration_name_env')):
                raise Error(f'Invalid CE selector ownership: {unit}')
        elif selector is not None:
            raise Error(f'CE selector on non-CE unit: {unit}')
        registration_env = item.get('registration_name_env')
        if registration_env is not None and (not unit.startswith('ce.') or unit != 'ce.' + selector
                or item['role'] != 'daemon' or not isinstance(registration_env, str)
                or not re.fullmatch('[A-Z][A-Z0-9_]*', registration_env)):
            raise Error(f'Invalid CE registration environment: {unit}')
        for definition in item.get('urls', {}).values():
            if definition.get('via', unit) not in units:
                raise Error(f'Unknown URL gateway: {unit}')
        probe = item.get('external_probe')
        if probe is not None:
            fields = ('origin', 'url_setting', 'default_url', 'path')
            if not isinstance(probe, dict) or any(not isinstance(probe.get(key), str) or not probe[key] for key in fields):
                raise Error(f'Invalid external probe definition: {unit}')
            if probe['origin'] not in units or probe['origin'] == unit:
                raise Error(f'Invalid external probe origin: {unit}')
        contained(item['fragment'], exists=True)
    for name, check in catalogue.get('status_checks', {}).items():
        required = set(check['requires'])
        if required - units.keys() or not {check['subject'], check['origin']} <= required:
            raise Error(f'Invalid status check prerequisites: {name}')
    if len({u['service'] for u in units.values()}) != len(units):
        raise Error('Catalogue service names must be unique')
    for artifact, item in versions.items():
        if not item['tag'] or item['tag'] in ('latest', 'main') or '@' in item['tag']:
            raise Error(f'Explicit version tag required: {artifact}')
    validate_spec(catalogue, public_keys(catalogue, versions))
    return catalogue, versions


def public_keys(catalogue, versions):
    keys = {'IOC_TESTBED__CES', 'IOC_TESTBED__EXCLUDE', 'IOC_TESTBED__UNIT', 'IOC_TESTBED__PLATFORM',
            'IOC_TESTBED__CF_MGMT_API_TOKEN', 'IOC_TESTBED__CE_RADAR_CALLBACK_URL', 'IOC_TESTBED__WATCH_INTERVAL'}
    for fragment in {u['fragment'] for u in catalogue['units'].values()}:
        keys.update(re.findall(r'(?<!\$)\$\{([A-Z][A-Z0-9_]*)', contained(fragment).read_text()))
    for unit in catalogue['units'].values():
        keys.update(link['override'] for link in unit.get('urls', {}).values() if link.get('override'))
        if unit.get('external_probe'):
            keys.add(unit['external_probe']['url_setting'])
    keys = {k for k in keys if not k.startswith('IOC_TESTBED__INTERNAL_')}
    for item in versions.values():
        keys.update((item['tag_variable'], item['image_variable']))
    if any(not key.startswith('IOC_TESTBED__') for key in keys):
        raise Error('All testbed settings must start with IOC_TESTBED__')
    return keys


def effective():
    context = dict(os.environ)
    context.update(json.loads(os.environ['IOC_TESTBED__INTERNAL_CONTEXT']))
    context.update(json.loads(os.environ.get('IOC_TESTBED__INTERNAL_CALLER', '{}')))
    return {k: str(v) for k, v in context.items() if isinstance(v, (str, int, float))}


def command(args, *, env=None, capture=False, check=True, timeout=None):
    bounds = {} if timeout is None else {'timeout': timeout}
    result = subprocess.run(args, cwd=ROOT, env=env, text=True,
                            stdout=subprocess.PIPE if capture else None,
                            stderr=subprocess.PIPE if capture else None, **bounds)
    if check and result.returncode:
        # Captured Compose validation output may include resolved secrets.
        raise Error(f'{args[0]} {args[1] if len(args) > 1 else ""} failed (exit {result.returncode})')
    return result


def docker(*args, capture=True, check=True, timeout=None):
    bounds = {} if timeout is None else {'timeout': timeout}
    return command(['docker', *args], capture=capture, check=check, **bounds)


def compose_env(values):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(('COMPOSE_', 'IOC_TESTBED__INTERNAL_')) and k != 'DOCKER_DEFAULT_PLATFORM'}
    env.update({k: v for k, v in values.items() if not k.startswith(('COMPOSE_', 'IOC_TESTBED__INTERNAL_'))})
    return env


def compose_args(files):
    args = ['docker', 'compose', '--project-name', PROJECT, '--project-directory', str(ROOT),
            '--env-file', str(contained('scripts/empty.env', exists=True))]
    for file in files:
        args.extend(('-f', str(file)))
    return args


def select(catalogue, values):
    units = catalogue['units']
    ces = {c.strip() for c in values.get('IOC_TESTBED__CES', catalogue['defaults']['ces']).split(',') if c.strip()}
    available_ces = {item['ce_selector'] for item in units.values() if item.get('ce_selector')}
    if ces - available_ces:
        raise Error('Unknown IOC_TESTBED__CES value; available: ' + ', '.join(sorted(available_ces)))
    excluded = {x.strip() for x in values.get('IOC_TESTBED__EXCLUDE', '').split(',') if x.strip()}
    excludable = {'cf', 'scope'} | {u for u, item in units.items()
                                  if item['role'] == 'daemon' and u.split('.')[0] in ('cf', 'scope', 'ce')}
    if excluded - excludable:
        raise Error('Unknown IOC_TESTBED__EXCLUDE value: ' + ', '.join(sorted(excluded - excludable)))
    chosen = {u for u, item in units.items() if not item.get('ce_selector') or item['ce_selector'] in ces}
    external = {u for u in chosen if u in excluded or u.split('.')[0] in excluded}
    chosen -= external
    deferred = set()
    while True:
        new = {u for u in chosen - deferred if units[u]['role'] == 'job'
               and set(units[u]['requires']) - (chosen - deferred)}
        if not new:
            break
        deferred |= new
    return chosen - deferred, external, deferred


def render(catalogue, versions, values, *, include_deferred=False, ce_names=None):
    selected, external, deferred = select(catalogue, values)
    if include_deferred:
        selected |= deferred
        deferred = set()
    env = compose_env(values)
    browser_mgmt = (values.get('IOC_TESTBED__CF_UI_BROWSER_API_URL')
                    or 'http://localhost:' + (values.get('IOC_TESTBED__CF_MGMT_PORT') or '9000'))
    env['IOC_TESTBED__INTERNAL_RADAR_UI_MGMT_API_URL'] = browser_mgmt.rstrip('/') + '/api'
    databases = [values.get('IOC_TESTBED__CF_MGMT_DB_NAME', catalogue['databases'][0]),
                 values.get('IOC_TESTBED__SCOPE_API_DB_NAME', catalogue['databases'][1]),
                 values.get('IOC_TESTBED__CFN_AUDIT_DB_NAME', catalogue['databases'][2])]
    if any(not re.fullmatch('[a-z][a-z0-9_]*', name) for name in databases):
        raise Error('Application database names require lowercase letters, digits and underscores')
    env['IOC_TESTBED__INTERNAL_DATABASES'] = ' '.join(dict.fromkeys(databases))
    for artifact, item in versions.items():
        image = values.get(item['image_variable']) or (item['repository'] + ':' +
                    (values.get(item['tag_variable']) or item['tag']))
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_./:@+-]*', image):
            raise Error(f'Invalid image reference for {artifact}')
        env['IOC_TESTBED__INTERNAL_IMAGE_' + artifact.upper().replace('-', '_')] = image
    fragments = sorted({u['fragment'] for u in catalogue['units'].values()})
    files = [contained('compose/base.yaml', exists=True)] + [contained(p, exists=True) for p in fragments]
    result = command(compose_args(files) + ['config', '--format', 'json'], env=env, capture=True)
    model = json.loads(result.stdout)
    all_services = model['services']
    if set(all_services) != {u['service'] for u in catalogue['units'].values()}:
        raise Error('Catalogue and Compose services differ')
    if ce_names is not None:
        from status_report import ce_registration_names
        ce_names.update(ce_registration_names(catalogue, all_services))
    services = {catalogue['units'][u]['service'] for u in selected}
    model['services'] = {s: item for s, item in all_services.items() if s in services}
    for unit in selected:
        item = catalogue['units'][unit]
        service = model['services'][item['service']]
        service['depends_on'] = {s: d for s, d in service.get('depends_on', {}).items() if s in services}
        if not service['depends_on']:
            service.pop('depends_on')
        image = versions[item['image']]
        platform = image.get('platform') or (None if image.get('native') else values.get('IOC_TESTBED__PLATFORM'))
        if platform:
            if platform not in ('linux/amd64', 'linux/arm64'):
                raise Error('IOC_TESTBED__PLATFORM must be linux/amd64 or linux/arm64')
            service['platform'] = platform
    configure_exporter(model, all_services, selected | external, values)
    if 'ce-radar-ui' in model['services']:
        ui_env = model['services']['ce-radar-ui']['environment']
        for field in ('SCOPE_API_URL', 'MGMT_API_URL'):
            setting = 'IOC_TESTBED__CE_RADAR_UI_' + field
            if field == 'MGMT_API_URL':
                setting += ' (or inherited IOC_TESTBED__CF_UI_BROWSER_API_URL)'
            http_destination(ui_env['IOCCE_UI_' + field].replace('$$', '$'), setting)
    validate_model(model)
    return model, selected, external, deferred


def http_destination(value, setting):
    try:
        url = urlsplit(value)
        valid = (url.scheme in ('http', 'https') and url.hostname and url.port != 0
                 and '@' not in url.netloc and '?' not in value and '#' not in value
                 and not re.search(r'\s', value))
    except ValueError:
        valid = False
    if not valid:
        raise Error(setting + ' requires HTTP(S) without credentials, query or fragment')
    return value


def configure_exporter(model, all_services, active, values):
    """Keep the editable base rules and append RADAR's lifecycle subscription."""
    exporter = model['services'].get('event-exporter')
    if not exporter or values.get('IOC_TESTBED__SCOPE_EVENT_EXPORTER_CONFIG_FILE'):
        return
    # Task parses YAML after exporter-source validates containment, without dotenv.
    try:
        result = command(['task', '--taskfile', str(contained('Taskfile.yml', exists=True)), '_exporter_config'],
                         env={k: v for k, v in os.environ.items() if not k.startswith('IOC_TESTBED__INTERNAL_')}, capture=True)
        config = json.loads(result.stdout)
    except (Error, ValueError):
        raise Error('Default event-exporter configuration compose/scope/event-exporter/config.yaml could not be parsed') from None
    if not isinstance(config, dict):
        raise Error('Default event-exporter configuration compose/scope/event-exporter/config.yaml must be a mapping')
    rules = config.get('rules')
    if rules is None:
        rules = []
    if not isinstance(rules, list) or any(not isinstance(rule, dict) for rule in rules):
        raise Error('Default event-exporter rules must be a list of mappings')
    config['rules'] = rules
    if 'ce.radar' in active:
        host = all_services['ce-radar']['environment']['IOCCE_CE_HOST'].replace('$$', '$')
        callback = values.get('IOC_TESTBED__CE_RADAR_CALLBACK_URL') or f'http://{host}:9100/callback'
        http_destination(callback, 'IOC_TESTBED__CE_RADAR_CALLBACK_URL (or derived IOC_TESTBED__CE_RADAR_HOST)')
        rule = {'rule': 'type startsWith "topology.session."', 'callback_url': callback}
        if not any(all(existing.get(key) == value for key, value in rule.items()) for existing in rules):
            rules.append(rule)
    content = json.dumps(config, sort_keys=True, separators=(',', ':'), ensure_ascii=True)
    name = 'event-exporter-' + hashlib.sha256(content.encode()).hexdigest()[:16]
    model.setdefault('configs', {})[name] = {'name': PROJECT + '_' + name, 'content': content.replace('$', '$$')}
    exporter['volumes'] = [mount for mount in exporter.get('volumes', []) if mount['target'] != '/config.yaml']
    if not exporter['volumes']:
        exporter.pop('volumes')
    exporter['configs'] = [{'source': name, 'target': '/config.yaml'}]


def validate_model(model, *, startup=False):
    for service in model['services'].values():
        if 'build' in service or service.get('env_file') or service.get('container_name'):
            raise Error('Use published images and explicit environments without global container names')
        for mount in service.get('volumes', []):
            if mount['type'] == 'bind':
                contained(mount['source'], exists=startup)
                mount.setdefault('bind', {})['create_host_path'] = False
        for key in ('configs', 'secrets'):
            for item in service.get(key, []):
                definition = model.get(key, {}).get(item['source'], {})
                if 'file' in definition:
                    contained(definition['file'], exists=startup)


def project_containers(unit=None, catalogue=None, *, timeout=None):
    bounds = {} if timeout is None else {'timeout': timeout}
    args = ['ps', '-aq', '--filter', f'label=com.docker.compose.project={PROJECT}']
    if unit:
        if unit not in catalogue['units']:
            raise Error('Unknown IOC_TESTBED__UNIT')
        args += ['--filter', 'label=com.docker.compose.service=' + catalogue['units'][unit]['service']]
    ids = docker(*args, **bounds).stdout.split()
    return json.loads(docker('inspect', *ids, **bounds).stdout) if ids else []


def healthy(state, role):
    if role == 'job':
        return state.get('Status') == 'exited' and state.get('ExitCode') == 0
    return state.get('Status') == 'running' and state.get('Health', {}).get('Status', 'healthy') == 'healthy'


def wait_ready(catalogue, selected, *, timeout=240):
    """Compose starts the dependency graph; catalogue roles determine readiness."""
    deadline = time.monotonic() + timeout
    last_report = None
    next_report = 0
    while True:
        containers = {c['Config']['Labels']['com.docker.compose.service']: c for c in project_containers()}
        pending = []
        details = []
        for unit in sorted(selected):
            entry = catalogue['units'][unit]
            container = containers.get(entry['service'])
            state = container['State'] if container else {}
            if healthy(state, entry['role']):
                continue
            if state.get('Status') in ('exited', 'dead'):
                raise Error(f'{unit} failed readiness: {state["Status"]} (exit {state.get("ExitCode", "unknown")})')
            pending.append(unit)
            status = state.get('Status', 'not created')
            health_status = state.get('Health', {}).get('Status')
            if health_status:
                status += ', ' + health_status
            if status.startswith('restarting'):
                status += f', last exit {state.get("ExitCode", "unknown")}'
            details.append(f'{unit} ({status})')
        if not pending:
            print('Selected managed components are ready')
            return
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise Error('Readiness timed out: ' + ', '.join(pending))
        now = time.monotonic()
        if details != last_report or now >= next_report:
            print(colorize('Waiting for readiness: ', 33) + ', '.join(details), flush=True)
            last_report, next_report = details, now + 15
        time.sleep(min(2, remaining))


def assess_health(catalogue, selected, external, deferred, values, containers, *, verify_external=True):
    """Share managed readiness; external verification is explicit in health."""
    for unit in sorted(selected):
        entry = catalogue['units'][unit]
        container = containers.get(entry['service'])
        ready = bool(container and healthy(container['State'], entry['role']))
        if not container:
            status = 'Not created'
        else:
            state = container['State']
            if state.get('Status') == 'exited':
                status = f'Exited ({state.get("ExitCode", "unknown")})'
                if entry['role'] == 'daemon':
                    status += ': daemon stopped'
            elif ready:
                status = 'Healthy' if state.get('Health') else 'Running'
            elif state.get('Status') == 'running':
                status = state.get('Health', {}).get('Status', 'not ready').capitalize()
            else:
                status = (state.get('Status') or 'not ready').capitalize()
        yield unit, status, 32 if ready else 31, ready
    for unit in sorted(deferred):
        if not verify_external:
            yield unit, 'Deferred: excluded prerequisite', 90, True
            continue
        container = containers.get(catalogue['units'][unit]['service'])
        completed = bool(container and healthy(container['State'], 'job'))
        yield unit, 'Exited (0)' if completed else 'Deferred: external prerequisite required', 32 if completed else 33, completed
    for unit in sorted(external):
        if catalogue['units'][unit]['service'] in containers:
            yield unit, 'Conflict: managed container still present; rerun task up with the same IOC_TESTBED__EXCLUDE', 31, False
            continue
        if not verify_external:
            yield unit, 'Excluded', 90, True
            continue
        definition = catalogue['units'][unit].get('external_probe')
        if not definition:
            yield unit, 'Not probed', 33, False
            continue
        origin_unit = definition['origin']
        origin = containers.get(catalogue['units'][origin_unit]['service']) if origin_unit in selected else None
        if not origin or origin['State']['Status'] != 'running':
            yield unit, 'Not probed: no managed origin', 33, False
            continue
        url = values.get(definition['url_setting']) or definition['default_url']
        if not re.fullmatch(r'https?://[^\s]+', url):
            raise Error(definition['url_setting'] + ' must be an HTTP(S) URL')
        probe = docker('exec', origin['Id'], 'curl', '--fail', '--silent', '--output', '/dev/null',
                       '--max-time', '5', '--', url.rstrip('/') + definition['path'], check=False)
        verified = probe.returncode == 0
        yield unit, 'Verified healthy' if verified else 'Probe failed', 32 if verified else 31, verified


def health(catalogue, selected, external, deferred, values):
    containers = {c['Config']['Labels']['com.docker.compose.service']: c for c in project_containers()}
    labels = {}
    for unit in selected | external | deferred:
        service = catalogue['units'][unit]['service']
        container = containers.get(service)
        name = container.get('Name') if container else None
        if name:
            labels[unit] = 'Container ' + name.lstrip('/')
        elif unit in external:
            labels[unit] = 'External ' + unit
        else:
            labels[unit] = 'Service ' + service
    width = max((len(label) for label in labels.values()), default=0) + 2
    ok = True
    for unit, status, code, ready in assess_health(catalogue, selected, external, deferred, values, containers):
        print(f'{labels[unit]:<{width}}{colorize(status, code)}', flush=True)
        ok &= ready
    return ok


def maintenance(action, values, catalogue):
    if action == 'delete':
        delete_data()
        return
    containers = project_containers(values.get('IOC_TESTBED__UNIT') if action == 'logs' else None, catalogue)
    if action == 'down':
        if containers:
            docker('rm', '-f', *[c['Id'] for c in containers], capture=False)
        print('Project containers removed; shared network and persistent volumes retained')
    else:
        for c in containers:
            print(c['Name'], flush=True)
            docker('logs', '--tail', '100', c['Id'], capture=False)


def delete_data():
    if not sys.stdin.isatty():
        raise Error('Deletion cancelled: an interactive terminal and typed confirmation are required')
    containers = project_containers()
    volumes = docker('volume', 'ls', '--quiet', '--filter',
                     f'label=com.docker.compose.project={PROJECT}').stdout.split()
    if any(not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', name) for name in volumes):
        raise Error('Invalid project volume name; deletion cancelled')
    if not containers and not volumes:
        print('No testbed containers or project-owned volumes to delete')
        return
    print('This permanently deletes the following testbed containers and persistent data:', flush=True)
    print('Containers:', flush=True)
    for container in containers:
        print('  ' + container['Name'].lstrip('/'), flush=True)
    print('Volumes:', flush=True)
    for volume in volumes:
        print('  ' + volume, flush=True)
    try:
        answer = input('Type delete to confirm: ')
    except EOFError:
        raise Error('Deletion cancelled: confirmation was not provided') from None
    if answer != 'delete':
        raise Error('Deletion cancelled: confirmation did not match delete')
    if containers:
        docker('rm', '-f', *[c['Id'] for c in containers])
    if volumes:
        # Docker refuses to remove volumes still attached to any external container.
        result = docker('volume', 'rm', *volumes, check=False)
        if result.returncode:
            remaining = docker('volume', 'ls', '--quiet', '--filter',
                               f'label=com.docker.compose.project={PROJECT}', check=False)
            if remaining.returncode == 0:
                print('Remaining project volumes:', flush=True)
                for volume in remaining.stdout.split():
                    print('  ' + volume, flush=True)
            if 'in use' in result.stderr.lower():
                raise Error('Some project volumes remain in use; attached containers were preserved. Inspect Docker before retrying task delete')
            raise Error('Could not delete all project volumes; inspect Docker before retrying task delete')
    print('Testbed containers and persistent data deleted; shared network retained. Run task up to initialize again')


def check_ports(model):
    owned = set()
    for container in project_containers():
        for bindings in (container['NetworkSettings'].get('Ports') or {}).values():
            for binding in bindings or []:
                owned.add(int(binding['HostPort']))
    for service in model['services'].values():
        for port in service.get('ports', []):
            number = int(port['published'])
            if number in owned:
                continue
            conflict = f'Host port {number} is occupied; free it or change its host-port override'
            # A loopback connection also detects wildcard listeners that BSD address reuse permits beside a bind.
            with socket.socket() as probe:
                probe.settimeout(1)
                outcome = probe.connect_ex(('127.0.0.1', number))
                if outcome == 0:
                    raise Error(conflict)
                if outcome != errno.ECONNREFUSED:
                    raise Error(f'Could not check host port {number} (TCP error {outcome})')
            with socket.socket() as sock:
                # Permit recently closed connections, as a replacement TCP listener does.
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                try:
                    sock.bind(('127.0.0.1', number))
                    # Binding alone can succeed beside a listener on some platforms.
                    sock.listen(1)
                except OSError:
                    raise Error(conflict) from None


def network():
    result = docker('network', 'inspect', PROJECT, check=False)
    if result.returncode:
        docker('network', 'create', '--driver', 'bridge', PROJECT)
    else:
        item = json.loads(result.stdout)[0]
        if item['Driver'] != 'bridge' or item.get('Internal'):
            raise Error('ioc-testbed must be a non-internal bridge network')


def validate_configuration(catalogue, values, selected):
    issues = configuration_issues(catalogue, values, selected)
    details = issue_details(issues)
    if details:
        raise Error('Missing or invalid settings in testbed/.env:\n' + details)


def runtime(action, catalogue, versions, values):
    if action == 'status:watch':
        from status_watch import require_terminal, interval, terminal_input, quit_input
        require_terminal()
        interval(values)
        with terminal_input() as fd:
            if quit_input(fd):
                return
    static_check(catalogue)
    ce_names = {} if action in ('status', 'status:watch') else None
    options = {'include_deferred': action == 'init'}
    if ce_names is not None:
        options['ce_names'] = ce_names
    model, selected, external, deferred = render(catalogue, versions, values, **options)
    if action == 'status:watch':
        from status_watch import run
        run(sys.modules[__name__], catalogue, model, selected, external, deferred, values, ce_names=ce_names)
        return
    if action == 'config':
        print(json.dumps(model, indent=2))
        return
    if action == 'health':
        if not health(catalogue, selected, external, deferred, values):
            raise Error('Testbed is not fully ready')
        return
    if action == 'status':
        from status_report import show_status
        containers = {c['Config']['Labels']['com.docker.compose.service']: c for c in project_containers()}
        rows = list(assess_health(catalogue, selected, external, deferred, values, containers, verify_external=False))
        if not show_status(catalogue, model, rows, containers, values, compose_env(values), ce_names=ce_names):
            raise Error('Testbed status includes unready components or failed CF registration')
        return
    if action == 'check':
        from diagnostics import DiagnosticError, diagnose, report
        contained('.env', exists=True)
        print('Testbed checks (effective configuration)', flush=True)
        if not report_configuration(configuration_issues(catalogue, values, selected)):
            raise Error('Fix the missing or invalid settings above in testbed/.env')
        if docker('info', '--format', '{{.ServerVersion}}', check=False).returncode:
            print('  Online validation: ' + colorize('Skipped (Docker runtime unavailable)', 33), flush=True)
            return
        containers = project_containers()
        if all(c['State'].get('Status') in {'created', 'exited', 'dead'} for c in containers):
            print('  Online validation: ' + colorize('Skipped (stack offline)', 33), flush=True)
            return
        print('Testbed checks (online readiness and live credentials)', flush=True)
        try:
            results, _ = diagnose(sys.modules[__name__], catalogue, model, selected, containers=containers)
            ok = report(results)
        except DiagnosticError as error:
            raise Error(str(error)) from None
        if not ok:
            raise Error('Configured service checks failed; inspect task status and task logs. '
                        'Use task delete only to erase retained testbed data and start fresh')
        print('Configured service checks passed', flush=True)
        return
    if action in ('up', 'init'):
        validate_model(model, startup=True)
        validate_configuration(catalogue, values, selected)
    local = contained('.local')
    local.mkdir(mode=0o700, exist_ok=True)
    os.chmod(local, 0o700)
    with tempfile.NamedTemporaryFile(mode='w', suffix='.json', dir=local) as stream:
        json.dump(model, stream)
        stream.flush()
        args = compose_args([stream.name])
        env = compose_env({})
        if action == 'pull':
            command(args + ['pull'], env=env)
            return
        if action == 'up':
            check_ports(model)
        network()
        if action == 'init':
            for unit in catalogue['units']:
                if unit in selected and catalogue['units'][unit]['role'] == 'job':
                    service = catalogue['units'][unit]['service']
                    command(args + ['up', '--no-deps', '--force-recreate', '--abort-on-container-exit',
                                    '--exit-code-from', service, service], env=env)
            return
        unwanted = [c['Id'] for c in project_containers()
                    if c['Config']['Labels']['com.docker.compose.service'] not in model['services']]
        if unwanted:
            docker('rm', '-f', *unwanted, capture=False)
        try:
            command(args + ['up', '-d'], env=env)
        except Error:
            raise Error('Startup incomplete; run task check for diagnostics. '
                        'Use task delete only to erase retained testbed data and start fresh') from None
        wait_ready(catalogue, selected)
        for unit in sorted(external | deferred):
            print(f'{unit}: external/deferred; repeat selectors on task health after replacement is ready')


def static_check(catalogue, *, include_samples=False):
    taskfile = json.loads(os.environ['IOC_TESTBED__INTERNAL_METADATA'])['taskfile']
    for task in [taskfile, *taskfile.get('tasks', {}).values()]:
        for path in task.get('dotenv', []):
            contained(path)
        if 'dir' in task:
            contained(task['dir'])
        for cmd in task.get('cmds', []):
            if isinstance(cmd, str):
                words = shlex.split(cmd)
                if words and words[0] == 'uv':
                    launcher = ['uv', 'run', '--no-project', '--no-config', '--no-env-file',
                                '--python', '3.11', 'python']
                    if words[:len(launcher)] != launcher or len(words) <= len(launcher):
                        raise Error('Task Python commands must use the standalone uv launcher')
                    words = ['python3', *words[len(launcher):]]
                if words and words[0] in ('python3', 'sh', 'bash') and len(words) > 1:
                    contained(words[1], exists=True)
    for value in taskfile.get('vars', {}).values():
        if isinstance(value, dict) and 'sh' in value:
            words = shlex.split(value['sh'])
            if words and words[0] == 'cat':
                for path in words[1:]:
                    contained(path, exists=True)
    public = [ROOT / 'Taskfile.yml', ROOT / 'components.yaml', ROOT / 'versions.yaml']
    roots = [ROOT / 'compose']
    if include_samples:
        roots.append(ROOT / 'samples/mas')
    for root in roots:
        for path in root.rglob('*'):
            if (not path.is_file() or {'private', '__pycache__', '.local'} & set(path.relative_to(ROOT).parts)
                    or path.suffix == '.pyc' or path.suffix == '.env'
                    or path.name.startswith('.env') and path.name != '.env.example'):
                continue
            public.append(path)
    for path in public:
        contained(path, exists=True)
        if re.search(r'(^|[\s\"\x27:=])\.\./|^\s*(build|include|includes|extends|env_file)\s*:', path.read_text(), re.M):
            raise Error(f'Outside reference or build context: {path.relative_to(ROOT)}')
    for file in (ROOT / 'scripts').glob('*'):
        if file.is_file():
            contained(file, exists=True)


def check(catalogue, versions):
    from checks import check_item, run_checks
    with check_item('Self-contained paths and published-image configuration'):
        static_check(catalogue, include_samples=True)
    run_checks(sys.modules[__name__], catalogue, versions)
    print('Offline checks passed.', flush=True)


def _main():
    if sys.version_info < (3, 11):
        raise Error('Python 3.11+ is required; run the testbed through Task and uv')
    mode = sys.argv[1]
    if mode == 'exporter-source':
        print(contained('compose/scope/event-exporter/config.yaml', exists=True).read_text(), end='')
    elif mode == 'exporter-config':
        print(os.environ['IOC_TESTBED__INTERNAL_EXPORTER_CONFIG'])
    elif mode == 'entry':
        action = sys.argv[2]
        if action == 'status:watch':
            from status_watch import require_terminal
            require_terminal()
        if action not in ACTIONS:
            raise Error('Unknown action')
        # Forward data only. Re-evaluate the YAML metadata in a fresh Task invocation,
        # so caller Task variables cannot override the internal metadata handoff.
        values = {k: v for k, v in effective().items()
                  if re.fullmatch('[A-Z][A-Z0-9_]*', k) and not k.startswith(('IOC_TESTBED__INTERNAL_', 'COMPOSE_'))}
        offline = action in ('check', 'check:offline', 'down', 'logs', 'delete')
        if not offline:
            contained('.env', exists=action in ('up', 'init'))
        child_env = {k: v for k, v in os.environ.items()
                     if not k.startswith('IOC_TESTBED__INTERNAL_') and k not in ('_versions', '_catalogue', '_taskfile')}
        child_env.update(IOC_TESTBED__INTERNAL_ACTION=action, IOC_TESTBED__INTERNAL_CALLER=json.dumps(values))
        for key in ('IOC_TESTBED__NO_COLOR', 'IOC_TESTBED__FORCE_COLOR'):
            if key in values:
                child_env[key] = values[key]
        helper = '_dispatch' if offline else '_runtime'
        args = ['task', '--dir', str(ROOT), '--taskfile', str(ROOT / 'Taskfile.yml'), helper]
        if action == 'status:watch':
            from status_watch import run_entry
            if run_entry(args, child_env, ROOT):
                raise Error('status:watch failed')
        else:
            command(args, env=child_env)
    elif mode in ('runtime', 'dispatch'):
        action = os.environ['IOC_TESTBED__INTERNAL_ACTION']
        if mode == 'dispatch' and action in ('check', 'check:offline'):
            from checks import check_item
            print('Testbed checks (offline, public fixtures)', flush=True)
            with check_item('Catalogue and version pins'):
                catalogue, versions = metadata()
        else:
            catalogue, versions = metadata()
        values = effective()
        values = {k: values[k] for k in public_keys(catalogue, versions) if k in values}
        if mode == 'runtime':
            contained('.env')
            runtime(action, catalogue, versions, values)
        elif action in ('check', 'check:offline'):
            check(catalogue, versions)
            if action == 'check':
                command(['task', '--dir', str(ROOT), '--taskfile', str(ROOT / 'Taskfile.yml'), '_runtime'])
        elif action in ('down', 'logs', 'delete'):
            maintenance(action, values, catalogue)
        else:
            raise Error('Invalid offline action')
    else:
        raise Error('Unknown entry mode')


def main():
    watch_entry = sys.argv[1:3] == ['entry', 'status:watch']
    watch_runtime = sys.argv[1:2] == ['runtime'] and os.environ.get('IOC_TESTBED__INTERNAL_ACTION') == 'status:watch'
    if not (watch_entry or watch_runtime):
        return _main()
    try:
        from status_watch import require_terminal, terminal_input, signals
        def stop_watch(*_):
            raise KeyboardInterrupt
        with signals(stop_watch):
            require_terminal()
            if watch_entry:
                with terminal_input():
                    return _main()
            return _main()
    except KeyboardInterrupt:
        return


if __name__ == '__main__':
    try:
        main()
    except (Error, OSError, ValueError, KeyError, AssertionError) as error:
        print(f'testbed: {error}', file=sys.stderr)
        sys.exit(1)
