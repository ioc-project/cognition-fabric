# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

"""Small offline checks; fixtures contain no private configuration."""

import json
import re
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
from unittest import mock
import contextlib
import io
import importlib.util

from console import color_enabled, colorize


@contextlib.contextmanager
def check_item(label):
    """Stream one labelled result; keep non-terminal output free of ANSI codes."""
    color = color_enabled()
    print(f'  {label:<64} ', end='', flush=True)
    passed = False
    try:
        yield
        passed = True
    finally:
        mark = '✓' if passed else '✗'
        try:
            mark.encode(sys.stdout.encoding or 'utf-8')
        except UnicodeEncodeError:
            mark = '[OK]' if passed else '[X]'
        print(colorize(mark, 32 if passed else 31, enabled=color), flush=True)


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def run_checks(tb, catalogue, versions):
    with check_item('Standalone uv launcher and contained script paths'):
        python_launcher(tb, catalogue)
    fixtures = {key: 'public-' + key.lower() for key in tb.SECRETS}
    expected_secrets = {
        'POSTGRES_PASSWORD': fixtures['IOC_TESTBED__SCALE_DB_PASSWORD'],
        'PGPASSWORD': fixtures['IOC_TESTBED__SCALE_DB_PASSWORD'],
        'RABBITMQ_DEFAULT_PASS': fixtures['IOC_TESTBED__SCOPE_RABBITMQ_PASSWORD'],
        'RABBITMQ_PASSWORD': fixtures['IOC_TESTBED__SCOPE_RABBITMQ_PASSWORD'],
        'CLICKHOUSE_PASSWORD': fixtures['IOC_TESTBED__SCOPE_CLICKHOUSE_PASSWORD'],
        'NEO4J_AUTH': 'neo4j/' + fixtures['IOC_TESTBED__SCOPE_NEO4J_PASSWORD'],
        'NEO4J_PASSWORD': fixtures['IOC_TESTBED__SCOPE_NEO4J_PASSWORD'],
        'ADMIN_USER_PASSWORD': fixtures['IOC_TESTBED__CF_MGMT_ADMIN_USER_PASSWORD'],
        'NEXTAUTH_SECRET': fixtures['IOC_TESTBED__CF_UI_NEXTAUTH_SECRET'],
    }
    # Rendering receives only these public fixtures, never the calling shell's settings.
    original_env = os.environ.copy()
    clean_env = {k: v for k, v in original_env.items()
                 if k not in tb.public_keys(catalogue, versions) and not k.startswith(('IOC_TESTBED__INTERNAL_', 'COMPOSE_'))}
    os.environ.clear()
    os.environ.update(clean_env)
    try:
        for ces, expected in [('template', {'ce.template'}), ('demo', {'ce.demo'}),
                              ('template,demo', {'ce.template', 'ce.demo'}), ('', set())]:
            with check_item(f'Compose selection: {ces or "no CE (IOC_TESTBED__CES=)"}'):
                model, selected, _, _ = tb.render(catalogue, versions, {**fixtures, 'IOC_TESTBED__CES': ces})
                require({u for u in selected if u.startswith('ce.')} == expected, 'CE selection')
                tb.validate_model(model, startup=True)
                tb.validate_secrets(model, catalogue, selected)
                for name, service in model['services'].items():
                    require(not name.startswith(tb.PROJECT + '-'), 'Compose service repeats the project prefix')
                    require(tb.PROJECT + '-' + name in service['networks']['default'].get('aliases', []),
                            'Namespaced component DNS alias is missing')
                    env = service.get('environment', {})
                    require(all(env[key] == expected_secrets[key] for key in env.keys() & expected_secrets.keys()),
                            'Component secret mapping')
        for setting in sorted(fixtures):
            with check_item(f'Secret validation: {setting}'):
                for invalid in ('', 'change-me'):
                    model, selected, _, _ = tb.render(catalogue, versions, {**fixtures, setting: invalid})
                    try:
                        tb.validate_secrets(model, catalogue, selected)
                    except tb.Error as error:
                        require(setting in str(error), 'Required-secret diagnostic names the wrong setting')
                    else:
                        raise AssertionError('Missing or placeholder component secret accepted')
        for excluded in ['cf.cfn', 'cf', 'scope', 'scope.norm', 'cf.cfn,scope.api,ce.template']:
            with check_item(f'Exclusion: {excluded}'):
                model, selected, external, deferred = tb.render(catalogue, versions, {**fixtures, 'IOC_TESTBED__EXCLUDE': excluded})
                services = model['services']
                require(all(catalogue['units'][u]['service'] not in services for u in external | deferred), 'Excluded service remains')
                require(all(u in selected for u in catalogue['units'] if u.startswith('infra.')), 'Infra retention')
                require(all(set(s.get('depends_on', {})) <= services.keys() for s in services.values()), 'Indirect excluded start')
        with check_item('Unknown and infrastructure exclusions'):
            try:
                tb.select(catalogue, {'IOC_TESTBED__EXCLUDE': 'infra.db'})
            except tb.Error:
                pass
            else:
                raise AssertionError('Unknown/protected exclusion accepted')
        with check_item('Image tag override'):
            model, *_ = tb.render(catalogue, versions, {**fixtures, 'IOC_TESTBED__CFN_TAG': 'custom'})
            require(model['services']['cfn']['image'].endswith(':custom'), 'Tag override')
        with check_item('Full image reference overrides tag'):
            model, *_ = tb.render(catalogue, versions, {**fixtures, 'IOC_TESTBED__CFN_TAG': 'custom', 'IOC_TESTBED__CFN_IMAGE': 'example.org/cfn:fixed'})
            require(model['services']['cfn']['image'] == 'example.org/cfn:fixed', 'Full ref precedence')
        with check_item('Component settings and native image environment mapping'):
            component_settings(tb, catalogue, versions, fixtures)
        with check_item('Daemon and initialization-job readiness'):
            require(not tb.healthy({'Status': 'exited', 'ExitCode': 0}, 'daemon'), 'Exited daemon accepted')
            require(tb.healthy({'Status': 'exited', 'ExitCode': 0}, 'job'), 'Successful job rejected')
            require(not tb.healthy({'Status': 'exited', 'ExitCode': 1}, 'job'), 'Failed job accepted')
        with check_item('Database credentials and literal-dollar round trip'):
            # Compose's JSON output escapes dollars for reload. Preserve that representation.
            values = {**fixtures, 'IOC_TESTBED__SCALE_DB_PASSWORD': 'public$literal'}
            model, *_ = tb.render(catalogue, versions, values)
            consumers = {name for name, service in model['services'].items()
                         if 'POSTGRES_PASSWORD' in service.get('environment', {})}
            require(consumers == {'db', 'db-init', 'cf-mgmt',
                                  'cfn', 'scope-api'}, 'Database password consumers')
            require(all(model['services'][name]['environment']['POSTGRES_PASSWORD'] == 'public$$literal'
                        for name in consumers), 'Shared IoC database password mapping')
            require(model['services']['db-init']['environment']['PGPASSWORD'] == 'public$$literal',
                    'Database initialization password mapping')
            with tempfile.TemporaryDirectory(prefix='ioc-testbed-check-') as directory:
                saved = Path(directory) / 'model.json'
                saved.write_text(json.dumps(model))
                result = tb.command(tb.compose_args([saved]) + ['config', '--format', 'json'], env=tb.compose_env({}), capture=True)
                reloaded = json.loads(result.stdout)
                tb.validate_model(reloaded)
                require(reloaded == model, 'Compose dollar round trip')
        with check_item('Startup wait and external-CFN safeguards'):
            readiness_and_replacement(tb, catalogue)
        with check_item('Host ports: restart reuse and occupied listeners'):
            host_port_reuse(tb)
        with check_item('Repeatable DB initialization and bounded wait'):
            initialization(tb, clean_env)
        with check_item('Grouped status, URLs and registration'):
            grouped_status(tb, catalogue, versions, fixtures)
        with check_item('Status exclusions and registration scope'):
            status_exclusions(tb, catalogue, versions, fixtures)
        with check_item('CF Management API contract and failures'):
            registration_api(tb, catalogue, versions, fixtures)
        with check_item('Live credential diagnostics (public fixtures)'):
            from diagnostics_checks import run_checks as diagnostic_checks
            diagnostic_checks(tb, catalogue, versions, fixtures, require)
        with check_item('Confirmed deletion: cancellation and project scope'):
            confirmed_deletion(tb)
        with check_item('Standalone relocation and environment precedence'):
            relocation(tb, catalogue, versions, clean_env)
    finally:
        os.environ.clear()
        os.environ.update(original_env)


