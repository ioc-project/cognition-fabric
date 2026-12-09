# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

"""Run public API/CFN Tasks with disposable command fixtures and no root .env."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
TASK = shutil.which("task")
TOOL = """# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0
import json, os, sys
from pathlib import Path
name, args = Path(sys.argv[0]).name, sys.argv[1:]
with open(os.environ["TASK_TEST_LOG"], "a") as output:
    output.write(json.dumps({"name":name, "args":args, "cwd":os.getcwd(),
        "env":{k:os.environ.get(k) for k in ("PROTOC","SWAG","CGO_ENABLED","EXTRA_BUILD")}}) + "\\n")
if name == "make":
    sys.exit(99)
if name == os.environ.get("FAIL_TOOL") and (not os.environ.get("FAIL_ARG") or os.environ["FAIL_ARG"] in args):
    sys.exit(7)
"""


@unittest.skipUnless(TASK, "Task CLI is not installed")
class TaskInterfaceTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve() / "checkout with spaces"
        self.root.mkdir()
        shutil.copyfile(ROOT / "Taskfile.yml", self.root / "Taskfile.yml")
        for name in ("api", "cfn", "samples/template-ce"):
            (self.root / name).mkdir(parents=True)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        for name in (
            "go",
            "custom go",
            "gofmt",
            "python3",
            "custom python",
            "uv",
            "swag",
            "docker",
            "make",
        ):
            tool = self.bin / name
            tool.write_text(f"#!{sys.executable}\n" + TOOL)
            tool.chmod(0o755)
        self.log = self.root / "commands.jsonl"
        self.env = {
            k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR") if k in os.environ
        }
        self.env.update(
            PATH=str(self.bin) + os.pathsep + self.env["PATH"],
            TASK_TEST_LOG=str(self.log),
        )

    def run_task(self, *args, extra=None):
        self.log.unlink(missing_ok=True)
        result = subprocess.run(
            [TASK, "--dir", str(self.root), *args],
            env=self.env | (extra or {}),
            capture_output=True,
            text=True,
            timeout=15,
        )
        calls = (
            [json.loads(line) for line in self.log.read_text().splitlines()]
            if self.log.exists()
            else []
        )
        self.assertFalse(any(c["name"] == "make" for c in calls))
        return result, calls

    def test_api_and_cfn_leaf_arguments_and_directories(self):
        cases = {
            "api:test": [("go", ["test", "-count=1", "./..."], "api")],
            "api:lint": [
                ("gofmt", ["-l", "."], "api"),
                ("go", ["vet", "./..."], "api"),
            ],
            "api:openapi:check": [
                (
                    "uv",
                    [
                        "run",
                        "--no-project",
                        "--with",
                        "openapi-spec-validator==0.7.2",
                        "python",
                        "tools/check_openapi.py",
                    ],
                    "api",
                )
            ],
            "cfn:test": [("go", ["test", "-cover", "-count=1", "./..."], "cfn")],
            "cfn:lint": [
                ("gofmt", ["-l", "."], "cfn"),
                ("go", ["vet", "./..."], "cfn"),
            ],
            "cfn:fmt": [("go", ["fmt", "./..."], "cfn")],
            "cfn:docs": [
                (
                    "swag",
                    [
                        "init",
                        "--parseDependency",
                        "--parseInternal",
                        "--dir",
                        "./cmd/cfn,./pkg/app,./pkg/app/httpapi/cognitionengine",
                        "--output",
                        "./docs/api",
                    ],
                    "cfn",
                )
            ],
            "cfn:docs:check": [
                (
                    "uv",
                    [
                        "run",
                        "--no-project",
                        "--python",
                        "3.11",
                        "python",
                        "scripts/check_docs.py",
                    ],
                    "cfn",
                )
            ],
            "cfn:run": [("go", ["run", "./cmd/cfn"], "cfn")],
            "cfn:build": [
                (
                    "docker",
                    [
                        "build",
                        "-f",
                        "Dockerfile",
                        "-t",
                        "ghcr.io/ioc-project/ioc-scale-cfn-svc:latest",
                        "..",
                    ],
                    "cfn",
                )
            ],
            "cfn:clean": [
                (
                    "docker",
                    ["rmi", "ghcr.io/ioc-project/ioc-scale-cfn-svc:latest"],
                    "cfn",
                )
            ],
        }
        for task, expected in cases.items():
            with self.subTest(task=task):
                result, calls = self.run_task(task)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(
                    [
                        (
                            c["name"],
                            c["args"],
                            str(Path(c["cwd"]).relative_to(self.root)),
                        )
                        for c in calls
                    ],
                    expected,
                )

    def test_proto_aliases_run_both_generators_in_order(self):
        for task in (
            "api:proto",
            "proto",
            "cfn:proto",
            "api:proto:check",
            "proto:check",
            "cfn:proto:check",
        ):
            with self.subTest(task=task):
                result, calls = self.run_task(task)
                self.assertEqual(result.returncode, 0, result.stderr)
                flag = ["--check"] if task.endswith(":check") else []
                self.assertEqual(
                    [(c["name"], c["args"]) for c in calls],
                    [
                        ("python3", ["tools/generate_proto.py", *flag]),
                        (
                            "uv",
                            [
                                "run",
                                "--frozen",
                                "python",
                                "scripts/generate_proto.py",
                                *flag,
                            ],
                        ),
                    ],
                )
                self.assertEqual(Path(calls[0]["cwd"]), self.root / "api")
                self.assertEqual(
                    Path(calls[1]["cwd"]), self.root / "samples/template-ce"
                )

    def test_tool_image_and_build_environment_overrides(self):
        result, calls = self.run_task("api:test", "GO=" + str(self.bin / "custom go"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls[0]["name"], "custom go")
        result, calls = self.run_task(
            "api:proto:check",
            "PYTHON=" + str(self.bin / "custom python"),
            extra={"PROTOC": "/pinned/protoc"},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls[0]["name"], "custom python")
        self.assertEqual(calls[0]["env"]["PROTOC"], "/pinned/protoc")
        result, calls = self.run_task(
            "cfn:docs:check",
            "SWAG=/pinned/swag",
            "PYTHON=" + str(self.bin / "custom python"),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls[0]["env"]["SWAG"], "/pinned/swag")
        self.assertEqual(calls[0]["name"], "uv")
        self.assertEqual(
            calls[0]["args"][-2:],
            [str(self.bin / "custom python"), "scripts/check_docs.py"],
        )
        for overrides, image in (
            (
                ["BUILD_VERSION=revision"],
                "ghcr.io/ioc-project/ioc-scale-cfn-svc:revision",
            ),
            (
                [
                    "IMAGE_NAME=example.invalid/cfn",
                    "IMAGE_TAG=pinned",
                    "BUILD_VERSION=ignored",
                ],
                "example.invalid/cfn:pinned",
            ),
        ):
            result, calls = self.run_task("cfn:build", *overrides)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(calls[0]["args"][-2], image)
        result, calls = self.run_task(
            "cfn:run", "GO_BUILD_ENV=CGO_ENABLED=1 EXTRA_BUILD=yes"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls[0]["env"]["CGO_ENABLED"], "1")
        self.assertEqual(calls[0]["env"]["EXTRA_BUILD"], "yes")

    def test_failures_stop_following_commands(self):
        for task, tool, arg in (
            ("api:proto:check", "python3", ""),
            ("api:lint", "go", "vet"),
            ("cfn:test", "go", "test"),
            ("cfn:docs:check", "uv", ""),
            ("api:openapi:check", "uv", ""),
        ):
            with self.subTest(task=task):
                result, calls = self.run_task(
                    task, extra={"FAIL_TOOL": tool, "FAIL_ARG": arg}
                )
                self.assertNotEqual(result.returncode, 0)
                if task == "api:proto:check":
                    self.assertEqual(len(calls), 1)
        result, _ = self.run_task("cfn:clean", extra={"FAIL_TOOL": "docker"})
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_shell_tools_and_image_overrides_win_over_dotenv(self):
        (self.root / ".env").write_text("GO=go\nIMAGE_TAG=dotenv\nSWAG=dotenv-swag\n")
        result, calls = self.run_task(
            "api:test", extra={"GO": str(self.bin / "custom go")}
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls[0]["name"], "custom go")
        result, calls = self.run_task("cfn:build", extra={"IMAGE_TAG": "from-shell"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            calls[0]["args"][-2], "ghcr.io/ioc-project/ioc-scale-cfn-svc:from-shell"
        )
        result, calls = self.run_task("cfn:docs:check", extra={"SWAG": "shell-swag"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls[0]["env"]["SWAG"], "shell-swag")
        result, calls = self.run_task(
            "cfn:docs:check", extra={"PYTHON": str(self.bin / "custom python")}
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls[0]["args"][-2], str(self.bin / "custom python"))
