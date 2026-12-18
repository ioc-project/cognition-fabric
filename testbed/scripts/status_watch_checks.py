# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

"""Deterministic monitor checks with public fixtures and no Docker, network or live loop."""

import contextlib
import copy
from datetime import datetime, timedelta, timezone
import importlib.util
import io
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
from unittest import mock

import status_report as report
import status_watch as watch

NOW = datetime(2026, 1, 2, 12, 0, 0, tzinfo=timezone.utc)


def ago(seconds):
    return (NOW - timedelta(seconds=seconds)).isoformat()


def fixture(tb):
    catalogue = {'units': {}, 'status_checks': {'cf.registration': {
        'subject': 'cf.mgmt', 'origin': 'cf.mgmt', 'requires': ['cf.mgmt', 'cf.cfn']}}}
    model, containers = {'services': {}}, {}
    for unit, name in [('cf.cfn', 'cfn'), ('cf.mgmt', 'mgmt'), ('scope.api', 'scope'),
                       ('ce.template', 'template'), ('infra.otel', 'otel'),
                       ('infra.stopped', 'stopped'), ('infra.missing', 'missing'), ('infra.init', 'init')]:
        role = 'job' if name == 'init' else 'daemon'
        entry = {'service': name, 'role': role}
        service = {'environment': {}}
        if unit in ('cf.mgmt', 'scope.api'):
            entry['urls'] = {'api_url': {'port': 9000 if name == 'mgmt' else 8000, 'path': '/api/v1' if name == 'scope' else ''}}
            service['ports'] = [{'target': 9000 if name == 'mgmt' else 8000, 'published': '9000' if name == 'mgmt' else '8081'}]
        if unit in ('cf.mgmt', 'cf.cfn'):
            service['environment']['CFN_NAME'] = 'fixture-cfn'
        if unit == 'ce.template':
            entry['registration_name_env'] = 'CE_NAME'
            service['environment']['CE_NAME'] = 'template-ce'
        state = {'Status': 'running', 'StartedAt': ago(3660), 'FinishedAt': '0001-01-01T00:00:00Z'}
        if name in ('cfn', 'mgmt', 'scope', 'template'):
            state['Health'] = {'Status': 'healthy', 'Log': [{'End': ago(8), 'ExitCode': 0, 'Output': 'PRIVATE_SENTINEL'},
                                                         {'End': ago(2), 'ExitCode': 1}]}
            service['healthcheck'] = {'interval': '10s', 'test': ['CMD', 'PRIVATE_SENTINEL']}
        if name == 'mgmt':
            state['Health']['Log'] = []
        if name in ('init', 'stopped'):
            state.update(Status='exited', ExitCode=0 if name == 'init' else 2, FinishedAt=ago(65))
        catalogue['units'][unit] = entry
        model['services'][name] = service
        if name != 'missing':
            containers[name] = {'State': state, 'RestartCount': 0, 'Name': '/fixture-' + name}
    records = [{'name': 'template-ce', 'version': 'public-v1', 'status': 'online', 'enabled': True, 'last_seen': ago(3)},
               {'name': 'older-ce', 'version': 'old', 'status': 'offline', 'enabled': False, 'last_seen': ago(600)},
               {'name': 'external-ce', 'version': 'public-v1', 'status': 'online', 'enabled': True, 'last_seen': ago(120)}]
    payload = {'cfn_name': 'fixture-cfn', 'ces': records, 'password': 'PRIVATE_SENTINEL'}
    selected = set(catalogue['units'])
    rows = list(tb.assess_health(catalogue, selected, set(), set(), {}, containers, verify_external=False))
    with mock.patch.object(report, 'run_verifier', return_value=subprocess.CompletedProcess([], 0, json.dumps(payload), '')):
        snapshot = report.collect_status(catalogue, model, rows, containers, {}, {})
    snapshot.update(project='ioc-testbed', interval=2, color=False, inspection_at=NOW)
    snapshot['registration']['checked_at'] = NOW - timedelta(seconds=4)
    return catalogue, model, containers, rows, snapshot, payload


