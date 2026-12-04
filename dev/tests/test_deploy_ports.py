# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

"""Check deployment binding ownership without contacting Docker or fixed ports."""

import copy
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "deployment_ports",
    Path(__file__).resolve().parents[2] / "deploy/scripts/check-ports.py",
)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)
SERVICE = "ioc-scale-cfn-svc"


class DeploymentPortTests(unittest.TestCase):
    def setUp(self):
        self.config = {
            "services": {
                SERVICE: {
                    "ports": [
                        {"published": "19002", "target": 9002, "protocol": "tcp"},
                        {"published": "19003", "target": 9003, "protocol": "tcp"},
                    ]
                },
                "ioc-scale-db": {"ports": [{"published": "5456", "target": 5432}]},
            }
        }
        self.container = {
            "State": {"Running": True},
            "Config": {
                "Labels": {
                    "com.docker.compose.project": "project",
                    "com.docker.compose.service": SERVICE,
                }
            },
            "NetworkSettings": {
                "Ports": {"9002/tcp": [{"HostIp": "0.0.0.0", "HostPort": "19002"}]}
            },
        }

    def pending(self, containers):
        with patch.object(guard, "require_bindings_free") as probe:
            guard.check(self.config, containers, "project")
            return probe.call_args.args[0]

    def test_only_inspected_live_owned_binding_is_exempt(self):
        self.assertEqual(self.pending([]), [("0.0.0.0", 19002), ("0.0.0.0", 19003)])
        self.assertEqual(self.pending([self.container]), [("0.0.0.0", 19003)])
        self.container["NetworkSettings"]["Ports"]["9003/tcp"] = [
            {"HostIp": "0.0.0.0", "HostPort": "19003"}
        ]
        self.assertEqual(self.pending([self.container]), [])

    def test_unrelated_development_oneoff_and_stopped_containers_do_not_exempt(self):
        for key, value in (
            ("com.docker.compose.project", "other"),
            ("com.docker.compose.service", "other"),
            ("io.cisco.cf.local", "true"),
            ("com.docker.compose.oneoff", "True"),
        ):
            with self.subTest(key=key):
                container = copy.deepcopy(self.container)
                container["Config"]["Labels"][key] = value
                self.assertEqual(len(self.pending([container])), 2)
        self.container["State"]["Running"] = False
        self.assertEqual(len(self.pending([self.container])), 2)

    def test_old_port_or_container_target_cannot_exempt_new_binding(self):
        self.container["NetworkSettings"]["Ports"]["9002/tcp"][0]["HostPort"] = "29002"
        self.assertEqual(len(self.pending([self.container])), 2)
        self.container["NetworkSettings"]["Ports"] = {
            "other/tcp": [{"HostIp": "0.0.0.0", "HostPort": "19002"}]
        }
        self.assertEqual(len(self.pending([self.container])), 2)

    def test_loopback_mapping_does_not_exempt_wildcard_and_families_differ(self):
        binding = self.container["NetworkSettings"]["Ports"]["9002/tcp"][0]
        binding["HostIp"] = "127.0.0.1"
        self.assertEqual(len(self.pending([self.container])), 2)
        self.config["services"][SERVICE]["ports"][0]["host_ip"] = "127.0.0.1"
        self.assertEqual(len(self.pending([self.container])), 1)
        binding["HostIp"] = "::"
        self.assertEqual(len(self.pending([self.container])), 2)
        self.config["services"][SERVICE]["ports"][0]["host_ip"] = "::1"
        self.assertEqual(len(self.pending([self.container])), 1)

    def test_unpublished_dynamic_and_udp_ports_are_not_probed(self):
        self.config["services"][SERVICE]["ports"] = [
            {"target": 9002},
            {"target": 9003, "published": "0"},
            {"target": 9004, "published": "19004", "protocol": "udp"},
        ]
        self.assertEqual(self.pending([]), [])

    def test_invalid_configuration_is_an_error(self):
        for published in ("bad", "1000-1010", "65536", "-1"):
            with self.subTest(published=published):
                self.config["services"][SERVICE]["ports"][0]["published"] = published
                with self.assertRaises(ValueError):
                    guard.selected_bindings(self.config)
