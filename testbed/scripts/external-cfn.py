# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

"""Start a developer-owned CFN with only the published CFN's effective settings."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import sys

from testbed import Error, contained, project_containers

ROOT = Path(__file__).resolve().parents[1]


def main():
    if any(c['Config']['Labels'].get('com.docker.compose.service') == 'cfn'
           for c in project_containers()):
        raise SystemExit('Managed CFN container still present; run task up IOC_TESTBED__EXCLUDE=cf.cfn first')
    result = subprocess.run(['task', 'config', 'IOC_TESTBED__EXCLUDE='], cwd=ROOT, text=True, capture_output=True, check=True)
    service = json.loads(result.stdout)['services']['cfn']
    local = contained('.local')
    local.mkdir(mode=0o700, exist_ok=True)
    os.chmod(local, 0o700)
    with tempfile.NamedTemporaryFile(mode='w', dir=local) as stream:
        for name, value in service['environment'].items():
            value = str(value).replace('$$', '$')
            if '\n' in value or '\r' in value:
                raise SystemExit('External-CFN env-file values must be single-line')
            stream.write(name + '=' + value + '\n')
        stream.flush()
        args = ['docker', 'run', '-d', '--network', 'ioc-testbed', '--network-alias', 'ioc-testbed-cfn',
                '--add-host', 'host.docker.internal:host-gateway', '--env-file', stream.name]
        if 'platform' in service:
            args += ['--platform', service['platform']]
        args.append(service['image'])
        env = dict(os.environ)
        env.pop('DOCKER_DEFAULT_PLATFORM', None)
        subprocess.run(args, cwd=ROOT, env=env, check=True)


if __name__ == '__main__':
    try:
        main()
    except subprocess.CalledProcessError as error:
        print((error.stderr or f'External CFN command failed (exit {error.returncode})').strip(), file=sys.stderr)
        sys.exit(1)
    except (Error, OSError, ValueError) as error:
        print(f'testbed: {error}', file=sys.stderr)
        sys.exit(1)
