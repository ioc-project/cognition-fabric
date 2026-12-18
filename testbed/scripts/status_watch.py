# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

"""Read-only terminal monitor; rendering and transition reduction perform no I/O."""

from contextlib import contextmanager
from datetime import datetime
import copy
import os
import queue
import re
import select
import signal
import subprocess
import sys
import termios
import threading
import time
import unicodedata

from console import color_enabled, colorize
import status_report

DASH = '–'
TERMINAL_ERROR = 'status:watch needs a terminal; use task status'
COLUMNS = ('UNIT', 'STATUS', 'UP', 'RESTARTS', 'LAST SEEN', 'URL')
GROUP_TITLES = {'cf': 'CF', 'scope': 'SCOPE', 'ces': 'CEs', 'infra': 'INFRA', 'initialization': 'INITIALIZATION'}
UNSET = object()
CHILD_SHUTDOWN_TIMEOUT = 15


def require_terminal():
    if not sys.stdout.isatty():
        raise ValueError(TERMINAL_ERROR)


def wall_now():
    return datetime.now().astimezone()


def registration_keys(records):
    occurrences, keys = {}, []
    for ce in records:
        pair = (ce['name'], ce['version'])
        ordinal = occurrences.get(pair, 0)
        occurrences[pair] = ordinal + 1
        keys.append(('registered', *pair, ordinal))
    return keys


def interval(values):
    value = values.get('IOC_TESTBED__WATCH_INTERVAL', '2')
    if not re.fullmatch(r'[0-9]+', value) or int(value) < 1:
        raise ValueError('IOC_TESTBED__WATCH_INTERVAL must be an integer of at least 1 second')
    return int(value)


def clean(value):
    return ''.join(char for char in str(value) if unicodedata.category(char) not in ('Cc', 'Cf', 'Cs'))


def cells(value):
    return sum(0 if unicodedata.combining(c) else 2 if unicodedata.east_asian_width(c) in ('W', 'F') else 1
               for c in value)


def chunks(value, width):
    lines, line, size = [], '', 0
    for char in value:
        length = cells(char)
        if line and size + length > width:
            lines.append(line)
            line, size = '', 0
        line += char if length <= width else '…'
        size += min(length, width)
    return lines + [line]


def shorten(value, width):
    if cells(value) <= width:
        return value
    if width == 1:
        return '…'
    result = ''
    for char in value:
        if cells(result + char) > width - 1:
            break
        result += char
    return result + '…'


def stamp(value):
    if not isinstance(value, str):
        return None
    try:
        result = datetime.fromisoformat(value.replace('Z', '+00:00'))
        return result if result.tzinfo is not None and result.year > 1 else None
    except ValueError:
        return None


def elapsed(value, now):
    date = stamp(value) if isinstance(value, str) else value
    if not isinstance(date, datetime) or date.tzinfo is None:
        return None
    return max(0, int((now - date).total_seconds()))


