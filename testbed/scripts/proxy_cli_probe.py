# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

"""Opt-in installed public CLI probes, using synthetic data and no enrollment."""

import json
import os
from pathlib import Path
import tempfile
from unittest import mock

import mas
import mas_checks
import proxy_cli
import testbed


def main():
    tool = proxy_cli.ensure_tool()
    versions = json.loads(os.environ['IOC_TESTBED__INTERNAL_MAS_METADATA'])['images']
    (testbed.ROOT / '.local').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='public-cli-probe-', dir=testbed.ROOT / '.local') as directory:
        base = Path(directory)
        first, second = mas_checks.fixtures(testbed, base, versions)
        long_name = 'a' * 26 + '-' + 'b' * 21
        long_identity = json.loads(Path(first.identity_file).read_text())
        for workload in long_identity['workloads']:
            workload['workload_ref'] = workload['workload_ref'].replace(first.instance, long_name)
        long_file = base / 'long-identities.json'
        mas.write_json(long_file, long_identity)
        cases = (first, second, mas_checks.arguments(first.app, long_name, first.env_file, long_file, first.settings))
        for args in cases:
            state = base / args.instance
            with mock.patch.object(mas, 'native_platform', return_value='linux/amd64'):
                record, values, identity, _, _, _, spec = mas.prepare(args, state)
            record['tool'] = tool
            mas.write_json(state / 'identities.json', identity)
            mas.write_environment(state / 'installation.env', values)
            mas.write_json(Path(record['proxy_config']), mas.public_config(record, values, spec, state))
            mas.preflight(record)
            for command, arguments in [('config', []), ('images', []), ('plan', ['--action', 'proxy-down'])]:
                mas.proxy(command, record, arguments=arguments)
            print(f'{args.instance}: public doctor/compatibility/config/images/plans passed')
    print('Public CLI probes passed; no images pulled, services started or live enforcement tested.')


if __name__ == '__main__':
    try:
        main()
    except mas.Error as error:
        raise SystemExit('mas: ' + str(error)) from None