def confirmed_deletion(tb):
    containers = [{'Id': 'owned-id', 'Name': '/ioc-testbed-fixture'}]
    volumes = ['ioc-testbed_db-data', 'ioc-testbed_neo4j-data']
    def command(*args, **kwargs):
        return subprocess.CompletedProcess(args, 0, '\n'.join(volumes) if args[:2] == ('volume', 'ls') else '', '')

    for answer in ('', 'yes', 'DELETE', 'delete ', ' delete', EOFError()):
        with mock.patch.object(sys.stdin, 'isatty', return_value=True), \
                mock.patch.object(tb, 'project_containers', return_value=containers), \
                mock.patch.object(tb, 'docker', side_effect=command) as invoke, \
                mock.patch('builtins.input', side_effect=answer if isinstance(answer, Exception) else None,
                           return_value=answer), contextlib.redirect_stdout(io.StringIO()):
            try:
                tb.delete_data()
            except tb.Error:
                pass
            else:
                raise AssertionError('Deletion accepted an incorrect or missing confirmation')
        require([call.args[:2] for call in invoke.call_args_list] == [('volume', 'ls')],
                'Cancellation removed resources')
    with mock.patch.object(sys.stdin, 'isatty', return_value=False), mock.patch.object(tb, 'docker') as invoke:
        try:
            tb.delete_data()
        except tb.Error:
            pass
        else:
            raise AssertionError('Noninteractive deletion was accepted')
        invoke.assert_not_called()
    with mock.patch.object(sys.stdin, 'isatty', return_value=True), \
            mock.patch.object(tb, 'project_containers', return_value=containers), \
            mock.patch.object(tb, 'docker', side_effect=command) as invoke, \
            mock.patch('builtins.input', return_value='delete'), contextlib.redirect_stdout(io.StringIO()):
        tb.delete_data()
    calls = [call.args for call in invoke.call_args_list]
    require(calls[0] == ('volume', 'ls', '--quiet', '--filter', 'label=com.docker.compose.project=ioc-testbed'),
            'Volume selection is not restricted to the testbed project')
    require(calls[1:] == [('rm', '-f', 'owned-id'), ('volume', 'rm', *volumes)],
            'Confirmed deletion targeted other containers, volumes or the shared network')
    def in_use(*args, **kwargs):
        if args[:2] == ('volume', 'rm'):
            return subprocess.CompletedProcess(args, 1, '', 'volume is in use by external-fixture')
        return command(*args, **kwargs)
    output = io.StringIO()
    with mock.patch.object(sys.stdin, 'isatty', return_value=True), \
            mock.patch.object(tb, 'project_containers', return_value=containers), \
            mock.patch.object(tb, 'docker', side_effect=in_use), \
            mock.patch('builtins.input', return_value='delete'), contextlib.redirect_stdout(output):
        try:
            tb.delete_data()
        except tb.Error as error:
            require('remain in use' in str(error), 'Attached volume failure lacks an actionable explanation')
        else:
            raise AssertionError('Deletion reported success while a volume was still attached')
    require('persistent data deleted' not in output.getvalue(), 'Partial deletion reported complete success')
    require('Remaining project volumes:' in output.getvalue() and volumes[-1] in output.getvalue(),
            'Partial deletion did not list remaining project volumes')