def check(tb, require):
    catalogue, model, containers, rows, snapshot, payload = fixture(tb)
    before = copy.deepcopy(snapshot)
    frame = watch.render_frame(snapshot, NOW, 140, None)
    require(frame == watch.render_frame(snapshot, NOW, 140, None) and snapshot == before, 'Monitor rendering mutates state')
    require('\n'.join(frame) == EXPECTED_FRAME, 'Wide monitor frame changed')
    require('PRIVATE_SENTINEL' not in str(snapshot) and 'public-v1' not in '\n'.join(frame), 'Private or hidden CE fields reached monitor')
    require(all(watch.cells(line) <= 140 for line in frame), 'Wide frame exceeds terminal width')
    for width in (140, 100, 80, 60):
        rendered = watch.render_frame(snapshot, NOW, width, None)
        for title in ('CF', 'SCOPE', 'CEs', 'INFRA', 'INITIALIZATION', 'Recent changes'):
            divider = title + ' ' + '-' * (width - len(title) - 1)
            require(divider in rendered and len(divider) == width, 'Section divider spacing/width changed')
            require(rendered[rendered.index(divider) - 1] == '', 'Section divider lost preceding blank line')
    require(all(watch.cells(watch.section_heading('INITIALIZATION', width)) <= width for width in (1, 2, 3, 10)),
            'Section title overflows very narrow terminals')
    projected = {r['unit']: r for r in watch.watch_rows(snapshot, NOW)}
    for unit, expected in [('ce.template', '3s ago'), ('scope.api', '8s ago'), ('infra.otel', 'now'),
                           ('infra.stopped', '1m ago'), ('infra.init', '1m ago'), ('external-ce', '2m ago'),
                           ('cf.mgmt', watch.DASH), ('infra.missing', watch.DASH)]:
        require(projected[unit]['seen'] == expected, 'Incorrect LAST SEEN source: ' + unit)
    require(projected['infra.otel']['up'] == '1h1m' and projected['infra.otel']['restarts'] == '0', 'Uptime/restart fields')
    require(projected['infra.stopped']['up'] == watch.DASH and projected['infra.missing']['restarts'] == watch.DASH, 'Stopped/missing metrics')
    for invalid in (None, '', 'not-a-date', '2026-01-02T12:00:00', '0001-01-01T00:00:00Z'):
        changed = copy.deepcopy(snapshot)
        changed['registration']['ces'][0]['last_seen'] = invalid
        require(next(r for r in watch.watch_rows(changed, NOW) if r['unit'] == 'ce.template')['seen'] == watch.DASH,
                'CE heartbeat fell back to its passing container probe')
    require(watch.elapsed(ago(-10), NOW) == 0 and watch.compact(3 * 86400) == '3d', 'Future/compact ages')
    changed = copy.deepcopy(snapshot)
    changed['registration']['ces'][0]['last_seen'] = ago(30)
    projected = {r['unit']: r for r in watch.watch_rows(changed, NOW)}
    require(projected['ce.template']['seen_code'] == 33 and projected['scope.api']['seen_code'] is None, 'Fresh/stale colour threshold')
    require(projected['infra.init']['seen_code'] == projected['external-ce']['seen_code'] == 90, 'Informational freshness colour')
    changed['registration']['ces'][0]['status'] = 'Offline'
    projected = {r['unit']: r for r in watch.watch_rows(changed, NOW)}
    require(projected['ce.template']['status'] == 'Healthy · Offline' and projected['ce.template']['code'] == 31,
            'Healthy container hides Offline CE')
    changed['color'] = True
    colored = '\n'.join(watch.render_frame(changed, NOW, 140, None))
    require('\033[31mHealthy · Offline' in colored and '\033[90molder-ce' in colored, 'Red/grey monitor styling')
    changed['registration']['ces'][0]['status'] = 'Online'
    require('\033[33m30s ago' in '\n'.join(watch.render_frame(changed, NOW, 140, None)), 'Stale heartbeat is not yellow')
    for width in (100, 80, 60):
        lines = watch.render_frame(snapshot, NOW, width, None)
        columns, _, _ = watch.layout(watch.watch_rows(snapshot, NOW), width)
        require(all(c in columns for c in ('UNIT', 'STATUS', 'URL')), 'Required columns dropped')
        require('UP' in columns or 'RESTARTS' not in columns, 'Column drop order changed')
        expected = list(watch.COLUMNS) if width == 100 else ['UNIT', 'STATUS', 'URL']
        require(columns == expected, 'Unexpected column set at width ' + str(width))
        require('LAST SEEN' in columns or not {'UP', 'RESTARTS'} & set(columns), 'Freshness dropped before other optional columns')
        require(all(watch.cells(line) <= width for line in lines), 'Narrow frame wraps outside its cells')
    require(watch.layout(watch.watch_rows(snapshot, NOW), 60)[1]['UNIT'] >= 10, 'Narrow table hides unit identities')
    wider = copy.deepcopy(snapshot)
    next(r for r in wider['units'] if r['unit'] == 'scope.api')['urls']['api_url'] += '/more'
    require(watch.layout(watch.watch_rows(wider, NOW), 100)[0] == ['UNIT', 'STATUS', 'UP', 'LAST SEEN', 'URL'],
            'A 100-cell table did not drop restarts first')
    changed = copy.deepcopy(snapshot)
    changed['units'][0]['status'] = 'Very long state ' * 12
    changed['units'][0]['urls'] = {'api_url': 'https://example.invalid/' + 'long-path/' * 20}
    narrow_lines = watch.render_frame(changed, NOW, 60, None)
    require(all(watch.cells(line) <= 60 for line in narrow_lines), 'Long status/URL corrupts narrow layout')
    columns, widths, _ = watch.layout(watch.watch_rows(changed, NOW), 60)
    start = sum(widths[c] + 2 for c in columns[:columns.index('URL')])
    first = next(i for i, line in enumerate(narrow_lines) if line.startswith('ce.template'))
    recovered_url = narrow_lines[first][start:].rstrip()
    for line in narrow_lines[first + 1:]:
        if line[:widths['UNIT']].strip():
            break
        recovered_url += line[start:].rstrip()
    require(recovered_url == changed['units'][0]['urls']['api_url'], 'Wrapped URL lost its path')
    require(watch.shorten('unit-name-is-long', 5) == 'unit…' and watch.cells('界e\u0301') == 3, 'Unicode display widths')
    changed['registration']['fields']['cfn'] = '\033]52;c;unsafe\a\nname'
    require(not any(c in '\n'.join(watch.render_frame(changed, NOW, 60, None)) for c in ('\033', '\a', '\x9b')), 'Terminal control injection')
    for excluded in ('cf.cfn', 'cf.mgmt'):
        filtered = copy.deepcopy(model)
        filtered['services'].pop(catalogue['units'][excluded]['service'])
        chosen = set(catalogue['units']) - {excluded}
        assessed = list(tb.assess_health(catalogue, chosen, {excluded}, set(), {}, {}, verify_external=False))
        assessed = [(u, 'Healthy', 32, True) if u == 'ce.template' or u == 'cf.mgmt' and excluded != 'cf.mgmt' else r
                    for r in assessed for u in [r[0]]]
        with mock.patch.object(report, 'run_verifier') as verify:
            data = report.collect_status(catalogue, filtered, assessed, {}, {}, {})
        verify.assert_not_called()
        ce = next(r for r in watch.watch_rows(data, NOW) if r['unit'] == 'ce.template')
        require(ce['ready'] and ce['code'] == 32 and ce['seen'] == watch.DASH and 'Not ' in ce['status'],
                'Excluded registration prerequisites degraded container readiness')
    changed = copy.deepcopy(snapshot)
    changed['registration']['ces'].append({**changed['registration']['ces'][0], 'enabled': False, 'version': 'old'})
    require(len([r for r in watch.watch_rows(changed, NOW) if r['unit'] == 'ce.template' and r.get('registered_only')]) == 1, 'Old disabled version hidden')
    initial = watch.advance(None, snapshot, NOW)
    require(not initial['history'] and not initial['changed'], 'Initial observation fabricated changes')
    state = initial
    transition_index = next(i for i, row in enumerate(snapshot['units']) if row['unit'] == 'cf.cfn')
    for n in range(7):
        changed = copy.deepcopy(snapshot)
        changed['units'][transition_index]['status'] = 'State ' + str(n)
        state = watch.advance(state, changed, NOW + timedelta(seconds=n))
    require(len(state['history']) == 5 and state['history'][0][3] == 'State 6' and state['history'][-1][3] == 'State 2', 'Change history order/limit')
    changed['watch_state'] = state
    require(watch.render_frame(changed, NOW, 80, initial) == watch.render_frame(changed, NOW, 80, initial), 'Resize mutates history')
    next_state = watch.advance(state, changed, NOW)
    require(not next_state['changed'], 'Unchanged refresh repeats bold')
    changed['color'] = True
    require('\033[1;' in '\n'.join(watch.render_frame(changed, NOW, 80, initial)), 'Changed row lacks bold')
    changed['watch_state'] = next_state
    require('\033[1;' not in '\n'.join(watch.render_frame(changed, NOW, 80, state)), 'Bold lasts multiple refreshes')
    pending = copy.deepcopy(snapshot)
    pending['registration'] = {'fields': {'status': 'Checking'}, 'code': 33, 'ok': False, 'ces': []}
    initial = watch.advance(None, pending, NOW)
    require(not watch.advance(initial, snapshot, NOW)['history'], 'First registration result flooded history')
    stale = copy.deepcopy(snapshot)
    stale['registration'].update(fields={'status': 'Unavailable'}, stale=True)
    recovered = watch.advance(watch.advance(watch.advance(None, snapshot, NOW), stale, NOW), snapshot, NOW)
    require(not any(row[1] in ('external-ce', 'older-ce') for row in recovered['history']), 'API blip fabricated registry membership')
    for registration_status in ('Not checked', 'Not applicable', 'Checking', 'Unavailable', 'Failed'):
        pending = copy.deepcopy(snapshot)
        pending['registration'] = {'fields': {'status': registration_status}, 'code': 90, 'ok': True, 'ces': []}
        initial = watch.advance(None, pending, NOW)
        changed = copy.deepcopy(pending)
        ce = next(row for row in changed['units'] if row['unit'] == 'ce.template')
        ce.update(status='Exited (1): daemon stopped', ready=False, code=31)
        updated = watch.advance(initial, changed, NOW)
        require(updated['history'] and 'ce.template' in updated['changed'],
                'CE container changes hidden while registration ' + registration_status)
    ambiguous = copy.deepcopy(snapshot)
    ambiguous['registration']['ces'].append({**ambiguous['registration']['ces'][0], 'version': 'public-v2'})
    initial = watch.advance(None, ambiguous, NOW)
    resolved = copy.deepcopy(ambiguous)
    resolved['registration']['ces'][-1]['enabled'] = False
    updated = watch.advance(initial, resolved, NOW)
    require(not any(row[1] == 'ce.template' and row[3] == watch.DASH for row in updated['history']),
            'A consumed registration was falsely recorded as removed')
    initial = watch.advance(None, snapshot, NOW)
    ambiguous = copy.deepcopy(snapshot)
    ambiguous['registration']['ces'].append({**ambiguous['registration']['ces'][0], 'version': 'public-v2'})
    updated = watch.advance(initial, ambiguous, NOW)
    require(sum(row[1] == 'ce.template' and row[2] == watch.DASH for row in updated['history']) == 1,
            'An existing consumed registration was falsely recorded as newly added')
    for value in ('0', '-1', '', '1.5', 'oops', '١'):
        try:
            watch.interval({'IOC_TESTBED__WATCH_INTERVAL': value})
        except ValueError:
            pass
        else:
            require(False, 'Invalid watch interval accepted')
    require(watch.interval({}) == 2 and watch.interval({'IOC_TESTBED__WATCH_INTERVAL': '1'}) == 1, 'Refresh defaults')
    with mock.patch.dict(tb.os.environ, {'IOC_TESTBED__WATCH_INTERVAL': '3',
            'IOC_TESTBED__INTERNAL_CONTEXT': json.dumps({'IOC_TESTBED__WATCH_INTERVAL': '4'}),
            'IOC_TESTBED__INTERNAL_CALLER': json.dumps({'IOC_TESTBED__WATCH_INTERVAL': '5'})}, clear=True):
        require(watch.interval(tb.effective()) == 5, 'Explicit watch interval precedence changed')
    ce_name_checks(catalogue, model, containers, rows, snapshot, require)
    process_checks(tb, catalogue, model, rows, require)
    cleanup_failure_check(tb, catalogue, model, require)
    startup_checks(tb, catalogue, require)
    refresh_checks(tb, catalogue, model, containers, snapshot, require)


