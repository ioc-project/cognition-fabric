# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

"""Contained installation and documented public commands for ioc-proxy-cli."""

from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import tempfile
import time
import venv

from testbed import ROOT, Error, contained

TRANSPORT_KEYS = {'PATH', 'HOME', 'USER', 'TMPDIR', 'SSH_AUTH_SOCK', 'XDG_RUNTIME_DIR',
                  'DOCKER_HOST', 'DOCKER_CONTEXT', 'DOCKER_CONFIG', 'DOCKER_TLS_VERIFY',
                  'DOCKER_CERT_PATH', 'SSL_CERT_FILE', 'SSL_CERT_DIR',
                  'UV_CACHE_DIR', 'UV_PYTHON_INSTALL_DIR'}
BOOTSTRAP_KEYS = {'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY',
                  'http_proxy', 'https_proxy', 'all_proxy', 'no_proxy',
                  'UV_DEFAULT_INDEX', 'UV_INDEX'}
PUBLIC_ACTIONS = {'doctor', 'compatibility', 'plan', 'proxy-up', 'proxy-down',
                  'status', 'logs', 'config', 'images'}
CLI_WHEEL_HASH = '80e6d03659db48734e51cae113a51a19c6dae16ed3746cbe1567125a6644ac47'


def environment(*, bootstrap=False):
    keys = TRANSPORT_KEYS | (BOOTSTRAP_KEYS if bootstrap else set())
    return {**{k: v for k, v in os.environ.items() if k in keys},
            'PYTHONDONTWRITEBYTECODE': '1', 'NO_COLOR': '1'}


def private_text(path, value):
    path = contained(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path.parent, 0o700)
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(value)
            stream.flush()
            os.fsync(stream.fileno())
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def signal_command(process, signum):
    try:
        os.killpg(process.pid, signum)
    except ProcessLookupError:
        pass