def compact(seconds):
    if seconds is None:
        return DASH
    if seconds < 60:
        return f'{seconds}s'
    if seconds < 3600:
        return f'{seconds // 60}m'
    if seconds < 86400:
        return f'{seconds // 3600}h' + (f'{seconds % 3600 // 60}m' if seconds % 3600 // 60 else '')
    return f'{seconds // 86400}d'


def health_interval(healthcheck):
    value = healthcheck.get('interval', '')
    if not isinstance(value, str) or healthcheck.get('disable') or healthcheck.get('test') == ['NONE']:
        return 30
    parts = re.findall(r'([0-9]+(?:\.[0-9]+)?)(ns|us|µs|ms|s|m|h)', value)
    if ''.join(a + b for a, b in parts) != value:
        return 30
    factors = {'ns': 1e-9, 'us': 1e-6, 'µs': 1e-6, 'ms': .001, 's': 1, 'm': 60, 'h': 3600}
    result = sum(float(a) * factors[b] for a, b in parts)
    return result or 30


def watch_rows(snapshot, now):
    """Project independently sourced container and registration evidence into rows."""
    result, consumed = [], set()
    reg = snapshot['registration']
    records = reg.get('ces', [])
    reg_status = reg['fields']['status']
    skipped = reg_status in ('Not checked', 'Not applicable')
    known = reg_status == 'Registered' and not reg.get('stale')
    for source in snapshot['units']:
        row = dict(source)
        state = row['state']
        seen, instant = None, False
        if state.get('Status') == 'restarting':
            row['status'] += f' (exit {state.get("ExitCode") if state.get("ExitCode") is not None else "unknown"})'
        row['container_status'] = clean(row['status'])
        if row.get('ce_name'):
            matching = [(i, ce) for i, ce in enumerate(records) if ce['name'] == row['ce_name']]
            enabled = [(i, ce) for i, ce in matching if ce['enabled']]
            match = enabled[0][1] if len(enabled) == 1 else None
            if match is not None:
                consumed.add(enabled[0][0])
            if skipped:
                row['neutral_suffix'] = ' · ' + reg_status
                row['status'] += row['neutral_suffix']
            else:
                status = (match['status'] if match else 'Ambiguous' if len(enabled) > 1 else
                          'Disabled' if matching else 'Missing') if known else reg_status
                row['status'] += ' · ' + status
                row['ready'] = row['ready'] and known and match is not None and match['status'].lower() == 'online'
                row['code'] = 32 if row['ready'] else 31
                seen = match.get('last_seen') if known and match else None
        elif not row.get('ce_unit'):
            if state.get('Status') != 'running':
                seen = state.get('FinishedAt')
            elif state.get('Health') or (row.get('healthcheck') and not row['healthcheck'].get('disable')
                    and row['healthcheck'].get('test') != ['NONE']):
                passing = [stamp(log.get('End')) for log in (state.get('Health', {}).get('Log') or [])
                           if log.get('ExitCode') == 0]
                seen = max((value for value in passing if value is not None), default=None)
            else:
                instant = not snapshot.get('stale')
                seen = snapshot.get('inspection_at')
        age = elapsed(seen, now)
        finished = row['role'] == 'job' and state.get('Status') in ('exited', 'dead')
        row.update(up=compact(elapsed(state.get('StartedAt'), now)) if state.get('Status') == 'running' else DASH,
                   restarts=str(row['restarts']) if row.get('restarts') is not None else DASH,
                   seen='now' if instant else compact(age) + ' ago' if age is not None else DASH,
                   seen_code=90 if finished or instant else 31 if not row['ready'] else
                   33 if age is not None and age >= 3 * health_interval(row.get('healthcheck', {})) else None,
                   url=next(iter(row['urls'].values()), DASH))
        result.append(row)
    record_keys = registration_keys(records)
    for index, ce in enumerate(records):
        if index in consumed:
            continue
        status = ce['status'] if known else 'Unavailable'
        age = elapsed(ce.get('last_seen'), now)
        result.append({'key': record_keys[index], 'unit': status_report.ce_unit_name(ce['name'], snapshot.get('ce_names', {})) or ce['name'], 'group': 'ces',
                       'status': status + (' · enabled' if ce['enabled'] else ' · disabled'),
                       'ready': known and ce['enabled'] and ce['status'].lower() == 'online',
                       'managed': False, 'registered_only': True, 'disabled': not ce['enabled'],
                       'code': 90 if not ce['enabled'] else 32 if known and ce['status'].lower() == 'online' else 31,
                       'up': DASH, 'restarts': DASH, 'seen': compact(age) + ' ago' if age is not None else DASH,
                       'seen_code': 90, 'url': '(registered only)'})
    for row in result:
        for field in ('unit', 'status', 'up', 'restarts', 'seen', 'url'):
            row[field] = clean(row[field])
    return result


def advance(previous, snapshot, now):
    """Return a new transition state, without modifying either input."""
    previous = previous or {'statuses': {}, 'history': [], 'containers_seen': False, 'registrations_seen': False}
    statuses = dict(previous['statuses'])
    container_statuses = dict(previous.get('container_statuses', {}))
    history, changed = list(previous['history']), set()
    rows = watch_rows(snapshot, now)
    reg_known = snapshot['registration']['fields']['status'] == 'Registered' and not snapshot['registration'].get('stale')
    baseline_containers = not previous['containers_seen'] and not snapshot.get('stale')
    baseline_reg = not previous['registrations_seen'] and reg_known
    current_keys = {row['key'] for row in rows}
    authoritative_keys = set(registration_keys(snapshot['registration'].get('ces', [])))
    for row in rows:
        key, status = row['key'], row['status']
        registered = bool(row.get('registered_only'))
        if registered and not reg_known:
            continue
        old = statuses.get(key)
        container_changed = key in container_statuses and container_statuses[key] != row.get('container_status')
        waiting_for_registration = bool(row.get('ce_name')) and not previous['registrations_seen']
        is_baseline = baseline_reg if registered else baseline_containers or waiting_for_registration and not container_changed
        if not registered:
            container_statuses[key] = row.get('container_status')
        if old != status and not is_baseline and (old is not None or registered and previous['registrations_seen']
                and key not in previous.get('registration_keys', ())):
            history.insert(0, (now, row['unit'], old or DASH, status))
            changed.add(key)
        statuses[key] = status
    if reg_known and previous['registrations_seen']:
        for key in list(statuses):
            if isinstance(key, tuple) and key[0] == 'registered' and key not in current_keys:
                old = statuses.pop(key)
                if key not in authoritative_keys:
                    history.insert(0, (now, status_report.ce_unit_name(key[1], snapshot.get('ce_names', {})) or key[1], old, DASH))
    return {'statuses': statuses, 'container_statuses': container_statuses, 'history': history[:5], 'changed': frozenset(changed),
            'containers_seen': previous['containers_seen'] or not snapshot.get('stale'),
            'registrations_seen': previous['registrations_seen'] or reg_known,
            'registration_keys': frozenset(authoritative_keys) if reg_known else previous.get('registration_keys', frozenset())}


def layout(rows, width):
    columns = list(COLUMNS)
    fields = dict(zip(COLUMNS, ('unit', 'status', 'up', 'restarts', 'seen', 'url')))
    sizes = {column: max([cells(column)] + [cells(row[fields[column]]) for row in rows]) for column in columns}
    for optional in ('RESTARTS', 'UP', 'LAST SEEN'):
        if sum(sizes[c] for c in columns) + 2 * (len(columns) - 1) <= width:
            break
        columns.remove(optional)
    remaining = width - 2 * (len(columns) - 1)
    if sum(sizes[c] for c in columns) > remaining:
        minimum = min(sizes['UNIT'], max(10, width // 4), max(1, remaining - len(columns) + 1))
        sizes['UNIT'] = max(minimum, min(sizes['UNIT'], remaining - sum(sizes[c] for c in columns if c != 'UNIT')))
    while sum(sizes[c] for c in columns) > remaining and any(sizes[c] > 1 for c in columns if c != 'UNIT'):
        largest = max((c for c in columns if c != 'UNIT'), key=lambda c: sizes[c])
        sizes[largest] -= 1
    return columns, sizes, fields


def section_heading(title, width):
    """Keep a separating space and fill the available line with dashes."""
    if width < 3:
        return shorten(title, width)
    title = shorten(title, width - 2)
    return title + ' ' + '-' * (width - cells(title) - 1)


def render_frame(snapshot, now, width, previous):
    """Render a frame from supplied data only; no clock, terminal or API access."""
    width = max(1, width)
    rows = watch_rows(snapshot, now)
    enabled = snapshot.get('color', False)
    frame_state = snapshot.get('watch_state', previous or {})
    managed = [row for row in rows if row['managed']]
    reg = snapshot['registration']
    checked = elapsed(reg.get('checked_at'), now)
    checked_text = compact(checked) + ' ago' if checked is not None else DASH
    name = reg['fields'].get('cfn', snapshot.get('cfn', DASH))
    headers = [f'IoC testbed · {snapshot.get("project", "ioc-testbed")} · every {snapshot.get("interval", 2)}s · '
               f'{now:%H:%M:%S}   {sum(row["ready"] for row in managed)}/{len(managed)} ready',
               f'CF registration: {reg["fields"]["status"]} · cfn {name} · checked {checked_text}']
    if reg['fields'].get('reason'):
        headers[1] += ' · ' + reg['fields']['reason']
    if snapshot.get('stale'):
        headers.append('Docker state unavailable; showing last inspection' if snapshot.get('inspection_at') else
                       'Docker state unavailable; container state is unknown')
    lines = [part for line in headers for part in chunks(clean(line), width)]
    columns, sizes, fields = layout(rows, max(width, 7))

    def table_line(parts, row=None, offsets=None):
        output = []
        bold = row is not None and row['key'] in frame_state.get('changed', ())
        for i, (column, part) in enumerate(zip(columns, parts)):
            part = part + ' ' * max(0, sizes[column] - cells(part))
            code = 90 if row and row.get('disabled') else row['seen_code'] if row and column == 'LAST SEEN' else row['code'] if row and column == 'STATUS' else None
            if row and column == 'STATUS' and row.get('neutral_suffix'):
                boundary = len(row['status']) - len(row['neutral_suffix']) - offsets[i]
                cut = max(0, min(len(part), boundary))
                output.append(colorize(part[:cut], f'1;{code or 39}' if bold else code or 39, enabled=enabled) +
                              colorize(part[cut:], '1;90' if bold else 90, enabled=enabled))
            elif code is not None or bold:
                output.append(colorize(part, f'1;{code or 39}' if bold else code, enabled=enabled))
            else:
                output.append(part)
        return '  '.join(output).rstrip() if not enabled else '  '.join(output)

    header_parts = [chunks(c, sizes[c]) for c in columns]
    for n in range(max(map(len, header_parts))):
        lines.append(table_line([parts[n] if n < len(parts) else '' for parts in header_parts]))
    for group in status_report.GROUPS:
        group_rows = [row for row in rows if row['group'] == group]
        if not group_rows:
            continue
        lines.extend(('', section_heading(GROUP_TITLES.get(group, group.upper()), width)))
        for row in group_rows:
            values = [shorten(row[fields[c]], sizes[c]) if c == 'UNIT' else row[fields[c]] for c in columns]
            parts = [chunks(v, sizes[c]) for c, v in zip(columns, values)]
            offsets = [0] * len(columns)
            for n in range(max(map(len, parts))):
                values = [p[n] if n < len(p) else '' for p in parts]
                line = table_line(values, row, offsets)
                lines.append(line)
                offsets = [offset + len(value) for offset, value in zip(offsets, values)]
    lines.extend(('', section_heading('Recent changes', width)))
    for changed_at, unit, old, new in frame_state.get('history', ())[:5]:
        lines.extend(chunks(clean(f'{changed_at:%H:%M:%S}  {unit}  {old} → {new}'), width))
    lines.extend(chunks('q quit', width))
    if width < 7:
        return [part for line in lines for part in chunks(re.sub(r'\x1b\[[0-9;]*m', '', line), width)]
    return lines


class RegistrationWorker:
    """One cancellable read-only verifier, independent of the display refresh."""

    def __init__(self, context):
        self.env, self.api_url, self.selected, self.expected, self.definition = context
        self.owner = status_report.VerifierOwner()
        self.cancel = self.owner.cancel
        self.results = queue.SimpleQueue()
        self.thread = None
        self.started = float('-inf')
        self.inventory = []
        self.result = {'fields': {'status': 'Checking'}, 'code': 33, 'ok': False, 'ces': []}

    def _check(self, rows, api_url):
        metadata = {}
        try:
            fields, code, ok = status_report.registration(rows, self.env, api_url,
                selected=self.selected, definition=self.definition, expected_ces=self.expected, metadata=metadata,
                verifier=lambda env, url: status_report.run_verifier(env, url, cancel=self.cancel, resolved=True, owner=self.owner))
        except Exception:
            fields, code, ok = {'status': 'Unavailable', 'reason': 'Management API registration check could not complete'}, 33, False
        if not self.cancel.is_set():
            self.results.put({'fields': fields, 'code': code, 'ok': ok, 'ces': metadata.get('ces', []),
                              'checked_at': wall_now(), 'api_url': api_url})

    def poll(self, rows, monotonic_now, *, api_url=UNSET):
        if api_url is not UNSET and api_url != self.api_url:
            self.api_url = api_url
            self.result = {'fields': {'status': 'Checking'}, 'code': 33, 'ok': False, 'ces': []}
        while not self.results.empty():
            completed = self.results.get_nowait()
            if completed.get('api_url', self.api_url) != self.api_url:
                continue
            self.result = completed
            if self.result['fields']['status'] == 'Registered':
                self.inventory = copy.deepcopy(self.result['ces'])
        gate = status_report.registration_gate(rows, self.api_url, selected=self.selected, definition=self.definition)
        if gate is not None:
            fields, code, ok = gate
            result = {'fields': fields, 'code': code, 'ok': ok, 'ces': [], 'checked_at': self.result.get('checked_at')}
        else:
            result = copy.deepcopy(self.result)
            if (self.thread is None or not self.thread.is_alive()) and monotonic_now - self.started >= 10:
                self.started = monotonic_now
                self.thread = threading.Thread(target=self._check, args=(list(rows), self.api_url), daemon=False)
                self.thread.start()
        if result['fields']['status'] != 'Registered' and self.inventory:
            result.update(ces=copy.deepcopy(self.inventory), stale=True)
        return result

    def close(self):
        self.owner.stop()
        if self.thread is not None:
            self.thread.join(timeout=3)
            if self.thread.is_alive():
                self.owner.stop()
                self.thread.join(timeout=3)
                if self.thread.is_alive():
                    raise ValueError('Registration worker could not stop')


@contextmanager
def terminal_input():
    """Guard the controlling terminal before any nested startup work."""
    require_terminal()
    owned = not sys.stdin.isatty()
    fd = os.open('/dev/tty', os.O_RDONLY | os.O_NOCTTY) if owned else sys.stdin.fileno()
    saved = None
    try:
        saved = termios.tcgetattr(fd)
        attributes = copy.deepcopy(saved)
        attributes[3] &= ~(termios.ECHO | termios.ICANON | termios.ISIG)
        attributes[6][termios.VMIN] = 0
        attributes[6][termios.VTIME] = 0
        termios.tcsetattr(fd, termios.TCSANOW, attributes)
        yield fd
    finally:
        try:
            if saved is not None:
                termios.tcsetattr(fd, termios.TCSANOW, saved)
        finally:
            if owned:
                os.close(fd)


@contextmanager
def signals(handler, *, resize=None):
    saved = {}
    try:
        for number in (signal.SIGINT, signal.SIGTERM):
            saved[number] = signal.signal(number, handler)
        if resize is not None:
            saved[signal.SIGWINCH] = signal.signal(signal.SIGWINCH, resize)
        yield
    finally:
        for number, previous in saved.items():
            signal.signal(number, previous)


@contextmanager
def foreground(fd, group):
    """Give the owned child group the tty, then restore the caller's group."""
    previous = os.tcgetpgrp(fd)
    old_handler = signal.signal(signal.SIGTTOU, signal.SIG_IGN)
    try:
        os.tcsetpgrp(fd, group)
        yield
    finally:
        try:
            os.tcsetpgrp(fd, previous)
        finally:
            signal.signal(signal.SIGTTOU, old_handler)


def wait_group(group, deadline=None):
    """Keep foreground ownership until all owned descendants finish, not only Task."""
    deadline = time.monotonic() + CHILD_SHUTDOWN_TIMEOUT if deadline is None else deadline
    forced = False
    while True:
        try:
            os.killpg(group, 0)
        except ProcessLookupError:
            return
        if time.monotonic() >= deadline:
            if forced:
                raise ValueError('status:watch child processes did not stop')
            try:
                os.killpg(group, signal.SIGKILL)
            except ProcessLookupError:
                return
            deadline, forced = time.monotonic() + 1, True
        time.sleep(.02)


def run_entry(args, env, root):
    """Manage a separate Task process group with access to the controlling tty."""
    stopping = threading.Event()
    child = None
    requested_signal = [signal.SIGINT]
    deadline = [None]

    def send(number):
        if child is not None:
            try:
                os.killpg(child.pid, number)
            except ProcessLookupError:
                pass

    def stop(number, frame):
        requested_signal[0] = number
        stopping.set()
        if deadline[0] is None:
            deadline[0] = time.monotonic() + CHILD_SHUTDOWN_TIMEOUT
        send(number)

    def reap():
        remaining = max(0, deadline[0] - time.monotonic()) if deadline[0] is not None else CHILD_SHUTDOWN_TIMEOUT
        try:
            child.wait(timeout=remaining)
        except subprocess.TimeoutExpired:
            send(signal.SIGKILL)
            child.wait(timeout=1)

    with terminal_input() as fd, signals(stop):
        try:
            child = subprocess.Popen(args, cwd=root, env=env, process_group=0)
            with foreground(fd, child.pid):
                try:
                    if stopping.is_set():
                        send(requested_signal[0])
                    while child.poll() is None:
                        if stopping.is_set():
                            reap()
                            break
                        try:
                            child.wait(timeout=.2)
                        except subprocess.TimeoutExpired:
                            continue
                except KeyboardInterrupt:
                    stop(signal.SIGINT, None)
                    reap()
                except BaseException:
                    stop(signal.SIGTERM, None)
                    reap()
                    raise
                finally:
                    wait_group(child.pid, deadline[0])
        except BaseException:
            if child is not None and child.returncode is None:
                stop(signal.SIGTERM, None)
                reap()
                wait_group(child.pid, deadline[0])
            raise
        return 0 if stopping.is_set() else child.returncode


def quit_input(fd):
    if select.select([fd], [], [], 0)[0]:
        data = os.read(fd, 64)
        return b'q' in data or b'\x03' in data
    return False


def run(tb, catalogue, model, selected, external, deferred, values, *, ce_names=None):
    """Refresh selected platform units; all persistent state remains untouched."""
    require_terminal()
    seconds = interval(values)
    context = status_report.registration_context(catalogue, model, {}, values, tb.compose_env(values))
    worker = RegistrationWorker(context)
    stopping, resized = threading.Event(), threading.Event()
    previous, snapshot, containers, inspected_at = None, None, {}, None
    next_refresh = 0
    with terminal_input() as fd, signals(lambda *_: stopping.set(), resize=lambda *_: resized.set()):
        try:
            if quit_input(fd):
                return
            sys.stdout.write('\033[?1049h\033[?25l')
            sys.stdout.flush()
            while not stopping.is_set():
                if quit_input(fd):
                    break
                current = time.monotonic()
                if current >= next_refresh:
                    now = wall_now()
                    stale = False
                    try:
                        containers = {c['Config']['Labels']['com.docker.compose.service']: c
                                      for c in tb.project_containers(timeout=2)}
                        inspected_at = now
                    except (tb.Error, OSError, subprocess.SubprocessError, ValueError, KeyError):
                        stale = True
                    rows = list(tb.assess_health(catalogue, selected, external, deferred, values, containers, verify_external=False))
                    if stale and inspected_at is None:
                        rows = [(unit, 'Unknown', 33, False) for unit, *_ in rows]
                    api_url = status_report.component_urls(catalogue, context[4]['origin'],
                        model['services'], containers, values).get('api_url')
                    result = worker.poll(rows, current, api_url=api_url)
                    new = status_report.collect_status(catalogue, model, rows, containers, values, {}, registration_result=result, ce_names=ce_names)
                    new.update(project=tb.PROJECT, interval=seconds, color=color_enabled(), stale=stale,
                               inspection_at=inspected_at, cfn=context[0].get('IOC_TESTBED__CFN_NAME', DASH))
                    state = advance(previous, new, now)
                    new['watch_state'] = state
                    snapshot, previous = new, state
                    next_refresh = time.monotonic() + seconds
                    resized.set()
                if resized.is_set() and snapshot is not None:
                    resized.clear()
                    width = os.get_terminal_size(sys.stdout.fileno()).columns
                    lines = render_frame(snapshot, wall_now(), width, previous)
                    sys.stdout.write('\033[H\033[2J' + '\n'.join(lines))
                    sys.stdout.flush()
                select.select([fd], [], [], min(.2, max(0, next_refresh - time.monotonic())))
        except KeyboardInterrupt:
            pass
        finally:
            try:
                worker.close()
            finally:
                sys.stdout.write('\033[?25h\033[?1049l')
                sys.stdout.flush()