def component_settings(tb, catalogue, versions, fixtures):
    keys = tb.public_keys(catalogue, versions)
    controls = {'IOC_TESTBED__CES', 'IOC_TESTBED__EXCLUDE', 'IOC_TESTBED__UNIT', 'IOC_TESTBED__PLATFORM'}
    prefixes = ('SCALE_DB_', 'CF_MGMT_', 'CF_UI_', 'CFN_', 'SCOPE_', 'CE_', 'OTEL_COLLECTOR_')
    require(all(key.startswith('IOC_TESTBED__') and not key.startswith('IOC_TESTBED__IOC_') for key in keys),
            'Every testbed setting must use its namespace without repeating IOC')
    require(all(key in controls or key.removeprefix('IOC_TESTBED__').startswith(prefixes) for key in keys),
            'Public settings must identify their component')
    require(not any(re.search(r'_\d+_', key) for key in keys), 'Public port setting embeds a port number')
    require(not keys & {'POSTGRES_USER', 'POSTGRES_DB', 'LOG_LEVEL'},
            'Container-only environment names are exposed as testbed settings')
    values = {**fixtures, 'IOC_TESTBED__CES': 'template,demo',
              'IOC_TESTBED__SCALE_DB_USER': 'public_user', 'IOC_TESTBED__SCALE_DB_HOST': 'public-db',
              'IOC_TESTBED__SCALE_DB_INTERNAL_PORT': '15432', 'IOC_TESTBED__SCALE_DB_PORT': '25432',
              'IOC_TESTBED__SCALE_DB_BOOTSTRAP_DB': 'public_root', 'IOC_TESTBED__CF_MGMT_DB_NAME': 'public_mgmt',
              'IOC_TESTBED__SCOPE_API_DB_NAME': 'public_scope', 'IOC_TESTBED__CFN_AUDIT_DB_NAME': 'public_audit',
              'IOC_TESTBED__CF_MGMT_LOG_LEVEL': 'debug', 'IOC_TESTBED__CFN_LOG_LEVEL': 'warn', 'IOC_TESTBED__CE_DEMO_LOG_LEVEL': 'error'}
    model, *_ = tb.render(catalogue, versions, values)
    services = model['services']
    db = services['db']
    require(db['environment']['POSTGRES_USER'] == 'public_user', 'Database username mapping')
    require(db['environment']['POSTGRES_DB'] == 'public_root', 'Bootstrap database mapping')
    port = next(p for p in db['ports'] if p['target'] == 5432)
    require(str(port['published']) == '25432', 'Database host port changed the native port')
    for service in services.values():
        env = service.get('environment', {})
        if 'POSTGRES_HOST' in env:
            require(env['POSTGRES_HOST'] == 'public-db' and env['POSTGRES_PORT'] == '15432'
                    and env['POSTGRES_USER'] == 'public_user', 'Shared database client mapping')
        if 'IOC_TESTBED__INTERNAL_DATABASES' in env:
            require(env['IOC_TESTBED__INTERNAL_DATABASES'] == 'public_mgmt public_scope public_audit',
                    'Bootstrap list differs from application database settings')
    for name, internal, expected in [('cf-mgmt', 'POSTGRES_DB', 'public_mgmt'),
                                     ('scope-api', 'POSTGRES_DB', 'public_scope'),
                                     ('cfn', 'POSTGRES_AUDIT_DB', 'public_audit'),
                                     ('cf-mgmt', 'LOG_LEVEL', 'debug'), ('cfn', 'LOG_LEVEL', 'warn'),
                                     ('ce-demo', 'LOG_LEVEL', 'error')]:
        require(services[name]['environment'][internal] == expected,
                f'Component setting did not reach {name} {internal}')


def python_launcher(tb, catalogue):
    metadata = json.loads(os.environ['IOC_TESTBED__INTERNAL_METADATA'])
    launcher = 'uv run --no-project --no-config --no-env-file --python 3.11 python '
    for task in metadata['taskfile']['tasks'].values():
        require(all(cmd.startswith(launcher + 'scripts/') for cmd in task['cmds']),
                'Task must select its standalone Python runtime through uv')
    for cmd in (launcher + '../outside.py', launcher + '/outside.py',
                launcher.replace('--no-env-file ', '') + 'scripts/testbed.py'):
        changed = {**metadata, 'taskfile': {'tasks': {'fixture': {'cmds': [cmd]}}}}
        with mock.patch.dict(os.environ, IOC_TESTBED__INTERNAL_METADATA=json.dumps(changed)):
            try:
                tb.static_check(catalogue)
            except tb.Error:
                pass
            else:
                raise AssertionError('Standalone Python launcher or script containment guard was bypassed')


