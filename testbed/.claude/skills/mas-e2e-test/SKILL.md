---
name: mas-e2e-test
description: Demonstrate one running MAS interaction across the available IoC testbed Proxy, CF, CE and SCOPE handoffs through the shared lightweight smoke-test workflow.
---

<!-- Copyright 2026 Cisco Systems, Inc. and its affiliates

     SPDX-License-Identifier: Apache-2.0 -->

# MAS integration smoke test for Claude Code

Find the testbed root by looking upward from this file for `Taskfile.yml`,
`versions.yaml` and `README.md`. Read and follow `skills/mas-e2e-test/SKILL.md`
relative to that root, then its evidence reference. The shared skill defines
the complete workflow; this wrapper adds no app-specific test or prerequisite.

Use available file, shell and HTTP tools. Resolve missing target/request details
in plain chat. Creating or editing the skill does not run it. Any delegated
inspection inherits the one-action scope and secret restrictions; delegation
does not authorize additional traffic. Do not change global agent setup,
commit or push as part of invoking this skill.