def process_checks(tb, catalogue, model, rows, require):
    context = report.registration_context(catalogue, model, {}, {}, {})
    worker = watch.RegistrationWorker(context)
    with mock.patch.object(watch.threading, 'Thread') as launch:
        launch.return_value.is_alive.return_value = True
        worker.poll(rows, 0)
        worker.poll(rows, 100)
        require(launch.call_count == 1, 'Overlapping verifier checks')
        launch.return_value.is_alive.return_value = False
        worker.poll(rows, 5)
        require(launch.call_count == 1, 'Verifier interval is less than ten seconds')
        worker.poll(rows, 10)
        require(launch.call_count == 2, 'Verifier does not reschedule')
        launch.return_value.is_alive.return_value = False
        worker.close()
        require(worker.cancel.is_set(), 'Quit did not cancel verifier')
        require(launch.return_value.join.call_count >= 1, 'Worker was not joined')
    child = mock.Mock(pid=12345)
    child.communicate.side_effect = [subprocess.TimeoutExpired('fixture', .2), ('', '')]
    cancel = mock.Mock()
    cancel.is_set.side_effect = [False, False, True]
    with mock.patch.object(report.subprocess, 'Popen', return_value=child) as launch, mock.patch.object(report.os, 'killpg') as kill:
        try:
            report.run_verifier({}, 'http://localhost:9000', cancel=cancel, resolved=True)
        except InterruptedError:
            pass
        else:
            require(False, 'Cancelled verifier returned success')
        kill.assert_called_once_with(12345, signal.SIGKILL)
        require('--resolved-settings' in launch.call_args.args[0], 'Watch verifier reloads configuration')
    child = mock.Mock(pid=12346)
    child.communicate.return_value = ('', '')
    with mock.patch.object(report.subprocess, 'Popen', return_value=child), \
            mock.patch.object(report.os, 'killpg') as kill, \
            mock.patch.object(report.time, 'monotonic', side_effect=[0, 21]):
        try:
            report.run_verifier({}, 'http://localhost:9000', cancel=threading.Event(), resolved=True)
        except subprocess.TimeoutExpired:
            pass
        else:
            require(False, 'Verifier exceeded its overall deadline')
        kill.assert_called_once_with(12346, signal.SIGKILL)
    worker = watch.RegistrationWorker(context)
    worker.thread = mock.Mock()
    worker.thread.is_alive.return_value = True
    worker.results.put({'fields': {'status': 'Registered'}, 'code': 32, 'ok': True,
                        'ces': [{'name': 'external', 'version': 'public', 'status': 'Online', 'enabled': True, 'last_seen': ago(1)}],
                        'checked_at': NOW})
    current = worker.poll(rows, 0)
    require(worker.poll(rows, 1)['checked_at'] == NOW, 'Running check changed completed-result age')
    worker.results.put({'fields': {'status': 'Unavailable'}, 'code': 33, 'ok': False, 'ces': [], 'checked_at': NOW})
    failed = worker.poll(rows, 2)
    require(failed['fields']['status'] == 'Unavailable' and failed['stale'] and failed['ces'] == current['ces'],
            'API failure hides failure or fabricates membership removal')
    worker.thread.is_alive.return_value = False
    worker.close()
    spec = importlib.util.spec_from_file_location('watch_verifier_fixture', Path(report.ROOT) / 'scripts/cf-verify-registration.py')
    verifier = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(verifier)
    with mock.patch.dict(verifier.os.environ, {'IOC_TESTBED__CFN_NAME': 'fixture-cfn'}, clear=True), \
            mock.patch.object(verifier, 'read_registrations', return_value={'ces': []}) as read, \
            mock.patch.object(verifier.subprocess, 'run', side_effect=AssertionError('Unexpected Task discovery')), \
            mock.patch.object(sys, 'argv', ['cf-verify-registration.py', '--report-ces', '--api-url', 'http://localhost:9000', '--resolved-settings']), \
            contextlib.redirect_stdout(io.StringIO()):
        verifier.main()
        verifier.main()
        require(read.call_count == 2, 'Resolved registration did not use public API helper')
    with mock.patch.object(watch.sys.stdout, 'isatty', return_value=False), \
            mock.patch.object(tb, 'project_containers', side_effect=AssertionError('Unexpected inspect')):
        try:
            watch.require_terminal()
        except ValueError as error:
            require(str(error) == watch.TERMINAL_ERROR, 'Non-terminal diagnostic changed')
        else:
            require(False, 'Non-terminal watch accepted')
    attrs = [0, 0, 0, watch.termios.ECHO | watch.termios.ICANON | watch.termios.ISIG, 0, 0, [0] * 32]
    with mock.patch.object(watch, 'require_terminal'), mock.patch.object(watch.sys.stdin, 'isatty', return_value=True), \
            mock.patch.object(watch.sys.stdin, 'fileno', return_value=99), \
            mock.patch.object(watch.termios, 'tcgetattr', return_value=attrs), \
            mock.patch.object(watch.termios, 'tcsetattr') as set_mode:
        try:
            with watch.terminal_input():
                raise RuntimeError('fixture')
        except RuntimeError:
            pass
        require(set_mode.call_args_list[-1].args[2] == attrs, 'Terminal mode not restored after exception')
        require(set_mode.call_args_list[0].args[2][3] == 0, 'Startup Ctrl+C still signals parent Task')
    with mock.patch.object(watch.select, 'select', return_value=([99], [], [])), \
            mock.patch.object(watch.os, 'read', return_value=b'\x03') as read:
        require(watch.quit_input(99), 'Buffered startup Ctrl+C ignored')
        read.assert_called_once()
    child = mock.Mock(returncode=0)
    child.poll.return_value = None
    child.wait.side_effect = [KeyboardInterrupt(), 0]
    with mock.patch.object(watch, 'terminal_input', return_value=contextlib.nullcontext(99)), \
            mock.patch.object(watch, 'signals', return_value=contextlib.nullcontext()), \
            mock.patch.object(watch, 'foreground', return_value=contextlib.nullcontext()), \
            mock.patch.object(watch, 'wait_group'), \
            mock.patch.object(watch.os, 'killpg') as kill, \
            mock.patch.object(watch.subprocess, 'Popen', return_value=child):
        require(watch.run_entry(['task'], {}, Path('.')) == 0, 'Nested startup interrupt returned nonzero')
        kill.assert_called_once_with(child.pid, signal.SIGINT)
    with mock.patch.object(watch, 'terminal_input', return_value=contextlib.nullcontext(99)), \
            mock.patch.object(watch, 'signals', return_value=contextlib.nullcontext()), \
            mock.patch.object(watch, 'quit_input', return_value=True), \
            mock.patch.object(watch, 'RegistrationWorker') as worker_class, \
            mock.patch.object(tb, 'project_containers', side_effect=AssertionError('Unexpected inspection')), \
            mock.patch.object(watch, 'require_terminal'), contextlib.redirect_stdout(io.StringIO()) as output:
        watch.run(tb, catalogue, model, set(catalogue['units']), set(), set(), {})
        worker_class.return_value.close.assert_called_once()
        require('\033[?25h\033[?1049l' in output.getvalue(), 'Quit did not restore terminal display')