def relocation(tb, catalogue, versions, env):
    # Only public files are copied. The fixture dotenv is created in the temporary copy.
    with tempfile.TemporaryDirectory(prefix='ioc-testbed-relocated-') as directory:
        target = Path(directory) / 'testbed'
        def private_files(directory, names):
            return {name for name in names if name in {'.env', '.local', 'private', '__pycache__', '.git'}
                    or (name.startswith('.env.') and name != '.env.example')}
        shutil.copytree(tb.ROOT, target, ignore=private_files)
        require((target / '.env.example').is_file(), 'Public environment template was not relocated')
        parent = Path(directory)
        header = '# Copyright 2026 Cisco Systems, Inc. and its affiliates\n#\n# SPDX-License-Identifier: Apache-2.0\n'
        # Parent Python projects/configuration and dotenv must not affect this folder.
        for name in ('pyproject.toml', 'uv.toml'):
            (parent / name).write_text(header + 'invalid TOML fixture\n')
        (parent / '.python-version').write_text('3.9\n')
        (parent / '.env').write_text('IOC_TESTBED__CES=outside-testbed\n')
        bin_dir = parent / 'bin'
        bin_dir.mkdir()
        (bin_dir / 'python3').write_text('#!/bin/sh\n' + header + 'exit 96\n')
        (bin_dir / 'python3').chmod(0o700)
        env = {**env, 'PATH': str(bin_dir) + os.pathsep + env['PATH'],
               'UV_ENV_FILE': str(parent / '.env')}
        # Unprefixed component exports must not influence native Task or Compose.
        for key in tb.public_keys(catalogue, versions):
            suffix = key.removeprefix('IOC_TESTBED__')
            unprefixed = 'IOC_' + suffix if suffix.startswith('SCALE_DB_') else suffix
            env[unprefixed] = 'foreign-component-setting'
        for dotenv, shell, cli, expected in [('', None, None, 'template'), ('IOC_TESTBED__CES=demo\n', None, None, 'demo'),
                  ('IOC_TESTBED__CES=demo\n', '', None, ''), ('IOC_TESTBED__CES=demo\n', 'demo', '', ''),
                  ('IOC_TESTBED__CES=\n', None, None, ''), ('IOC_TESTBED__CES=demo\n', 'template', None, 'template')]:
            (target / '.env').write_text(dotenv + "IOC_TESTBED__SCALE_DB_PASSWORD='public # with $literal'\n")
            child_env = dict(env)
            if shell is not None:
                child_env['IOC_TESTBED__CES'] = shell
            args = ['task', '--dir', str(target), 'config']
            if cli is not None:
                args.append('IOC_TESTBED__CES=' + cli)
            result = subprocess.run(args, env=child_env, text=True, capture_output=True)
            require(result.returncode == 0, 'Relocated Task render failed')
            model = json.loads(result.stdout)
            ce = {s.removeprefix('ce-') for s in model['services'] if s.startswith('ce-')}
            require(ce == ({expected} if expected else set()), f'Unset/empty selector precedence: dotenv={dotenv!r}, shell={shell!r}, cli={cli!r}, got={ce}')
            require(model['services']['db']['environment']['POSTGRES_PASSWORD'] == 'public # with $$literal', 'Native dotenv quoting')
            require(model['services']['db']['environment']['POSTGRES_USER'] == 'testbed',
                    'Unprefixed database username influenced the testbed')
            require(model['services']['cfn']['environment']['CFN_NAME'] == 'testbed-cfn',
                    'Unprefixed CFN identity influenced the testbed')
            for service in model['services'].values():
                for mount in service.get('volumes', []):
                    if mount['type'] == 'bind':
                        require(Path(mount['source']).resolve().is_relative_to(target.resolve()), 'Relocation retained original file')

        (target / '.env').write_text("IOC_TESTBED__CF_MGMT_API_TOKEN='public-token$literal'\n")
        result = subprocess.run(['task', '_cf_registration_settings'], cwd=target,
                                env=env, text=True, capture_output=True)
        require(result.returncode == 0 and json.loads(result.stdout)['token'] == 'public-token$literal',
                'Registration API token did not use native testbed-only dotenv loading')

        result = subprocess.run(['uv', 'run', '--no-project', '--no-config', '--no-env-file',
                                 '--python', '3.11', 'python', 'scripts/cf-verify-registration.py'], cwd=target,
                                env={**env, 'IOC_TESTBED__CES': 'demo'}, text=True, capture_output=True)
        require(result.returncode != 0 and 'requires IOC_TESTBED__CES=template' in result.stderr
                and 'Traceback' not in result.stderr, 'Template verifier should explain an unselected Template')


def initialization(tb, env):
    """Exercise the shared DB ensure script twice with a persistent fake server."""
    with tempfile.TemporaryDirectory(prefix='ioc-testbed-init-') as directory:
        work = Path(directory)
        client = work / 'client'
        header = '# Copyright 2026 Cisco Systems, Inc. and its affiliates\n#\n# SPDX-License-Identifier: Apache-2.0\n'
        client.write_text("#!" + sys.executable + "\n" + header + r"""
import os, pathlib, sys
state = pathlib.Path(os.environ['IOC_TESTBED__INTERNAL_CHECK_DB_STATE'])
if ('IOC_TESTBED__INTERNAL_CHECK_EXPECTED_HOST' in os.environ
        and os.environ.get('PGHOST') != os.environ['IOC_TESTBED__INTERNAL_CHECK_EXPECTED_HOST']):
    sys.exit(1)
if pathlib.Path(sys.argv[0]).name == 'createdb':
    with state.open('a') as stream: stream.write(sys.argv[-1] + '\n')
elif os.environ.get('IOC_TESTBED__INTERNAL_CHECK_DB_AUTH'):
    print('password authentication failed', file=sys.stderr)
    sys.exit(1)
elif os.environ.get('IOC_TESTBED__INTERNAL_CHECK_DB_DOWN'):
    sys.exit(1)
elif '-At' in sys.argv:
    name = next(arg[5:] for arg in sys.argv if arg.startswith('name='))
    if state.exists() and name in state.read_text().splitlines(): print('1')
""")
        client.chmod(0o700)
        for name in ('psql', 'createdb'):
            (work / name).symlink_to(client)
        (work / 'sleep').write_text('#!/bin/sh\n' + header + 'exit 0\n')
        (work / 'sleep').chmod(0o700)
        child = {**env, 'PATH': str(work) + os.pathsep + env['PATH'],
                 'IOC_TESTBED__INTERNAL_CHECK_DB_STATE': str(work / 'databases'), 'POSTGRES_USER': 'fixture',
                 'POSTGRES_PASSWORD': 'public-fixture-value', 'POSTGRES_DB': 'fixture',
                 'IOC_TESTBED__INTERNAL_DATABASES': 'cfn_mgmt cognition_store cfn_audit'}
        for _ in range(2):
            result = subprocess.run(['sh', str(tb.ROOT / 'compose/infra/db/ensure.sh')], env=child, capture_output=True)
            require(result.returncode == 0, 'Repeatable DB ensure failed')
        require((work / 'databases').read_text().splitlines() == ['cfn_mgmt', 'cognition_store', 'cfn_audit'], 'Ensure duplicated databases')
        result = subprocess.run(['sh', str(tb.ROOT / 'compose/infra/db/ensure.sh')],
                                env={**child, 'POSTGRES_HOST': '', 'IOC_TESTBED__INTERNAL_CHECK_EXPECTED_HOST': ''},
                                capture_output=True, timeout=15)
        require(result.returncode == 0, 'Bootstrap must use the bundled client default Unix socket')
        child['IOC_TESTBED__INTERNAL_CHECK_DB_DOWN'] = '1'
        result = subprocess.run(['sh', str(tb.ROOT / 'compose/infra/db/ensure.sh')], env=child, capture_output=True, timeout=15)
        require(result.returncode != 0, 'DB wait did not fail when server stayed unavailable')
        child.pop('IOC_TESTBED__INTERNAL_CHECK_DB_DOWN')
        child['IOC_TESTBED__INTERNAL_CHECK_DB_AUTH'] = '1'
        result = subprocess.run(['sh', str(tb.ROOT / 'compose/infra/db/ensure.sh')], env=child, capture_output=True, timeout=15)
        require(result.returncode != 0 and b'task delete' in result.stderr
                and b'timed out' not in result.stderr, 'Rejected credentials need an immediate actionable error')


