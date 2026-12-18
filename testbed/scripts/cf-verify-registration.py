# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

"""Report CFN/CE registration through Management, or verify Template CE acceptance."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

from cf_registration import APIError, RegistrationError, read_registration, read_registrations, timestamp, verify_registration
from testbed import Error, contained, effective

ROOT = Path(__file__).resolve().parents[1]


def main():
    if sys.argv[1:] == ['_api_settings']:
        print(json.dumps({'token': effective().get('IOC_TESTBED__CF_MGMT_API_TOKEN', '')}))
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--api-url', help='Management API base URL; defaults to its configured published host port')
    parser.add_argument('--report', action='store_true', help='Report registration, including offline/disabled CE state')
    parser.add_argument('--report-ces', action='store_true', help='Report all registered CEs for the configured CFN')
    parser.add_argument('--cfn-id', help='Require this API-reported CFN identity')
    parser.add_argument('--since', help='Require API last_seen after this ISO-8601 timestamp with timezone')
    parser.add_argument('--resolved-settings', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.report_ces and (args.cfn_id is not None or args.since is not None):
        parser.error('--report-ces cannot be combined with --cfn-id or --since')
    if args.since is not None:
        timestamp(args.since)
    if args.resolved_settings:
        if not args.report_ces or not args.api_url or args.report:
            raise ValueError('Invalid resolved report mode')
        cfn_name = os.environ.get('IOC_TESTBED__CFN_NAME', '')
        if not cfn_name.strip():
            raise ValueError('Missing resolved CFN name')
        record = read_registrations(args.api_url, cfn_name,
                                    token=os.environ.get('IOC_TESTBED__CF_MGMT_API_TOKEN', ''))
        print(json.dumps(record, indent=2))
        return
    result = subprocess.run(['task', 'config', 'IOC_TESTBED__EXCLUDE='], cwd=ROOT, text=True, capture_output=True, check=True)
    services = json.loads(result.stdout)['services']
    if not args.report_ces and 'ce-template' not in services:
        raise RegistrationError('Template registration verification requires Template in IOC_TESTBED__CES')
    cfn_name = services['cfn']['environment']['CFN_NAME'].replace('$$', '$')
    api_url = args.api_url
    if not api_url:
        port = next(item for item in services['cf-mgmt']['ports'] if str(item['target']) == '9000')
        api_url = 'http://localhost:' + str(port['published'])
    contained('.env')
    settings_env = {key: value for key, value in os.environ.items() if not key.startswith('IOC_TESTBED__INTERNAL_')}
    settings = subprocess.run(['task', '_cf_registration_settings'], cwd=ROOT, env=settings_env,
                              text=True, capture_output=True, check=True)
    token = json.loads(settings.stdout)['token']
    if args.report_ces:
        record = read_registrations(api_url, cfn_name, token=token)
    else:
        ce_name = services['ce-template']['environment']['CE_NAME'].replace('$$', '$')
        record = read_registration(api_url, cfn_name, ce_name, token=token)
        if not args.report or args.cfn_id is not None or args.since is not None:
            verify_registration(record, cfn_id=args.cfn_id, since=args.since)
    print(json.dumps(record, indent=2))


if __name__ == '__main__':
    try:
        main()
    except APIError as error:
        print(str(error), file=sys.stderr)
        sys.exit(2)
    except RegistrationError as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
    except (Error, subprocess.CalledProcessError, OSError, ValueError, KeyError, StopIteration):
        print('Testbed API check configuration could not be loaded', file=sys.stderr)
        sys.exit(2)