EXPECTED_FRAME = 'IoC testbed · ioc-testbed · every 2s · 12:00:00   6/8 ready\nCF registration: Registered · cfn fixture-cfn · checked 4s ago\nUNIT           STATUS                      UP    RESTARTS  LAST SEEN  URL\n\nCF -----------------------------------------------------------------------------------------------------------------------------------------\ncf.cfn         Healthy                     1h1m  0         8s ago     –\ncf.mgmt        Healthy                     1h1m  0         –          http://localhost:9000\n\nSCOPE --------------------------------------------------------------------------------------------------------------------------------------\nscope.api      Healthy                     1h1m  0         8s ago     http://localhost:8081/api/v1\n\nCEs ----------------------------------------------------------------------------------------------------------------------------------------\nce.template    Healthy · Online            1h1m  0         3s ago     –\nolder-ce       Offline · disabled          –     –         10m ago    (registered only)\nexternal-ce    Online · enabled            –     –         2m ago     (registered only)\n\nINFRA --------------------------------------------------------------------------------------------------------------------------------------\ninfra.missing  Not created                 –     –         –          –\ninfra.otel     Running                     1h1m  0         now        –\ninfra.stopped  Exited (2): daemon stopped  –     0         1m ago     –\n\nINITIALIZATION -----------------------------------------------------------------------------------------------------------------------------\ninfra.init     Exited (0)                  –     0         1m ago     –\n\nRecent changes -----------------------------------------------------------------------------------------------------------------------------\nq quit'