def readiness_and_replacement(tb, catalogue):
    def container(unit, state):
        return {'Config': {'Labels': {'com.docker.compose.service': catalogue['units'][unit]['service']}},
                'State': state, 'Id': 'public-fixture-id'}

    daemon = container('infra.rabbitmq', {'Status': 'running', 'Health': {'Status': 'healthy'}})
    job_running = container('scope.rabbitmq-init', {'Status': 'running'})
    job_done = container('scope.rabbitmq-init', {'Status': 'exited', 'ExitCode': 0})
    selected = {'infra.rabbitmq', 'scope.rabbitmq-init'}
    with mock.patch.object(tb, 'project_containers', side_effect=[[daemon, job_running], [daemon, job_done]]), \
            mock.patch.object(tb.time, 'sleep'), contextlib.redirect_stdout(io.StringIO()):
        tb.wait_ready(catalogue, selected, timeout=1)
    for state, expected in [({'Status': 'exited', 'ExitCode': 0}, 'infra.rabbitmq failed readiness'),
                            ({'Status': 'running', 'Health': {'Status': 'starting'}}, 'Readiness timed out: infra.rabbitmq')]:
        with mock.patch.object(tb, 'project_containers', return_value=[container('infra.rabbitmq', state)]):
            try:
                tb.wait_ready(catalogue, {'infra.rabbitmq'}, timeout=0)
            except tb.Error as error:
                require(expected in str(error), 'Readiness failure did not name the failing unit')
            else:
                raise AssertionError('Unready daemon passed startup readiness')
    managed = container('cf.cfn', {'Status': 'running'})
    origin = container('cf.mgmt', {'Status': 'running'})
    output = io.StringIO()
    with mock.patch.object(tb, 'project_containers', return_value=[managed, origin]), \
            mock.patch.object(tb, 'docker') as probe, contextlib.redirect_stdout(output):
        require(not tb.health(catalogue, {'cf.mgmt'}, {'cf.cfn'}, set(), {}), 'Managed CFN passed as external')
        probe.assert_not_called()
    require('managed container still present' in output.getvalue(), 'CFN alias conflict was not explained')
    spec = importlib.util.spec_from_file_location('external_cfn_check', tb.ROOT / 'scripts/external-cfn.py')
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    with mock.patch.object(helper, 'project_containers', return_value=[managed]), \
            mock.patch.object(helper.subprocess, 'run') as launch:
        try:
            helper.main()
        except SystemExit as error:
            require('Managed CFN container still present' in str(error), 'External launch refusal was not explained')
        else:
            raise AssertionError('External CFN launched alongside managed CFN')
        launch.assert_not_called()


def host_port_reuse(tb):
    def model(port):
        return {'services': {'public-fixture': {'ports': [{'published': str(port)}]}}}

    # Actively close the server side so its port retains a closed TCP connection.
    with socket.socket() as server:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.settimeout(2)
        server.bind(('127.0.0.1', 0))
        server.listen(1)
        address = server.getsockname()
        with socket.create_connection(address, timeout=2) as client:
            connection, _ = server.accept()
            connection.close()
            require(client.recv(1) == b'', 'Fixture server connection did not close')
    with mock.patch.object(tb, 'project_containers', return_value=[]):
        tb.check_ports(model(address[1]))

    with socket.socket() as server:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(('127.0.0.1', 0))
        server.listen(1)
        with mock.patch.object(tb, 'project_containers', return_value=[]):
            try:
                tb.check_ports(model(server.getsockname()[1]))
            except tb.Error as error:
                require('is occupied' in str(error), 'Active port conflict was not explained')
            else:
                raise AssertionError('Port already owned by a listening server was accepted')

    probe = mock.MagicMock()
    probe.__enter__.return_value = probe
    probe.connect_ex.return_value = tb.errno.ETIMEDOUT
    with mock.patch.object(tb, 'project_containers', return_value=[]), mock.patch.object(tb.socket, 'socket', return_value=probe):
        try:
            tb.check_ports(model(19000))
        except tb.Error as error:
            require('Could not check host port' in str(error), 'Uncertain TCP probe was described as a free port')
        else:
            raise AssertionError('Timed-out TCP probe was treated as available')
        probe.bind.assert_not_called()


