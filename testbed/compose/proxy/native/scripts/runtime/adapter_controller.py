#!/usr/bin/env python3
# Copyright (c) 2026 Cisco Systems, Inc. and its affiliates
# SPDX-License-Identifier: Apache-2.0
# Modified for the testbed: Envoy/native-only lifecycle and explicit image/input files.
# Upstream: https://github.com/ioc-project/enforcement-proxy/blob/59399ccec05b5281faf9127a98254435d3f4a120/scripts/runtime/adapter_controller.py

"""Manage a native Docker Proxy controller from contained installation inputs."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lib'))
from literal_dotenv import load as load_environment


def image_policy_environment(repo, environment_file):
    owner = load_environment([environment_file])
    keys = ('SIDECAR_IMAGE', 'TRACEPARENT_WASM_IMAGE', 'OPERATOR_DOCKER_IMAGE', 'MCP_GUARD_IMAGE', 'ENVOY_IMAGE')
    if any(not owner.get(key) for key in keys):
        raise ValueError('explicit published Proxy image references are required')
    return {key: owner[key] for key in keys}

def atomic_document(path, value):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_suffix('.pending.json')
    with open(temporary, 'w', opener=lambda name, flags: os.open(name, flags, 0o600)) as output:
        json.dump(value, output, indent=2)
        output.write('\n')
        output.flush()
        os.fsync(output.fileno())
    os.chmod(temporary, 0o600)
    os.replace(temporary, path)
    descriptor = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)

def envoy_ingress_peers(owner):
    """Explicit installation capabilities; never infer trust from shared networks."""
    value = owner.get('RUNTIME_ENVOY_TRUSTED_INGRESS_PEERS', '{}') or '{}'
    try:
        peers = json.loads(value)
    except (ValueError, TypeError):
        raise ValueError('invalid RUNTIME_ENVOY_TRUSTED_INGRESS_PEERS') from None
    if not isinstance(peers, dict) or len(peers) > 128:
        raise ValueError('invalid RUNTIME_ENVOY_TRUSTED_INGRESS_PEERS')
    service = re.compile(r'^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$')
    if any(not isinstance(key, str) or not service.fullmatch(key)
           or not isinstance(items, list) or not items or len(items) > 128
           or any(not isinstance(item, str) or not service.fullmatch(item) for item in items)
           or len(items) != len(set(items)) for key, items in peers.items()):
        raise ValueError('invalid RUNTIME_ENVOY_TRUSTED_INGRESS_PEERS')
    if peers and owner.get('RUNTIME_ADAPTER') != 'envoy':
        raise ValueError('trusted Envoy ingress peers require the Envoy adapter')
    return peers

def capture_context(repo, environment_file, invocation_directory, state_directory=None, components=None):
    """Capture native Compose provenance; do not publish rendered environments."""
    repo, environment_file = repo.resolve(), environment_file.resolve(strict=True)
    invocation_directory = invocation_directory.resolve(strict=True)
    owner = load_environment([environment_file])
    adapter = owner.get('RUNTIME_ADAPTER', '')
    if adapter not in ('envoy',):
        raise ValueError('RUNTIME_ADAPTER must explicitly select envoy in the installation env')
    def native(key, default=''):
        return owner.get(key, default)
    def paths(value, separator):
        result = []
        for item in value.split(separator):
            if not item:
                raise ValueError('empty native Compose input path')
            path = Path(item)
            path = (invocation_directory / path).resolve(strict=True) if not path.is_absolute() else path.resolve(strict=True)
            if not path.is_file():
                raise ValueError('native Compose input must be a file')
            if str(path) not in result:
                result.append(str(path))
        return result
    files_value = native('COMPOSE_FILE')
    if not files_value:
        raise ValueError('an explicit COMPOSE_FILE is required')
    separator = native('COMPOSE_PATH_SEPARATOR', os.pathsep) or os.pathsep
    if len(separator) != 1:
        raise ValueError('COMPOSE_PATH_SEPARATOR must be one character')
    files = paths(files_value, separator)
    recipe = str(repo / 'deployments/compose/enforcement-proxy-runtime/compose.yaml')
    files = [path for path in files if path != recipe]
    if not files:
        raise ValueError('an application Compose file is required')
    project_directory = Path(files[0]).parent
    env_value = native('COMPOSE_ENV_FILES')
    env_files = paths(env_value, ',') if env_value else []
    env_files = [path for path in env_files if path != str(environment_file)]
    command = ['docker', 'compose', '--project-directory', str(project_directory), '--profile', adapter]
    project = native('COMPOSE_PROJECT_NAME')
    if 'COMPOSE_PROJECT_NAME' in owner and not project:
        raise ValueError('an explicit COMPOSE_PROJECT_NAME cannot be empty')
    if project:
        command += ['--project-name', project]
    for path in (*files, recipe):
        command += ['-f', path]
    for path in (*env_files, str(environment_file)):
        command += ['--env-file', path]
    interpolation = {key: value for key, value in owner.items()
        if not key.startswith('DOCKER_') and key not in ('PATH', 'HOME', 'GITHUB_TOKEN')}
    capture_environment = os.environ | interpolation | image_policy_environment(repo, environment_file)
    capture_environment.pop('GITHUB_TOKEN', None)
    result = subprocess.run([*command, 'config', '--format', 'json'], cwd=invocation_directory,
                            text=True, capture_output=True, timeout=15, env=capture_environment)
    if result.returncode:
        raise ValueError('native Compose configuration is invalid; no deployment was changed')
    try:
        model = json.loads(result.stdout)
        project = model['name']
    except (ValueError, KeyError, TypeError):
        raise ValueError('Compose did not resolve an authoritative project') from None
    if not isinstance(project, str) or not re.fullmatch(r'[a-z0-9][a-z0-9_-]*', project):
        raise ValueError('Compose resolved an invalid project')
    if components is not None:
        components['native_mcp'] = any(bool(service.get('environment', {}).get('SHADI_MCP_HOST_SERVICE'))
            or service.get('environment', {}).get('HOST_ROLE') in ('client', 'server')
            for service in model.get('services', {}).values())
    key = 'compose-' + hashlib.sha256((str(project_directory) + '\0' + str(environment_file)).encode()).hexdigest()[:20]
    installation = owner.get('RUNTIME_INSTALLATION_ID') or key
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', installation) or installation in ('.', '..'):
        raise ValueError('RUNTIME_INSTALLATION_ID must be a safe stable component')
    root = Path(state_directory or owner.get('RUNTIME_STATE_DIRECTORY') or environment_file.parent / '.ioc-runtime').resolve()
    if root == Path('/'):
        raise ValueError('runtime state must use a private directory')
    identity = Path(owner.get('RUNTIME_IDENTITY_FILE') or 'identities.yaml')
    identity = (environment_file.parent / identity).resolve(strict=True) if not identity.is_absolute() else identity.resolve(strict=True)
    if not identity.is_file():
        raise ValueError('RUNTIME_IDENTITY_FILE must select the canonical identity artifact')
    entry = {'version': 1, 'installation': installation, 'project': project,
        'project_directory': str(project_directory), 'invocation_directory': str(invocation_directory),
        'files': [*files, recipe], 'env_files': env_files, 'environment_file': str(environment_file),
        'identity_file': str(identity), 'output_directory': str(root / 'installations' / key / installation)}
    peers = envoy_ingress_peers(owner)
    if peers:
        entry['envoy_trusted_ingress_peers'] = peers
    return root, entry

@contextmanager
def enrollment_lock(root):
    if not root.is_absolute() or root == Path('/'):
        raise ValueError('enrollment state must use a private absolute directory')
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(root, 0o700)
    with (root / 'enrollment.lock').open('a') as lock:
        os.chmod(root / 'enrollment.lock', 0o600)
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)

def enrollment_key(entry):
    return entry['project_directory'], entry['environment_file']

def installations(setup):
    if 'deployments' in setup:
        if setup.get('version') != 1 or not isinstance(setup['deployments'], list):
            raise ValueError('invalid private deployment inventory')
        result = []
        for captured in setup['deployments']:
            try:
                owner = load_environment([captured['environment_file']])
            except (OSError, ValueError):
                owner = {}
            installation = owner.get('RUNTIME_INSTALLATION_ID') or captured['installation']
            if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', installation) or installation in ('.', '..'):
                # This leaf is invalid; startup/readiness must not prevent the
                # backend from resuming unrelated healthy contexts.
                owner, installation = {}, captured['installation']
            result.append({'installation': installation, 'adapter': owner.get('RUNTIME_ADAPTER'),
                'identity_binary': owner.get('SHADI_IDENTITY_BINARY'),
                'output_directory': str(Path(captured['output_directory']).parent / installation)})
        return result
    if "installations" in setup:
        if setup.get("version") != 1 or not isinstance(setup["installations"], list):
            raise ValueError("invalid installation manifest")
        return setup["installations"]
    return [setup]

def active(setup, minimum_revision=0, read_json=None):
    if "installations" in setup or 'deployments' in setup:
        try:
            configs = installations(setup)
        except (OSError, ValueError, KeyError, TypeError):
            return False
        # Empty desired state needs a fresh supervisor retirement receipt.
        # It must never inherit an old installation's Active lease.
        return bool(configs) and all(active(item, (minimum_revision.get(item["installation"], 0)
            if isinstance(minimum_revision, dict) else minimum_revision), read_json) for item in configs)
    try:
        read_json = read_json or (lambda path: json.loads(path.read_text()))
        root = Path(setup["output_directory"])
        state = read_json(root / "state.json")
        control = read_json(root / "control" / "control.json")
        expiry = datetime.fromisoformat(control["expires_at"].replace("Z", "+00:00"))
        return (state["phase"] == "Active" and not control["revoked"]
                and control["revision"] > minimum_revision
                and state["generation"] == control["generation"]
                and state["epoch"] == control["epoch"]
                and expiry > datetime.now(timezone.utc))
    except (OSError, ValueError, KeyError, TypeError):
        return False

def current_revision(entry, read_json=None):
    try:
        read_json = read_json or (lambda path: json.loads(path.read_text()))
        effective = installations({'version': 1, 'deployments': [entry]})[0]
        return read_json(Path(effective['output_directory']) / 'control/control.json')['revision']
    except (OSError, ValueError, KeyError, TypeError):
        return 0

def enrollment_ready(root, entry, minimum, read_json=None):
    """Require the desired compiled context before accepting its Active lease."""
    try:
        read_json = read_json or (lambda path: json.loads(path.read_text()))
        owner = load_environment([entry['environment_file']])
        current = installations({'version': 1, 'deployments': [entry]})[0]
        adapter = owner.get('RUNTIME_ADAPTER')
        if adapter not in ('envoy',):
            return False
        invocation = Path(entry.get('invocation_directory', entry['project_directory']))
        def resolve(value, base):
            path = Path(value)
            return os.path.normpath(str(path if path.is_absolute() else base / path))
        files = entry['files']
        recipe = files[-1]
        if 'COMPOSE_FILE' in owner:
            separator = owner.get('COMPOSE_PATH_SEPARATOR') or os.pathsep
            if len(separator) != 1 or not owner['COMPOSE_FILE']:
                return False
            files = [resolve(value, invocation) for value in owner['COMPOSE_FILE'].split(separator)]
        files = [value for value in files if value != recipe] + [recipe]
        env_files = entry['env_files']
        if 'COMPOSE_ENV_FILES' in owner:
            env_files = [resolve(value, invocation) for value in owner['COMPOSE_ENV_FILES'].split(',')] if owner['COMPOSE_ENV_FILES'] else []
        env_files = [value for value in env_files if value != entry['environment_file']] + [entry['environment_file']]
        identity = resolve(owner['RUNTIME_IDENTITY_FILE'], Path(entry['environment_file']).parent) if owner.get('RUNTIME_IDENTITY_FILE') else entry['identity_file']
        expected = {'installation': current['installation'], 'adapter': adapter,
            'project': owner.get('COMPOSE_PROJECT_NAME', entry['project']), 'project_directory': entry['project_directory'],
            'files': files, 'env_files': env_files, 'identity_file': identity, 'output_directory': current['output_directory']}
        peers = envoy_ingress_peers(owner)
        if peers:
            expected['envoy_trusted_ingress_peers'] = peers
        journal = read_json(root / 'supervisor/installations.json')
        if journal.get('version') != 1 or not any(all(record.get(key) == value for key, value in expected.items())
                for record in (journal.get('configurations') or [])):
            return False
        return active(current, minimum, read_json)
    except (OSError, ValueError, KeyError, TypeError):
        return False

def contexts_retired(root, anchors, read_json=None):
    try:
        read_json = read_json or (lambda path: json.loads(path.read_text()))
        journal = read_json(root / 'supervisor/installations.json')
        if journal.get('version') != 1 or not isinstance(journal.get('configurations'), (list, type(None))) or not isinstance(journal.get('pending_retirement'), (list, type(None))):
            return False
        if 'configurations' not in journal or 'pending_retirement' not in journal:
            return False
        records = [*(journal['configurations'] or []), *(journal['pending_retirement'] or [])]
        return all(Path(item['output_directory']).parent not in anchors for item in records)
    except (OSError, ValueError, KeyError, TypeError):
        return False

def status_records(root, read_json=None, manifest=None):
    read_json = read_json or (lambda path: json.loads(path.read_text()))
    path = root / 'deployments.json'
    inventory = manifest if manifest is not None else (read_json(path) if path.exists() else {'deployments': []})
    try:
        journal = read_json(root / 'supervisor/installations.json')
        known = journal.get('configurations') or []
    except (OSError, ValueError, TypeError):
        known = []
    result = []
    for entry in inventory['deployments']:
        anchor = Path(entry['output_directory']).parent
        observed = next((record for record in known if Path(record['output_directory']).parent == anchor), None)
        try:
            owner = load_environment([entry['environment_file']])
            valid = Path(entry['environment_file']).is_file() and owner.get('RUNTIME_ADAPTER') in ('envoy',)
        except (OSError, ValueError):
            owner, valid = {}, False
        current = observed or entry
        result.append({'project': current['project'], 'installation': current['installation'],
            'desired_project': owner.get('COMPOSE_PROJECT_NAME') or entry['project'],
            'desired_installation': owner.get('RUNTIME_INSTALLATION_ID') or entry['installation'],
            'installation_env_valid': valid, 'active': valid and enrollment_ready(root, entry, 0, read_json)})
    return result

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["capture", "enroll", "unenroll", "status", "logs", "stop"])
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--directory", type=Path)
    parser.add_argument('--environment', type=Path)
    parser.add_argument('--invocation-directory', type=Path, default=Path.cwd())
    parser.add_argument('--state-directory', type=Path)
    parser.add_argument('--context', type=Path)
    parser.add_argument("--setup", type=Path)
    parser.add_argument("--timeout", default=180, type=int)
    args = parser.parse_args()
    try:
        if args.timeout <= 0:
            raise ValueError('timeout must be positive')
        if args.action == 'capture':
            if args.environment is None:
                raise ValueError('installation environment is required')
            components = {}
            root, entry = capture_context(args.repo, args.environment, args.invocation_directory, args.state_directory, components)
            print(json.dumps({'state_directory': str(root), 'deployment': entry, 'components': components}))
        elif args.action == 'enroll':
            if args.context is None:
                raise ValueError('private captured context is required')
            context = json.loads(args.context.read_text())
            from native_storage import NativeController
            root = Path(context['state_directory'])
            NativeController(args.repo.resolve(), root, sys.modules[__name__], recover_virgin=True).enroll(context['deployment'], args.timeout)
        elif args.action in ('unenroll', 'status', 'logs'):
            if args.environment is None:
                raise ValueError('installation environment is required')
            environment = args.environment.resolve()
            try:
                owner = load_environment([environment]) if args.state_directory is None else {}
            except (OSError, ValueError):
                owner = {}
            root = Path(args.state_directory or owner.get('RUNTIME_STATE_DIRECTORY') or environment.parent / '.ioc-runtime').resolve()
            from native_storage import NativeController, StateReader, LOCATOR
            native = (root / LOCATOR).is_file()
            if not native:
                # A lost locator must not turn durable native inventory into an
                # apparently empty host deployment. Inspection checks ownership.
                NativeController(args.repo.resolve(), root, sys.modules[__name__])
            if args.action == 'unenroll':
                if native:
                    NativeController(args.repo.resolve(), root, sys.modules[__name__]).unenroll(environment, args.invocation_directory, args.timeout)
                else:
                    if (root / 'deployments.json').exists() or (root / 'controller/controller-process.json').exists():
                        raise ValueError('host development state requires explicit retirement before native enrollment')
                    print('Deployment is not enrolled; unrelated native installations retained')
            elif args.action == 'logs':
                if native:
                    reader = StateReader(root)
                    reader._inspect()
                    subprocess.run(['docker', 'logs', '--follow', '--tail', '100', reader.locator['container']], env=reader._environment(), check=True)

            else:
                if native:
                    controller = NativeController(args.repo.resolve(), root, sys.modules[__name__])
                    reader = controller.reader
                    print(json.dumps({'storage': 'docker-volume', 'controller_running': reader.poll() is None,
                        'deployments': status_records(reader.backend_root, reader.read_json, controller._manifest())}))
                else:
                    print(json.dumps({'storage': 'docker-volume', 'controller_running': False, 'deployments': []}))
        elif args.action == 'stop':
            if args.state_directory is None:
                raise ValueError('private state directory is required')
            from native_storage import NativeController, LOCATOR
            root = args.state_directory.resolve()
            controller = NativeController(args.repo.resolve(), root, sys.modules[__name__])
            if (root / LOCATOR).is_file():
                if controller._manifest().get('deployments'):
                    raise ValueError('controller still has enrolled installations')
                controller.stop()
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, subprocess.SubprocessError) as error:
        print(f"Adapter controller: {error}", file=sys.stderr)
        return 1
    return 0

if __name__ == "__main__":
    sys.exit(main())
