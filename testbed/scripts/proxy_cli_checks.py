# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

"""Offline checks for literal configuration and the public CLI process boundary."""

import json
import os
from pathlib import Path
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
from unittest import mock

import literal_env
import mas
import proxy_cli

HEADER = '# Copyright 2026 Cisco Systems, Inc. and its affiliates\n#\n# SPDX-License-Identifier: Apache-2.0\n'


def dotenv(require):
    text = """# public configuration
EMPTY=
COLON: value
SPACED = value  # comment
HASH=value#literal
SINGLE='$OTHER ${OTHER} \\n'
DOUBLE="line\\nnext\\tcolumn\\\\end"
QUOTE='Let\\'s go'
JSON="{\\"key\\": \\"value\\"}"
MULTILINE='first
second'
COMMAND=$(echo literal)
DUP=first
DUP=second
"""
    parsed = literal_env.loads(text)
    expected = {'EMPTY': '', 'COLON': 'value', 'SPACED': 'value', 'HASH': 'value#literal',
                'SINGLE': '$OTHER ${OTHER} \\n', 'DOUBLE': 'line\nnext\tcolumn\\end',
                'QUOTE': "Let's go", 'JSON': '{"key": "value"}',
                'MULTILINE': 'first\nsecond', 'COMMAND': '$(echo literal)', 'DUP': 'second'}
    require(parsed == expected, 'Literal dotenv quoting/comments/escaping or no-interpolation contract changed')
    for malformed in ('NO_SEPARATOR', 'KEY="public-sensitive-value', 'KEY="value" trailing', 'KEY=\x00'):
        try:
            literal_env.loads(malformed)
        except ValueError as error:
            require('public-sensitive-value' not in str(error), 'Dotenv diagnostic exposed a value')
        else:
            raise AssertionError('Malformed dotenv accepted')