def grouped_status(tb, catalogue, versions, fixtures):
    import status_report

    model, selected, external, deferred = tb.render(catalogue, versions, {**fixtures, 'IOC_TESTBED__CF_UI_PORT': '19001'})
    containers = {}
    for unit in selected:
        entry = catalogue['units'][unit]
        state = {'Status': 'exited', 'ExitCode': 0} if entry['role'] == 'job' else {'Status': 'running', 'Health': {'Status': 'healthy'}}
        containers[entry['service']] = {'Id': 'public-fixture-id', 'Name': '/public-' + entry['service'],
                                        'Config': {'Labels': {'com.docker.compose.service': entry['service']}}, 'State': state}
    rows = list(tb.assess_health(catalogue, selected, external, deferred, fixtures, containers))
    record = {'workspace': 'Default Workspace', 'cfn_name': 'fixture-cfn', 'cfn_id': 'public-cfn-id',
              'ce_name': 'template-ce', 'ce_version': 'public-version', 'ce_status': 'online', 'ce_enabled': True,
              'last_seen': '2026-01-01T00:00:00+00:00', 'password': 'PRIVATE_SENTINEL'}
    result = subprocess.CompletedProcess([], 0, json.dumps(record), '')
    output = io.StringIO()
    env = tb.compose_env({**fixtures, 'IOC_TESTBED__CFN_NAME': 'fixture-cfn'})
    with mock.patch.object(status_report, 'run_verifier', return_value=result) as invoke, contextlib.redirect_stdout(output):
        require(status_report.show_status(catalogue, model, rows, containers, {}, env), 'Grouped status unexpectedly failed')
    text = re.sub(r'\x1b\[[0-9;]*m', '', output.getvalue())
    for group in ('cf', 'scope', 'ces', 'infra', 'initialization'):
        require(group + ':\n' in text, 'Missing status group: ' + group)
    require('  cf.ui:\n' in text and 'http://localhost:19001' in text, 'Stable unit IDs or configured UI port lost')
    require('status: Registered' in text and 'source: Management API' in text and 'last_seen:' in text,
            'API-reported registration was hidden or described as fresh verification')
    require('PRIVATE_SENTINEL' not in text and all(value not in text for value in fixtures.values()), 'Private data printed in status')
    require(not any(k.startswith('IOC_TESTBED__INTERNAL_') for k in invoke.call_args.args[0]), 'Internal Task context reached registration helper')
    require(invoke.call_args.args[0]['IOC_TESTBED__CFN_NAME'] == 'fixture-cfn', 'Effective setting not forwarded')
    require(invoke.call_args.args[1] == 'http://localhost:9000', 'Management API host publication was ignored')
    links = status_report.unit_urls(catalogue['units']['cf.ui'], model['services']['cf-ui'],
                                   {'NetworkSettings': {'Ports': {'9001/tcp': [{'HostIp': '127.0.0.1', 'HostPort': '29001'}]}}}, {})
    require(links['url'] == 'http://localhost:29001', 'Actual published port not used')
    links = status_report.unit_urls(catalogue['units']['cf.ui'], None, None,
                                   {'IOC_TESTBED__CF_UI_AUTH_URL': 'https://user:PRIVATE_SENTINEL@example.test/ui?token=PRIVATE_SENTINEL#private'})
    require(links['url'] == 'https://example.test/ui', 'Browser URL exposed credentials or query data')
    links = status_report.unit_urls(catalogue['units']['cf.mgmt'], None, None,
                                   {'IOC_TESTBED__CF_UI_BROWSER_API_URL': 'https://api.example.test/cf'})
    require(links['api_url'] == 'https://api.example.test/cf', 'Browser API override ignored')
    with mock.patch.object(status_report, 'run_verifier') as invoke:
        fields, _, applicable = status_report.registration([('ce.demo', 'Healthy', 32, True)], env, None, selected={'ce.demo'}, definition=catalogue['status_checks']['cf.registration'])
        require(applicable and fields['status'] == 'Not applicable', 'Demo-only selection ran Template registration')
        invoke.assert_not_called()
    unavailable = [(row[0], 'Unhealthy', 31, False) if row[0] == 'cf.mgmt' else row for row in rows]
    with mock.patch.object(status_report, 'run_verifier') as invoke:
        fields, _, ok = status_report.registration(unavailable, env, 'http://localhost:9000', selected=selected, definition=catalogue['status_checks']['cf.registration'])
        require(not ok and fields['status'] == 'Unavailable', 'Unavailable Management API was accepted')
        invoke.assert_not_called()
    for status, enabled, seen in [('offline', True, None), ('online', False, record['last_seen'])]:
        payload = json.dumps({**record, 'ce_status': status, 'ce_enabled': enabled, 'last_seen': seen})
        with mock.patch.object(status_report, 'run_verifier', return_value=subprocess.CompletedProcess([], 0, payload, '')):
            fields, code, ok = status_report.registration(rows, env, 'http://localhost:9000', selected=selected, definition=catalogue['status_checks']['cf.registration'])
        require(not ok and code == 31 and fields['status'] == 'Registered', 'Reported offline/disabled CE state was lost')
    for payload in ('not JSON', '{}', json.dumps({**record, 'ce_enabled': 'true'})):
        with mock.patch.object(status_report, 'run_verifier', return_value=subprocess.CompletedProcess([], 0, payload, '')):
            fields, _, ok = status_report.registration(rows, env, 'http://localhost:9000', selected=selected, definition=catalogue['status_checks']['cf.registration'])
            require(not ok and fields['status'] == 'Failed', 'Malformed API report accepted')
    for error in [subprocess.CompletedProcess([], 2, '', 'PRIVATE_SENTINEL'),
                  subprocess.CompletedProcess([], 2, '', 'Management API authorization failed')]:
        with mock.patch.object(status_report, 'run_verifier', return_value=error):
            fields, _, ok = status_report.registration(rows, env, 'http://localhost:9000', selected=selected, definition=catalogue['status_checks']['cf.registration'])
        require(not ok and fields['status'] == 'Unavailable' and 'PRIVATE_SENTINEL' not in str(fields), 'API failure leaked stderr')
    require('\n' not in status_report.scalar('fixture\nstatus: Registered') and '\x1b' not in status_report.scalar('\x1b[31mfixture'), 'Unsafe YAML scalar')
    require(status_report.scalar(' true ') == '\" true \"', 'Whitespace-bearing scalar changed')

    process = mock.Mock(pid=12345)
    process.communicate.side_effect = [subprocess.TimeoutExpired('fixture', 20), ('', '')]
    with mock.patch.object(status_report.subprocess, 'Popen', return_value=process) as launch, \
            mock.patch.object(status_report.os, 'killpg') as stop:
        try:
            status_report.run_verifier(env, 'http://localhost:19000')
        except subprocess.TimeoutExpired:
            pass
        else:
            raise AssertionError('API report timeout was swallowed')
        stop.assert_called_once_with(12345, status_report.signal.SIGKILL)
    args = launch.call_args.args[0]
    require('--report' in args and '--since' not in args and args[-1] == 'http://localhost:19000',
            'Status imposed hidden freshness requirements or ignored the API endpoint')


