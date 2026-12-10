#!/usr/bin/env python3
# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

"""Refuse CF port conflicts, allowing this deployment's actual live bindings."""

import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "dev/tools"))
from check_ports import PortCheckError, require_bindings_free  # noqa: E402

CF_SERVICES = {
    "ioc-scale-cf-mgmt-svc",
    "ioc-scale-cf-mgmt-plane-ui",
    "ioc-scale-cfn-svc",
    "ioc-scale-cf-demo-ce",
    "ioc-scale-cf-deploy-template-ce",
}


def selected_bindings(config):
    bindings = []
    for name, service in config["services"].items():
        if name not in CF_SERVICES:
            continue
        for port in service.get("ports", []):
            if port.get("protocol", "tcp") != "tcp" or port.get("published") is None:
                continue
            published = int(port["published"])
            if published == 0:  # Docker allocates a free host port.
                continue
            if not 1 <= published <= 65535:
                raise ValueError(f"Invalid published port for {name}")
            bindings.append(
                (
                    name,
                    f'{port["target"]}/tcp',
                    port.get("host_ip") or "0.0.0.0",
                    published,
                )
            )
    return bindings


def owns_binding(containers, project, binding):
    service, target, host, port = binding
    for container in containers:
        labels = container["Config"].get("Labels") or {}
        if (
            not container["State"]["Running"]
            or labels.get("com.docker.compose.project") != project
            or labels.get("com.docker.compose.service") != service
            or labels.get("io.cisco.cf.local") == "true"
            or labels.get("com.docker.compose.oneoff", "false").lower() == "true"
        ):
            continue
        for actual in container["NetworkSettings"]["Ports"].get(target) or []:
            actual_host = actual["HostIp"] or "0.0.0.0"
            # A loopback-only old mapping cannot satisfy a requested wildcard.
            covers = actual_host == host or (
                actual_host == "0.0.0.0" and ":" not in host
            )
            covers = covers or (actual_host == "::" and ":" in host)
            if int(actual["HostPort"]) == port and covers:
                return True
    return False


def check(config, containers, project):
    pending = []
    for binding in selected_bindings(config):
        if not owns_binding(containers, project, binding):
            pending.append(binding[2:])
    require_bindings_free(pending)


def main():
    try:
        project = sys.argv[1]
        config = json.load(sys.stdin)
        ids = subprocess.check_output(
            [
                "docker",
                "ps",
                "--filter",
                f"label=com.docker.compose.project={project}",
                "--filter",
                "status=running",
                "--format",
                "{{.ID}}",
            ],
            text=True,
        ).split()
        containers = (
            json.loads(subprocess.check_output(["docker", "inspect", *ids], text=True))
            if ids
            else []
        )
        if not isinstance(containers, list) or len(containers) != len(ids):
            raise ValueError("Incomplete Docker container inspection")
        check(config, containers, project)
    except (
        IndexError,
        KeyError,
        TypeError,
        ValueError,
        OSError,
        subprocess.CalledProcessError,
        PortCheckError,
    ) as exc:
        raise SystemExit(
            f"Deployment CF port check failed: {exc}. "
            "Stop conflicting development/source tasks before running task deploy:up."
        ) from None


if __name__ == "__main__":
    main()