def cleanup_failure_check(tb, catalogue, model, require):
    with mock.patch.object(watch, 'terminal_input', return_value=contextlib.nullcontext(99)), \
            mock.patch.object(watch, 'signals', return_value=contextlib.nullcontext()), \
            mock.patch.object(watch, 'quit_input', return_value=True), \
            mock.patch.object(watch, 'RegistrationWorker') as worker_class, \
            mock.patch.object(watch, 'require_terminal'), contextlib.redirect_stdout(io.StringIO()) as output:
        worker_class.return_value.close.side_effect = RuntimeError('fixture cleanup')
        try:
            watch.run(tb, catalogue, model, set(catalogue['units']), set(), set(), {})
        except RuntimeError:
            pass
        else:
            require(False, 'Cleanup exception was swallowed')
        require('\033[?25h\033[?1049l' in output.getvalue(), 'Cleanup exception left alternate screen/cursor active')


def startup_checks(tb, catalogue, require):
    for mode, stage in [('entry', 'effective'), ('runtime', 'metadata'), ('runtime', 'render')]:
        args = ['testbed.py', mode] + (['status:watch'] if mode == 'entry' else [])
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(sys, 'argv', args))
            stack.enter_context(mock.patch.dict(tb.os.environ, {'IOC_TESTBED__INTERNAL_ACTION': 'status:watch'}, clear=True))
            stack.enter_context(mock.patch.object(watch, 'require_terminal'))
            stack.enter_context(mock.patch.object(watch, 'terminal_input', return_value=contextlib.nullcontext(99)))
            stack.enter_context(mock.patch.object(watch, 'signals', return_value=contextlib.nullcontext()))
            stack.enter_context(mock.patch.object(watch, 'quit_input', return_value=False))
            stack.enter_context(mock.patch.object(tb, 'metadata', return_value=(catalogue, {})))
            stack.enter_context(mock.patch.object(tb, 'effective', return_value={}))
            stack.enter_context(mock.patch.object(tb, 'public_keys', return_value=set()))
            stack.enter_context(mock.patch.object(tb, 'contained'))
            stack.enter_context(mock.patch.object(tb, 'static_check'))
            stack.enter_context(mock.patch.object(tb, stage, side_effect=KeyboardInterrupt()))
            require(tb.main() is None, 'Startup interrupt was not a clean watch exit')
    with mock.patch.object(watch.os, 'tcgetpgrp', return_value=100), \
            mock.patch.object(watch.os, 'tcsetpgrp') as foreground, \
            mock.patch.object(watch.signal, 'signal', return_value='previous') as handler:
        try:
            with watch.foreground(99, 200):
                raise RuntimeError('fixture')
        except RuntimeError:
            pass
        require(foreground.call_args_list == [mock.call(99, 200), mock.call(99, 100)],
                'Foreground process group was not restored')
        require(handler.call_args_list == [mock.call(signal.SIGTTOU, signal.SIG_IGN),
                                          mock.call(signal.SIGTTOU, 'previous')],
                'Background tty signal handler was not restored')
    with mock.patch.object(watch.os, 'killpg', side_effect=[None, ProcessLookupError()]) as probe, \
            mock.patch.object(watch.time, 'monotonic', return_value=0), mock.patch.object(watch.time, 'sleep') as pause:
        watch.wait_group(123)
        require(probe.call_args_list == [mock.call(123, 0), mock.call(123, 0)], 'Group completion ignored remaining descendants')
        pause.assert_called_once_with(.02)
    with mock.patch.object(watch.os, 'killpg', side_effect=[None, None, ProcessLookupError()]) as probe, \
            mock.patch.object(watch.time, 'monotonic', return_value=0), mock.patch.object(watch.time, 'sleep'):
        watch.wait_group(123, deadline=0)
        require(probe.call_args_list == [mock.call(123, 0), mock.call(123, signal.SIGKILL), mock.call(123, 0)],
                'Group cleanup timeout did not target only the owned group')
    owner = report.VerifierOwner()
    child = mock.Mock(pid=12347)
    child.communicate.return_value = ('', '')
    def late_spawn(*args, **kwargs):
        owner.stop()
        return child
    with mock.patch.object(report.subprocess, 'Popen', side_effect=late_spawn), \
            mock.patch.object(report.os, 'killpg') as kill:
        try:
            report.run_verifier({}, 'http://localhost:9000', cancel=owner.cancel, owner=owner, resolved=True)
        except InterruptedError:
            pass
        else:
            require(False, 'Late-spawn cancellation was ignored')
        require(kill.call_count >= 1 and owner.process is None, 'Late-spawn child not killed/reaped/released')
        child.communicate.assert_called_once_with(timeout=1)
    for number in (signal.SIGINT, signal.SIGTERM):
        handlers = []
        child = mock.Mock(returncode=0)
        fired = [False]
        def save_handler(handler, **kwargs):
            handlers.append(handler)
            return contextlib.nullcontext()
        def poll():
            if not fired[0]:
                fired[0] = True
                handlers[0](number, None)
            return None
        child.poll.side_effect = poll
        with mock.patch.object(watch, 'terminal_input', return_value=contextlib.nullcontext(99)), \
                mock.patch.object(watch, 'signals', side_effect=save_handler), \
                mock.patch.object(watch, 'foreground', return_value=contextlib.nullcontext()), \
                mock.patch.object(watch, 'wait_group'), \
                mock.patch.object(watch.os, 'killpg') as kill, \
                mock.patch.object(watch.subprocess, 'Popen', return_value=child):
            require(watch.run_entry(['task'], {}, Path('.')) == 0, 'Explicit signal did not exit zero')
            kill.assert_called_once_with(child.pid, number)
            child.wait.assert_called_once()
            require(0 <= child.wait.call_args.kwargs['timeout'] <= watch.CHILD_SHUTDOWN_TIMEOUT, 'Signal grace is unbounded')