def status_exclusions(tb, catalogue, versions, fixtures):
    import status_report

    cases = ['cf.cfn', 'cf', 'cf.mgmt', 'ce.template', 'cf.cfn,scope.norm', 'scope.norm']
    for excluded in cases:
        values = {**fixtures, 'IOC_TESTBED__EXCLUDE': excluded}
        model, selected, external, deferred = tb.render(catalogue, versions, values)
        containers = {}
        for unit in selected:
            entry = catalogue['units'][unit]
            state = {'Status': 'exited', 'ExitCode': 0} if entry['role'] == 'job' else {'Status': 'running'}
            containers[entry['service']] = {'Id': 'public-' + unit, 'State': state}
        with mock.patch.object(tb, 'docker') as probe:
            rows = list(tb.assess_health(catalogue, selected, external, deferred, values, containers, verify_external=False))
            probe.assert_not_called()
        require(all(row[3] for row in rows), 'Excluded/deferred services failed managed readiness')
        require(all(row[1] == 'Excluded' for row in rows if row[0] in external), 'Excluded service was shown as probed')
        record = {'workspace': 'Default Workspace', 'cfn_name': 'fixture-cfn', 'cfn_id': 'public-cfn-id',
                  'ce_name': 'template-ce', 'ce_version': 'public-version', 'ce_status': 'online',
                  'ce_enabled': True, 'last_seen': None}
        result = subprocess.CompletedProcess([], 0, json.dumps(record), '')
        output = io.StringIO()
        with mock.patch.object(status_report, 'run_verifier', return_value=result) as invoke, contextlib.redirect_stdout(output):
            require(status_report.show_status(catalogue, model, rows, containers, values, {}),
                    'Excluded registration participant failed status')
        applicable = {'ce.template', 'cf.cfn', 'cf.mgmt'} <= selected
        require(invoke.call_count == int(applicable), 'Registration did not respect its selected participants')
        if 'cf.cfn' in external and 'ce.template' in selected:
            require('Not checked' in output.getvalue() and 'Required components not selected: cf.cfn' in output.getvalue(),
                    'CFN exclusion did not explain skipped registration')
        if deferred:
            require('Deferred: excluded prerequisite' in output.getvalue(), 'Deferred job was hidden or failed status')
    conflict = {'cfn': {'State': {'Status': 'running'}}}
    rows = list(tb.assess_health(catalogue, set(), {'cf.cfn'}, set(), {}, conflict, verify_external=False))
    require(not rows[0][3] and 'Conflict' in rows[0][1], 'A managed excluded container still present was ignored')
    with mock.patch.object(tb, 'docker', return_value=subprocess.CompletedProcess([], 0, '', '')) as probe:
        rows = list(tb.assess_health(catalogue, {'cf.mgmt'}, {'cf.cfn'}, set(), {},
                                   {'cf-mgmt': {'Id': 'public-id', 'State': {'Status': 'running'}}}))
        probe.assert_called_once()
    require(any(row[0] == 'cf.cfn' and row[1] == 'Verified healthy' for row in rows),
            'Explicit health lost external CFN verification')
    configured = json.loads(json.dumps(catalogue))
    configured['status_checks']['cf.registration']['requires'].append('scope.norm')
    with mock.patch.object(status_report, 'run_verifier') as invoke:
        fields, _, ok = status_report.registration([], {}, None,
            selected={'ce.template', 'cf.cfn', 'cf.mgmt'}, definition=configured['status_checks']['cf.registration'])
        require(ok and fields['status'] == 'Not checked' and 'scope.norm' in fields['reason'],
                'Registration ignored a catalogue-defined prerequisite')
        invoke.assert_not_called()
    configured['units']['scope.norm']['external_probe'] = {
        'origin': 'cf.mgmt', 'url_setting': 'IOC_TESTBED__SCOPE_API_URL',
        'default_url': 'http://public-fixture:8080', 'path': '/healthz'}
    with mock.patch.object(tb, 'docker', return_value=subprocess.CompletedProcess([], 0, '', '')) as probe:
        rows = list(tb.assess_health(configured, {'cf.mgmt'}, {'scope.norm'}, set(), {},
                                   {'cf-mgmt': {'Id': 'public-id', 'State': {'Status': 'running'}}}))
        require(probe.call_args.args[-1] == 'http://public-fixture:8080/healthz'
                and any(row[0] == 'scope.norm' and row[1] == 'Verified healthy' for row in rows),
                'External health probe is limited to CFN instead of the catalogue definition')
    configured['status_checks']['cf.registration']['requires'].append('unknown.fixture')
    metadata = {'catalogue': configured, 'versions': {'images': versions}}
    with mock.patch.dict(os.environ, {'IOC_TESTBED__INTERNAL_METADATA': json.dumps(metadata)}):
        try:
            tb.metadata()
        except tb.Error as error:
            require('Invalid status check prerequisites' in str(error), 'Invalid check dependency was not explained')
        else:
            raise AssertionError('Unknown check dependency could silently suppress registration')
    probe = configured['units']['scope.norm']['external_probe']
    invalid_probes = [{key: value for key, value in probe.items() if key != 'path'},
                      {**probe, 'default_url': ''}, {**probe, 'origin': 'scope.norm'}, 'not-a-definition']
    for invalid in invalid_probes:
        candidate = json.loads(json.dumps(catalogue))
        candidate['units']['scope.norm']['external_probe'] = invalid
        data = {'catalogue': candidate, 'versions': {'images': versions}}
        with mock.patch.dict(os.environ, {'IOC_TESTBED__INTERNAL_METADATA': json.dumps(data)}):
            try:
                tb.metadata()
            except tb.Error as error:
                require('Invalid external probe' in str(error), 'Malformed probe metadata produced an unclear error')
            else:
                raise AssertionError('Invalid or self-origin external probe was accepted')