def configuration(tb, require):
    dotenv(require)
    with mock.patch.dict(os.environ, {'UV_DEFAULT_INDEX': 'https://mirror.example.invalid/simple',
                                     'UV_INDEX': 'https://extra.example.invalid/simple',
                                     'UV_INDEX_URL': 'https://deprecated.example.invalid/simple',
                                     'UV_INSECURE_HOST': 'unsafe.example',
                                     'AI_GATEWAY_API_KEY': 'public-must-not-leak'}):
        runtime = proxy_cli.environment()
        bootstrap = proxy_cli.environment(bootstrap=True)
        require('UV_DEFAULT_INDEX' in bootstrap and 'UV_INDEX' in bootstrap and
                'UV_DEFAULT_INDEX' not in runtime and 'UV_INDEX' not in runtime,
                'Index selectors must be bootstrap-only')
        require(all(key not in bootstrap for key in ('UV_INDEX_URL', 'UV_INSECURE_HOST', 'AI_GATEWAY_API_KEY')),
                'Undocumented index, unsafe TLS or app credential reached bootstrap')
    with tempfile.TemporaryDirectory(prefix='public-cli-checks-', dir=tb.ROOT / '.local') as directory:
        base = Path(directory)
        for name in ('requirements-mas.in', 'requirements-mas.lock'):
            shutil.copyfile(tb.ROOT / name, base / name)
        calls = []

        def create(destination):
            (destination / 'bin').mkdir(parents=True)
            (destination / 'bin/ioc-proxy-cli').touch()

        def execute(argv, **kwargs):
            calls.append([str(x) for x in argv])
            return subprocess.CompletedProcess(argv, 0, '0.8.2\n' if '--version' in argv else '', '')

        with mock.patch.object(proxy_cli, 'ROOT', base), \
                mock.patch.object(proxy_cli.venv, 'EnvBuilder') as builder, \
                mock.patch.object(proxy_cli, 'execute', side_effect=execute):
            builder.return_value.create.side_effect = create
            tool = proxy_cli.ensure_tool()
            require(proxy_cli.ensure_tool() == tool and builder.return_value.create.call_count == 1,
                    'Completed tool installation was rebuilt')
            install = next(argv for argv in calls if 'install' in argv)
            require('--require-hashes' in install and install[install.index('--only-binary') + 1] == ':all:' and
                    str(base / 'requirements-mas.lock') in install, 'Bootstrap weakened the complete hash lock')
            require(stat.S_IMODE((Path(tool['directory']) / 'testbed-tool.json').stat().st_mode) == 0o600,
                    'Tool completion metadata is not private')
            config = base / 'inputs/setup.yaml'
            mas.write_json(config, {'schema_version': 1})
            for code, output in [(1, '{"ok":false}'), (0, 'invalid-json'), (0, '{"ok":true}'),
                                 (2, '{"ok":true,"data":{"status":"blocked"}}')]:
                result = subprocess.CompletedProcess([], code, output, 'public-private-credential')
                with mock.patch.object(proxy_cli, 'execute', return_value=result), \
                        mock.patch.object(proxy_cli, 'validate_tool', return_value=Path(tool['directory']) / 'bin/ioc-proxy-cli'):
                    try:
                        proxy_cli.call(tool, config, 'status')
                    except mas.Error as error:
                        require('public-private-credential' not in str(error), 'CLI error exposed captured output')
                    else:
                        raise AssertionError('Invalid public CLI result accepted')
            opaque = {'unfamiliar_public_shape': ['leave', 'unchanged']}
            result = subprocess.CompletedProcess([], 0, json.dumps({'ok': True, 'data': opaque}), '')
            with mock.patch.object(proxy_cli, 'execute', return_value=result) as invoke, \
                    mock.patch.object(proxy_cli, 'validate_tool', return_value=Path(tool['directory']) / 'bin/ioc-proxy-cli'):
                require(proxy_cli.call(tool, config, 'status') == opaque, 'Public status output was reinterpreted')
                argv = invoke.call_args.args[0]
                require('--config' in argv and '--json' in argv and '--non-interactive' in argv and
                        invoke.call_args.kwargs['cwd'] == config.parent, 'CLI scope/JSON/noninteractive invocation changed')
            lock = base / 'requirements-mas.lock'
            lock.write_text(lock.read_text().replace(proxy_cli.CLI_WHEEL_HASH, '0' * 64))
            try:
                proxy_cli.tool_spec()
            except mas.Error:
                pass
            else:
                raise AssertionError('CLI wheel hash mismatch accepted')
        interrupted_install(tb, base / 'interrupted', require)
        concurrent_install(tb, base / 'concurrent', require)
        interrupted_process(tb, base / 'signals', require)
        exited_parent_timeout(base / 'timeout', require)


def interrupted_install(tb, base, require):
    base.mkdir()
    for name in ('requirements-mas.in', 'requirements-mas.lock'):
        shutil.copyfile(tb.ROOT / name, base / name)

    def create(destination):
        (destination / 'bin').mkdir(parents=True)
        (destination / 'bin/ioc-proxy-cli').touch()

    with mock.patch.object(proxy_cli, 'ROOT', base), \
            mock.patch.object(proxy_cli.venv, 'EnvBuilder') as builder:
        builder.return_value.create.side_effect = create
        tool = proxy_cli.tool_spec()
        with mock.patch.object(proxy_cli, 'execute', return_value=subprocess.CompletedProcess([], 1, '', 'secret-value')):
            try:
                proxy_cli.ensure_tool()
            except mas.Error as error:
                require('secret-value' not in str(error), 'Bootstrap diagnostic exposed output')
            else:
                raise AssertionError('Failed tool provisioning succeeded')
        require(not (Path(tool['directory']) / 'testbed-tool.json').exists(), 'Failed install was published')
        with mock.patch.object(proxy_cli, 'execute', side_effect=lambda argv, **kw:
                               subprocess.CompletedProcess(argv, 0, '0.8.2\n', '')):
            require(proxy_cli.ensure_tool() == tool, 'Interrupted tool provisioning did not retry')