@contextmanager
def finishing_command():
    previous = {sig: signal.signal(sig, signal.SIG_IGN) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        yield
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def execute(argv, *, cwd, timeout, bootstrap=False, values=None, capture=True):
    """Manage only this newly spawned command group, never Proxy runtime processes."""
    process = subprocess.Popen([str(x) for x in argv], cwd=cwd,
                               env={**environment(bootstrap=bootstrap), **(values or {})},
                               stdout=subprocess.PIPE if capture else None,
                               stderr=subprocess.PIPE if capture else None,
                               text=True, start_new_session=True)
    interrupted = False
    finished = False
    deadline = time.monotonic() + timeout
    try:
        while True:
            try:
                stdout, stderr = process.communicate(timeout=max(.01, deadline - time.monotonic()))
                finished = True
                break
            except KeyboardInterrupt:
                if not interrupted:
                    interrupted = True
                    signal_command(process, signal.SIGINT)
            except subprocess.TimeoutExpired:
                with finishing_command():
                    for sig in (signal.SIGTERM, signal.SIGKILL):
                        signal_command(process, sig)
                        try:
                            process.communicate(timeout=5)
                            break
                        except subprocess.TimeoutExpired:
                            continue
                raise Error('Proxy command timed out; inspect public status/logs before retrying') from None
    finally:
        if not finished:
            with finishing_command():
                signal_command(process, signal.SIGKILL)
                try:
                    process.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    for stream in (process.stdout, process.stderr):
                        if stream is not None:
                            stream.close()
                    process.wait(timeout=5)
    if interrupted:
        raise KeyboardInterrupt()
    return subprocess.CompletedProcess(argv, process.returncode, stdout or '', stderr or '')


def tool_spec():
    source = (ROOT / 'requirements-mas.in').read_text()
    requirements = [line.strip() for line in source.splitlines() if line.strip() and not line.startswith('#')]
    match = re.fullmatch(r'ioc-proxy-cli==([0-9]+\.[0-9]+\.[0-9]+)', '\n'.join(requirements))
    lock = (ROOT / 'requirements-mas.lock').read_bytes()
    cli_block = re.search(rb'^ioc-proxy-cli==0\.8\.2[^\n]*(?:\n[ \t]+[^\n]*)*', lock, re.M)
    if (not match or match[1] != '0.8.2' or
            not cli_block or CLI_WHEEL_HASH.encode() not in cli_block[0]):
        raise Error('MAS tool requirement/hash lock does not match the supported CLI release')
    digest = hashlib.sha256(source.encode() + b'\x00' + lock).hexdigest()
    expected = ROOT / '.local/tools/ioc-proxy-cli' / (match[1] + '-' + digest)
    if contained(expected) != expected:
        raise Error('MAS tool installation must not alias another directory')
    return {'version': match[1], 'lock_digest': digest, 'directory': str(expected)}


def tool_executable(tool):
    directory = Path(tool['directory'])
    parent = ROOT / '.local/tools/ioc-proxy-cli'
    if (directory.parent != parent or contained(directory) != directory or
            directory.name != tool['version'] + '-' + tool['lock_digest'] or
            not re.fullmatch(r'[0-9a-f]{64}', tool['lock_digest'])):
        raise Error('Saved MAS tool selection is invalid')
    return directory / 'bin/ioc-proxy-cli'


def validate_tool(tool):
    executable = tool_executable(tool)
    try:
        marker = json.loads((executable.parents[1] / 'testbed-tool.json').read_text())
        if marker != tool or not executable.is_file():
            raise ValueError()
    except (OSError, ValueError):
        raise Error('Saved MAS CLI tool is unavailable; restore its locked installation before retrying') from None
    result = execute([executable, '--version'], cwd=ROOT, timeout=30)
    if result.returncode or result.stdout.strip() != tool['version']:
        raise Error('MAS CLI tool version does not match its saved selection')
    return executable


@contextmanager
def bootstrap_lock(parent):
    parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(parent, 0o700)
    with (parent / 'bootstrap.lock').open('a') as stream:
        os.fchmod(stream.fileno(), 0o600)
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield


def referenced(directory):
    for path in (ROOT / '.local/mas').glob('*/instance.json'):
        try:
            if json.loads(path.read_text()).get('tool', {}).get('directory') == str(directory):
                return True
        except (OSError, ValueError):
            # Unknown wrapper metadata cannot prove an installation unused.
            return True
    return False


def ensure_tool():
    tool = tool_spec()
    directory = Path(tool['directory'])
    with bootstrap_lock(directory.parent):
        marker = directory / 'testbed-tool.json'
        if marker.exists():
            validate_tool(tool)
            return tool
        if directory.exists():
            if referenced(directory):
                raise Error('An incomplete MAS tool is referenced by an instance; retain it for recovery')
            shutil.rmtree(directory)
        print('Preparing locked ioc-proxy-cli ' + tool['version'] + ' for MAS commands', flush=True)
        venv.EnvBuilder(with_pip=False, symlinks=True).create(directory)
        os.chmod(directory, 0o700)
        result = execute(['uv', '--no-config', 'pip', 'install', '--python', directory / 'bin/python',
                          '--require-hashes', '--only-binary', ':all:',
                          '-r', ROOT / 'requirements-mas.lock'], cwd=ROOT, timeout=600, bootstrap=True)
        private_text(directory.parent / 'installation.log', result.stdout + result.stderr)
        if result.returncode:
            raise Error('Locked MAS CLI installation failed; check uv registry/network settings and retry')
        version = execute([directory / 'bin/ioc-proxy-cli', '--version'], cwd=ROOT, timeout=30)
        if version.returncode or version.stdout.strip() != tool['version']:
            raise Error('Installed MAS CLI version is incorrect')
        private_text(marker, json.dumps(tool, indent=2) + '\n')
    return tool


def call(tool, config, action, *, arguments=(), timeout=270):
    if action not in PUBLIC_ACTIONS:
        raise Error('Unsupported public Proxy CLI operation')
    executable = validate_tool(tool)
    config = contained(config, exists=True)
    result = execute([executable, '--config', config, '--json', '--non-interactive',
                      action, *arguments], cwd=config.parent, timeout=timeout)
    private_text(config.parent / 'diagnostics' / (action + '.log'), result.stdout + '\n' + result.stderr)
    try:
        envelope = json.loads(result.stdout)
        if not isinstance(envelope, dict) or result.returncode or envelope.get('ok') is not True:
            raise ValueError()
        return envelope['data']
    except (ValueError, KeyError):
        raise Error(f'Proxy {action} failed (exit {result.returncode}); '
                    'inspect public status/logs and the selected app inputs; diagnostic: ' +
                    str((config.parent / 'diagnostics' / (action + '.log')).relative_to(ROOT))) from None
