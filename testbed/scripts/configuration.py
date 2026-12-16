# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

"""Selected-component configuration validation without displaying values."""

import re

from console import colorize

SECRET_NAME = re.compile(r'(?:^|_)(?:PASSWORD|PASS|TOKEN|SECRET|API_KEY|PRIVATE_KEY|ACCESS_KEY|CLIENT_KEY|SECRET_KEY|CREDENTIALS?)$')
PLACEHOLDER = re.compile(r'(?:change[-_ ]?me|<[^>]+>)', re.IGNORECASE)
GROUPS = ('Secret validation', 'Mandatory parameters')


def is_secret_setting(name):
    # These native image fields carry secrets without a conventional suffix.
    return bool(SECRET_NAME.search(name)) or name in {'PGPASSWORD', 'NEO4J_AUTH'}


def required_settings(catalogue, selected):
    return {name for unit in selected for name in catalogue['units'][unit].get('required_settings', [])}


def validate_spec(catalogue, known):
    declared = set()
    for unit, item in catalogue['units'].items():
        for field in ('required_settings', 'optional_secrets'):
            names = item.get(field, [])
            if not isinstance(names, list) or any(not isinstance(n, str) or n not in known for n in names):
                raise ValueError(f'Invalid {field} in catalogue unit {unit}')
            if field == 'optional_secrets' and any(not is_secret_setting(n) for n in names):
                raise ValueError(f'Non-secret optional setting in catalogue unit {unit}')
            declared.update(names)
    missing = {name for name in known if is_secret_setting(name)} - declared
    if missing:
        raise ValueError('Declare required_settings or optional_secrets for: ' + ', '.join(sorted(missing)))


def configuration_issues(catalogue, values, selected):
    required = required_settings(catalogue, selected)
    optional = {name for unit in selected for name in catalogue['units'][unit].get('optional_secrets', [])}
    issues = {group: {} for group in GROUPS}
    for name in sorted(required | optional):
        value = values.get(name, '').strip()
        reason = None
        if not value and name in required:
            reason = 'missing'
        elif value and PLACEHOLDER.fullmatch(value):
            reason = 'placeholder value'
        if reason:
            group = GROUPS[0] if is_secret_setting(name) else GROUPS[1]
            issues[group][name] = reason
    return issues


def issue_details(issues):
    return '\n'.join(f'  - {name}: {reason}' for group in GROUPS
                     for name, reason in issues[group].items())


def report_configuration(issues):
    for group in GROUPS:
        passed = not issues[group]
        mark = colorize('✓' if passed else '✗', 32 if passed else 31)
        print(f'  {group:<64} {mark}', flush=True)
    details = issue_details(issues)
    if details:
        print('\nMissing or invalid settings:\n' + details, flush=True)
    return not details