def concurrent_install(tb, base, require):
    base.mkdir()
    for name in ('requirements-mas.in', 'requirements-mas.lock'):
        shutil.copyfile(tb.ROOT / name, base / name)
    worker = base / 'bootstrap.py'
    worker.write_text(HEADER + """import subprocess,sys,time
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import proxy_cli
base=Path(sys.argv[2])
proxy_cli.ROOT=base
class Builder:
    def __init__(self,**kwargs): pass
    def create(self,destination):
        (destination/'bin').mkdir(parents=True)
        (destination/'bin/ioc-proxy-cli').touch()
def execute(argv,**kwargs):
    if 'install' in argv:
        with (base/'installs').open('a') as stream: stream.write('installed' + chr(10))
        time.sleep(.3)
    return subprocess.CompletedProcess(argv,0,'0.8.2' + chr(10),'')
proxy_cli.venv.EnvBuilder=Builder
proxy_cli.execute=execute
proxy_cli.ensure_tool()
""")
    children = [subprocess.Popen([sys.executable, '-B', worker, tb.ROOT / 'scripts', base],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                 start_new_session=True) for _ in range(2)]
    try:
        for child in children:
            child.communicate(timeout=10)
            require(child.returncode == 0, 'Concurrent locked tool provisioning failed')
        require((base / 'installs').read_text().splitlines() == ['installed'],
                'Concurrent instances provisioned the shared tool more than once')
    finally:
        for child in children:
            if child.poll() is None:
                os.killpg(child.pid, signal.SIGKILL)
                child.communicate(timeout=5)


def interrupted_process(tb, base, require):
    base.mkdir()
    child = base / 'child.py'
    child.write_text(HEADER + '''import signal,sys,time
from pathlib import Path
ready,done=map(Path,sys.argv[1:])
def interrupt(*args):
    time.sleep(.65)
    done.touch()
    sys.exit(130)
signal.signal(signal.SIGINT,interrupt)
ready.touch()
while True: time.sleep(.05)
''')
    parent = base / 'parent.py'
    parent.write_text(HEADER + '''import sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import proxy_cli
try:
    proxy_cli.execute([sys.executable,*sys.argv[2:]],cwd=Path.cwd(),timeout=8)
except KeyboardInterrupt:
    sys.exit(130)
''')
    ready, done = base / 'ready', base / 'done'
    process = subprocess.Popen([sys.executable, '-B', parent, tb.ROOT / 'scripts', child, ready, done],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
    try:
        deadline = time.monotonic() + 5
        while not ready.exists():
            if process.poll() is not None or time.monotonic() > deadline:
                raise AssertionError('Public-command SIGINT fixture did not start')
            time.sleep(.02)
        started = time.monotonic()
        os.kill(process.pid, signal.SIGINT)
        _, error = process.communicate(timeout=10)
        require(process.returncode == 130 and done.exists() and time.monotonic() - started >= .6 and
                'Traceback' not in error, 'Parent returned before the interrupted public CLI child completed')
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate(timeout=5)


def exited_parent_timeout(base, require):
    base.mkdir()
    child = base / 'descendant.py'
    done = base / 'stopped'
    child.write_text(HEADER + '''import signal,sys,time
from pathlib import Path
def stop(*args):
    Path(sys.argv[1]).touch()
    sys.exit(0)
signal.signal(signal.SIGTERM,stop)
while True: time.sleep(.02)
''')
    parent = base / 'exits.py'
    parent.write_text(HEADER + 'import subprocess,sys\nsubprocess.Popen([sys.executable,*sys.argv[1:]])\n')
    try:
        proxy_cli.execute([sys.executable, '-B', parent, child, done], cwd=base, timeout=.6)
    except mas.Error:
        require(done.exists(), 'Timeout failed to stop the owned command group after its leader exited')
    else:
        raise AssertionError('Timed-out command with inherited pipes succeeded')
