#!/bin/sh
# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

# Use the bundled client's default Unix socket for the temporary bootstrap server.
POSTGRES_HOST='' /bin/sh /scripts/ensure.sh
