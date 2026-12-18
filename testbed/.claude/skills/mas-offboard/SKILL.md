---
name: mas-offboard
description: Offboard an IoC testbed MAS through the shared workflow to retire its runtime, soft-delete CF registration and, after verification, keep only the offboarding receipt and existing .env in its private app folder.
---

<!-- Copyright 2026 Cisco Systems, Inc. and its affiliates

     SPDX-License-Identifier: Apache-2.0 -->

# MAS offboarding for Claude Code

Find the testbed root by looking upward from this file for `Taskfile.yml`,
`versions.yaml` and `scripts/mas.py`. Read and follow `skills/mas-offboard/SKILL.md`
relative to that root, then its references. The shared skill is the complete
workflow; this wrapper adds no deletion mode or implementation dependency.

Use available file, shell and HTTP tools. Resolve missing target/scope information
in plain chat. Any delegated inspection inherits the shared workflow's scope and
credential restrictions; it does not authorize another offboarding. Do not
change global agent setup, commit or push as part of invoking this skill.
