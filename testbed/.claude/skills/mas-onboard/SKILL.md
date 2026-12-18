---
name: mas-onboard
description: Onboard an application into the IoC testbed from MAS source, published images or documentation and prepare its private runnable app bundle. Uses the shared agent-neutral onboarding workflow.
---

<!-- Copyright 2026 Cisco Systems, Inc. and its affiliates

     SPDX-License-Identifier: Apache-2.0 -->

# MAS onboarding for Claude Code

Find the testbed root by looking upward from this skill file for `Taskfile.yml`,
`versions.yaml` and `samples/mas/README.md`. Read and follow
`skills/mas-onboard/SKILL.md` relative to that root, then its references as needed.
Keep the shared file as the only onboarding workflow; this wrapper adds no
application registry, naming convention or CF implementation dependency.

Use the available coding, file and HTTP tools. Ask missing-information and
duplicate-resolution questions in plain chat. Any delegated inspection must
inherit the shared workflow's read/write scope and credential restrictions;
delegation does not authorize an additional onboarding. No global agent setup,
commit or push is part of invoking this skill.