def registration_api(tb, catalogue, versions, fixtures):
    from http.client import BadStatusLine, IncompleteRead
    import cf_registration as api

    cfn_id = 'public/cfn ?'
    documents = [
        {'nodes': [{'id': cfn_id, 'name': 'fixture-cfn', 'enabled': True, 'workspace_ids': ['workspace-id']}], 'total': 1},
        {'workspaces': [{'workspace_id': 'workspace-id', 'workspace_name': 'Default Workspace'}]},
        {'cognition_engines': [{'cfn_id': cfn_id, 'name': 'template-ce', 'version': 'public-version', 'enabled': True, 'status': 'online',
                               'last_seen': '2026-01-01T00:00:00Z', 'password': 'PRIVATE_SENTINEL'}], 'total': 1},
    ]
    opener = mock.Mock()
    responses = []
    for item in documents:
        response = mock.MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = json.dumps(item).encode()
        responses.append(response)
    opener.open.side_effect = responses
    with mock.patch.object(api, 'build_opener', return_value=opener) as build, \
            mock.patch.dict(os.environ, {'HTTP_PROXY': 'http://public-proxy.example:8080', 'NO_PROXY': ''}, clear=True):
        record = api.read_registration('http://localhost:19000', 'fixture-cfn', 'template-ce', token='public-api-token')
    require(all(call.args[0].proxies == {} for call in build.call_args_list),
            'Loopback API requests could disclose credentials to an environment proxy')
    urls = [call.args[0].full_url for call in opener.open.call_args_list]
    require(urls == ['http://localhost:19000/api/cognition-fabric-nodes',
                     'http://localhost:19000/api/cognitive-fabric-node/public%2Fcfn%20%3F/workspaces',
                     'http://localhost:19000/api/cognition-engines?cfn_id=public%2Fcfn+%3F'], 'Unexpected API requests or unsafe identity encoding')
    require(all(call.kwargs['timeout'] == 5 for call in opener.open.call_args_list), 'API requests are not bounded')
    require(all(call.args[0].get_header('Authorization') == 'Bearer public-api-token'
                and call.args[0].get_method() == 'GET' for call in opener.open.call_args_list),
            'Documented bearer authentication was missing or verification used a write request')
    require('PRIVATE_SENTINEL' not in json.dumps(record), 'Private API fields reached the report')
    api.verify_registration(record, cfn_id=cfn_id, since='2025-12-31T23:59:59Z')
    for kwargs in [{'cfn_id': 'other-node'}, {'since': record['last_seen']}, {'since': '2026-01-01'}]:
        try:
            api.verify_registration(record, **kwargs)
        except api.RegistrationError:
            pass
        else:
            raise AssertionError('API verification accepted a mismatched identity or timestamp')
    for changed in [{**record, 'ce_status': 'offline'}, {**record, 'ce_enabled': False}, {**record, 'last_seen': None}]:
        try:
            api.verify_registration(changed, since='2025-12-31T23:59:59Z')
        except api.RegistrationError:
            pass
        else:
            raise AssertionError('API verification accepted offline/disabled/missing timestamp state')
    variants = []
    for index, key, value in [(0, 'nodes', []), (1, 'workspaces', []), (2, 'cognition_engines', []), (0, 'nodes', 'invalid')]:
        changed = json.loads(json.dumps(documents))
        changed[index][key] = value
        variants.append(changed)
    inconsistent = json.loads(json.dumps(documents))
    inconsistent[0]['nodes'][0]['workspace_ids'] = ['other-workspace']
    variants.append(inconsistent)
    duplicate = json.loads(json.dumps(documents))
    duplicate[2]['cognition_engines'] *= 2
    variants.append(duplicate)
    multiple_versions = json.loads(json.dumps(documents))
    multiple_versions[2]['cognition_engines'].append({**multiple_versions[2]['cognition_engines'][0], 'version': 'old-version', 'enabled': False})
    with mock.patch.object(api, 'get_json', side_effect=multiple_versions):
        selected = api.read_registration('http://localhost:19000', 'fixture-cfn', 'template-ce')
    require(selected['ce_version'] == 'public-version', 'Single enabled CE version was not selected')
    with mock.patch.object(api, 'get_json', side_effect=duplicate):
        try:
            api.read_registration('http://localhost:19000', 'fixture-cfn', 'template-ce')
        except api.RegistrationError as error:
            require(str(error) == 'Management API reports several CE versions with the configured name',
                    'Multiple CE versions were confused with a missing registration')
        else:
            raise AssertionError('Multiple enabled CE versions accepted')
    for payloads in variants:
        with mock.patch.object(api, 'get_json', side_effect=payloads):
            try:
                api.read_registration('http://localhost:19000', 'fixture-cfn', 'template-ce')
            except (api.APIError, api.RegistrationError):
                pass
            else:
                raise AssertionError('Ambiguous or missing API registration accepted')
    for error in [api.HTTPError('PRIVATE_SENTINEL', 401, 'private', {}, None),
                  api.HTTPError('PRIVATE_SENTINEL', 302, 'private', {}, None), api.URLError('PRIVATE_SENTINEL'),
                  BadStatusLine('PRIVATE_SENTINEL'), IncompleteRead(b'PRIVATE_SENTINEL')]:
        with mock.patch.object(api, 'build_opener') as build:
            build.return_value.open.side_effect = error
            try:
                api.get_json('http://localhost:19000', '/api/cognition-fabric-nodes')
            except api.APIError as failure:
                require('PRIVATE_SENTINEL' not in str(failure), 'Private HTTP error was exposed')
            else:
                raise AssertionError('HTTP failure or redirect accepted')
    for payload in [b'PRIVATE_SENTINEL', b'[]', b'x' * (1024 * 1024 + 1)]:
        response = mock.MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = payload
        with mock.patch.object(api, 'build_opener') as build:
            build.return_value.open.return_value = response
            try:
                api.get_json('http://localhost:19000', '/api/cognition-fabric-nodes')
            except api.APIError:
                pass
            else:
                raise AssertionError('Malformed or oversized API body accepted')
    for url in ['file:///private', 'http://user:PRIVATE_SENTINEL@example.test', 'https://example.test?token=private',
                'http://management.example.test']:
        with mock.patch.object(api, 'build_opener') as build:
            try:
                api.get_json(url, '/api/cognition-fabric-nodes', token='public-api-token')
            except api.APIError:
                pass
            else:
                raise AssertionError('Unsupported Management API URL accepted')
            build.assert_not_called()

    spec = importlib.util.spec_from_file_location('cf_verifier_fixture', tb.ROOT / 'scripts/cf-verify-registration.py')
    verifier = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(verifier)
    model, *_ = tb.render(catalogue, versions, {**fixtures, 'IOC_TESTBED__CF_MGMT_PORT': '19000'})
    model['services']['cf-mgmt']['environment']['POSTGRES_HOST'] = 'external-database'
    result = subprocess.CompletedProcess([], 0, json.dumps(model), '')
    settings = subprocess.CompletedProcess([], 0, json.dumps({'token': 'public-api-token'}), '')
    with mock.patch.object(verifier.subprocess, 'run', side_effect=[result, settings]) as configure, \
            mock.patch.object(verifier, 'read_registration', return_value=record) as query, \
            mock.patch.object(sys, 'argv', ['cf-verify-registration.py', '--report']), contextlib.redirect_stdout(io.StringIO()):
        verifier.main()
    require([call.args[0] for call in configure.call_args_list]
            == [['task', 'config', 'IOC_TESTBED__EXCLUDE='], ['task', '_cf_registration_settings']],
            'Registration read anything besides testbed configuration and HTTP APIs')
    require(query.call_args.args[0] == 'http://localhost:19000', 'CLI API endpoint ignored configured host port')
    require(query.call_args.kwargs['token'] == 'public-api-token', 'CLI did not pass the configured API token')
