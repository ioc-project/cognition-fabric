#!/bin/bash -e

# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

set -e

CHECK_ONLY=false

# Parse command line arguments
while [[ $# -gt 0 ]]; do
  case $1 in
    --check)
      CHECK_ONLY=true
      shift
      ;;
    *)
      shift
      ;;
  esac
done

echo "Checking for formatting issues with Black..."
if [ "$CHECK_ONLY" = true ]; then
  uv run --locked black --check src/
else
  uv run --locked black src/
fi

echo ""
echo "Running Flake8 linter..."
uv run --locked flake8 src/ --max-line-length=120

echo ""
echo "Linting DONE"
