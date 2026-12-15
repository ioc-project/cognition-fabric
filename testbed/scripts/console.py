# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

"""Terminal color shared by testbed command output."""

import os
import sys


def color_enabled():
    enabled = sys.stdout.isatty() and os.environ.get('TERM') != 'dumb'
    if 'IOC_TESTBED__FORCE_COLOR' in os.environ:
        enabled = os.environ['IOC_TESTBED__FORCE_COLOR'] not in ('', '0')
    if 'IOC_TESTBED__NO_COLOR' in os.environ:
        enabled = False
    return enabled


def colorize(text, code, *, enabled=None):
    if enabled is None:
        enabled = color_enabled()
    return f'\033[{code}m{text}\033[0m' if enabled else text