def refresh_checks(tb, catalogue, model, containers, snapshot, require):
    class TerminalBuffer(io.StringIO):
        def fileno(self):
            return 99
    records = [{**value, 'Config': {'Labels': {'com.docker.compose.service': key}}} for key, value in containers.items()]
    next(r for r in records if r['Config']['Labels']['com.docker.compose.service'] == 'mgmt')['NetworkSettings'] = {
        'Ports': {'9000/tcp': [{'HostIp': '127.0.0.1', 'HostPort': '19000'}]}}
    for first_failure in (False, True):
        resize = []
        def save_signals(handler, **kwargs):
            resize.append(kwargs['resize'])
            return contextlib.nullcontext()
        selects = [0]
        def select_step(*args):
            selects[0] += 1
            if selects[0] == 1:
                resize[0](None, None)
            return [], [], []
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(watch, 'terminal_input', return_value=contextlib.nullcontext(99)))
            stack.enter_context(mock.patch.object(watch, 'signals', side_effect=save_signals))
            stack.enter_context(mock.patch.object(watch, 'require_terminal'))
            stack.enter_context(mock.patch.object(watch, 'quit_input', side_effect=[False, False, True] if first_failure else [False, False, False, False, True]))
            stack.enter_context(mock.patch.object(watch, 'wall_now', return_value=NOW))
            stack.enter_context(mock.patch.object(watch.time, 'monotonic', side_effect=[0, 0, 0] if first_failure else [0, 0, 0, 1, 1, 2, 2, 2]))
            stack.enter_context(mock.patch.object(watch.select, 'select', side_effect=select_step))
            stack.enter_context(mock.patch.object(watch.os, 'get_terminal_size', return_value=os.terminal_size((140, 50))))
            stack.enter_context(mock.patch.object(watch, 'color_enabled', return_value=True))
            worker_class = stack.enter_context(mock.patch.object(watch, 'RegistrationWorker'))
            worker_class.return_value.poll.return_value = snapshot['registration']
            inspect = stack.enter_context(mock.patch.object(tb, 'project_containers', side_effect=[tb.Error('fixture')] if first_failure else [records, tb.Error('fixture')]))
            metadata = stack.enter_context(mock.patch.object(tb, 'metadata', side_effect=AssertionError('Metadata reloaded')))
            model_render = stack.enter_context(mock.patch.object(tb, 'render', side_effect=AssertionError('Model reloaded')))
            render = stack.enter_context(mock.patch.object(watch, 'render_frame', wraps=watch.render_frame))
            reducer = stack.enter_context(mock.patch.object(watch, 'advance', wraps=watch.advance))
            output = stack.enter_context(contextlib.redirect_stdout(TerminalBuffer()))
            watch.run(tb, catalogue, model, set(catalogue['units']), set(), set(), {})
            metadata.assert_not_called()
            model_render.assert_not_called()
            require(inspect.call_count == (1 if first_failure else 2) and all(c.kwargs == {'timeout': 2} for c in inspect.call_args_list),
                    'Refresh inspection count/timeout differs')
            require(reducer.call_count == inspect.call_count, 'Resize advanced history')
            require(render.call_args.args[0]['color'], 'Colour policy absent from snapshot')
            if first_failure:
                require(all(row['status'] == 'Unknown' for row in render.call_args.args[0]['units']), 'First failed inspection invented missing containers')
                require('container state is unknown' in output.getvalue(), 'Initial inspection failure is hidden')
            else:
                require('Docker state unavailable; showing last inspection' in output.getvalue(), 'Stale inspection is hidden')
                require(render.call_count == 3 and render.call_args_list[0].args[0] == render.call_args_list[1].args[0],
                        'Resize changed the data/history snapshot')
            if not first_failure:
                require(all(call.kwargs['api_url'] == 'http://localhost:19000'
                            for call in worker_class.return_value.poll.call_args_list),
                        'Registration ignored the live Management binding')
            worker_class.return_value.close.assert_called_once()


