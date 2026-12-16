# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

"""Public fixtures for grouped validation and optional online checks."""

import contextlib
import io
from types import SimpleNamespace
from unittest import mock

from configuration import GROUPS, report_configuration
import diagnostics as dg


def run_checks(tb, catalogue, versions, fixtures, require):
    selected, _, _ = tb.select(catalogue, {})
    require(not any(tb.configuration_issues(catalogue, fixtures, selected).values()), 'Valid fixture settings rejected')
    required = tb.required_settings(catalogue, selected)
    for key in required:
        for invalid in ('', ' ', 'change-me', '<provider-value>'):
            issues = tb.configuration_issues(catalogue, {**fixtures, key: invalid}, selected)
            group = GROUPS[0] if tb.is_secret_setting(key) else GROUPS[1]
            require(key in issues[group], 'Required setting omitted from grouped validation')
    for suffix in ('PASSWORD', 'TOKEN', 'API_KEY', 'SECRET', 'PRIVATE_KEY', 'CLIENT_SECRET', 'ACCESS_KEY', 'CREDENTIALS'):
        require(tb.is_secret_setting('IOC_TESTBED__FUTURE_' + suffix), 'Secret suffix is not classified')
    literal = {**fixtures, 'IOC_TESTBED__SCOPE_LLM_GATEWAY_API_KEY': 'opaque-change-me-tail'}
    require(not any(tb.configuration_issues(catalogue, literal, selected).values()),
            'Opaque secret rejected because it contains marker text as a substring')
    local = {**fixtures, 'IOC_TESTBED__SCOPE_LLM_GATEWAY_API_KEY': 'unused'}
    require(not any(tb.configuration_issues(catalogue, local, selected).values()),
            'Documented unauthenticated gateway client key rejected')
    for key in ('IOC_TESTBED__SCOPE_LLM_MODEL_NAME', 'IOC_TESTBED__CF_UI_AUTH_URL'):
        require(not tb.is_secret_setting(key), 'Ordinary parameter classified as a secret')
    token = 'IOC_TESTBED__CF_MGMT_API_TOKEN'
    require(not any(tb.configuration_issues(catalogue, {**fixtures, token: ''}, selected).values()),
            'Unset optional token became mandatory')
    issues = tb.configuration_issues(catalogue, {**fixtures, token: '<public-token-value>'}, selected)
    require(token in issues[GROUPS[0]], 'Configured optional token skipped secret validation')
    cf_only, _, _ = tb.select(catalogue, {'IOC_TESTBED__EXCLUDE': 'scope'})
    cf_issues = tb.configuration_issues(catalogue, {**fixtures, 'IOC_TESTBED__SCOPE_LLM_GATEWAY_API_KEY': 'change-me'}, cf_only)
    require(not any(cf_issues.values()), 'Excluded SCOPE inputs were validated')
    without_cf, _, _ = tb.select(catalogue, {'IOC_TESTBED__EXCLUDE': 'cf'})
    issues = tb.configuration_issues(catalogue, {**fixtures, token: 'change-me'}, without_cf)
    require(token not in issues[GROUPS[0]], 'Excluded component optional token was validated')
    try:
        tb.validate_spec(catalogue, tb.public_keys(catalogue, versions) | {'IOC_TESTBED__FUTURE_TOKEN'})
    except ValueError as error:
        require('IOC_TESTBED__FUTURE_TOKEN' in str(error), 'Unclassified future secret diagnostic')
    else:
        raise AssertionError('New secret bypassed catalogue requirement declaration')
    missing = tb.configuration_issues(catalogue, {}, selected)
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        require(not report_configuration(missing), 'Missing settings passed')
    text = output.getvalue()
    require(text.count('Secret validation') == 1 and text.count('Mandatory parameters') == 1,
            'Validation summary is not consolidated')
    require(all(text.count(name) == 1 for name in required), 'Missing settings not deduplicated/reported together')
    require(text.index('Missing or invalid settings:') > text.index('Mandatory parameters'), 'Details preceded summary')
    output = io.StringIO()
    with contextlib.redirect_stdout(output): report_configuration(tb.configuration_issues(catalogue,
        {**fixtures, token: '<public-token-value>'}, selected))
    require('<public-token-value>' not in output.getvalue(), 'Validation displayed a supplied secret value')

    model, selected, _, _ = tb.render(catalogue, versions, fixtures)
    def run(values, containers, *, daemon=True, failure=False):
        output = io.StringIO()
        rows = [dg.Result('cf.mgmt readiness', False, 'Managed service is not ready')] if failure else []
        with mock.patch.object(tb, 'static_check'), mock.patch.object(tb, 'render', return_value=(model, selected, set(), set())), \
                mock.patch.object(tb, 'contained', return_value=tb.ROOT / '.env.example'), \
                mock.patch.object(tb, 'docker', return_value=SimpleNamespace(returncode=0 if daemon else 1)) as docker, \
                mock.patch.object(tb, 'project_containers', return_value=containers) as project, \
                mock.patch.object(dg, 'diagnose', return_value=(rows, {})) as diagnose, \
                contextlib.redirect_stdout(output):
            error = None
            try: tb.runtime('check', catalogue, versions, values)
            except tb.Error as caught: error = str(caught)
        return output.getvalue(), error, docker, project, diagnose

    for containers in ([], *([{'State': {'Status': status}}] for status in ('created', 'exited', 'dead'))):
        text, error, _, _, live = run(fixtures, containers)
        require(not error and 'Skipped (stack offline)' in text, 'Offline stack failed check')
        live.assert_not_called()
    text, error, _, project, live = run(fixtures, [], daemon=False)
    require(not error and 'Docker runtime unavailable' in text, 'Unavailable runtime did not skip online checks')
    project.assert_not_called()
    live.assert_not_called()
    for status in ('running', 'restarting', 'paused', 'removing'):
        partial = [{'State': {'Status': status}}]
        text, error, _, _, live = run(fixtures, partial, failure=True)
        require(error and 'Skipped' not in text and 'cf.mgmt readiness' in text,
                'Partial or active unready stack escaped online validation')
        require(live.call_args.kwargs['containers'] is partial, 'Online diagnostics did not use the inspected snapshot')
    text, error, docker, project, live = run({}, [])
    require(error and all(name in text for name in required), 'Offline check lost mandatory configuration errors')
    docker.assert_not_called()
    project.assert_not_called()
    live.assert_not_called()