def ce_name_checks(catalogue, model, containers, rows, snapshot, require):
    catalogue = copy.deepcopy(catalogue)
    catalogue['units']['ce.demo'] = {'service': 'demo', 'role': 'daemon', 'registration_name_env': 'CUSTOM_CE_NAME'}
    all_services = {**model['services'], 'demo': {'environment': {'CUSTOM_CE_NAME': 'renamed$$demo'}}}
    names = report.ce_registration_names(catalogue, all_services)
    require(names['ce.demo'] == 'renamed$demo', 'Configured CE name was not resolved literally')
    result = copy.deepcopy(snapshot['registration'])
    result['fields']['ces'].append({'name': 'renamed$demo', 'version': 'public', 'status': 'Offline', 'enabled': False})
    result['ces'].append({'name': 'renamed$demo', 'version': 'public', 'status': 'Offline', 'enabled': False, 'last_seen': ago(60)})
    original = copy.deepcopy(result)
    data = report.collect_status(catalogue, model, rows, containers, {}, {}, registration_result=result, ce_names=names)
    require(result == original and data['ok'] == snapshot['ok'], 'Name formatting changed shared API data or readiness')
    projected = next(row for row in watch.watch_rows(data, NOW) if row['key'][0] == 'registered' and row['unit'] == 'ce.demo')
    require(projected['url'] == '(registered only)' and projected['disabled'], 'Registered-only identity became a managed service')
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        report.print_status(data)
    require('name: "renamed$demo"' in output.getvalue() and 'unit: ce.demo' in output.getvalue(),
            'Standard status lost either canonical unit or actual registration name')
    require('unit' not in next(ce for ce in data['registration']['fields']['ces'] if ce['name'] == 'external-ce'),
            'Unknown CE received an invented unit ID')
    before = watch.advance(None, data, NOW)
    removed = copy.deepcopy(data)
    removed['registration']['ces'] = [ce for ce in removed['registration']['ces'] if ce['name'] != 'renamed$demo']
    after = watch.advance(before, removed, NOW)
    require(any(item[1] == 'ce.demo' and item[3] == watch.DASH for item in after['history']),
            'Removal history used a different identity from its row')
    names['ce.alias'] = 'renamed$demo'
    ambiguous = report.collect_status(catalogue, model, rows, containers, {}, {}, registration_result=result, ce_names=names)
    require(any(row['unit'] == 'renamed$demo' for row in watch.watch_rows(ambiguous, NOW)), 'Ambiguous alias was guessed')
    require('unit' not in ambiguous['registration']['fields']['ces'][-1], 'Standard status guessed an ambiguous alias')
