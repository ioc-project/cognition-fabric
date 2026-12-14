# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

"""Lock Management's real REST serialization to the fixture consumed by CFN."""

import json
from datetime import datetime
from pathlib import Path
from uuid import UUID

from server.schemas.policy import MAX_CONTEXT_BYTES, PolicyContextRead

FIXTURE = Path(__file__).resolve().parents[2] / "api/mgmt/testdata/policy-context-v1.json"


def reference(number):
    return f"{number:08x}-1111-4111-8111-111111111111"


def management_response(client, workspace_id):
    def post(path, body, **kwargs):
        response = client.post(path, json=body, **kwargs)
        assert response.status_code == 201, response.text
        return response.json()

    base = f"/api/workspaces/{workspace_id}/multi-agentic-systems"
    mas = post(
        base,
        {
            "name": "Contract MAS",
            "agents": [{"agent_id": "initiator"}, {"agent_id": "receiver"}],
            "mcp_servers": [{"name": "Documents", "tools": []}],
        },
    )
    path = f"{base}/{mas['id']}"
    inventory = client.get(path).json()
    agents = {agent["agent_id"]: agent["cf_agent_id"] for agent in inventory["agents"]}
    server = inventory["mcp_servers"][0]["id"]
    policies = [
        post(
            "/api/policies",
            {
                "name": name,
                "description": "Detect café, 雪 and ☃ data.",
                "effect": effect,
                "extensions": {"values": [None, True, 1.5, 9007199254740991, {"label": "雪"}]},
            },
            params={"workspace_id": workspace_id},
        )
        for name, effect in [("Sensitive data", "deny"), ("Approved data", "allow")]
    ]
    team = post(path + "/agent-policy-groups", {"name": "Équipe ☃", "members": ["initiator"]})
    direct = {"type": "agent", "cf_agent_id": agents["initiator"]}
    destination = {"type": "agent", "cf_agent_id": agents["receiver"]}
    parent = post(
        path + "/policy-assignments",
        {
            "policy_id": policies[0]["id"],
            "protocol": "a2a",
            "source": {"type": "group", "group_id": team["id"]},
            "destination": destination,
        },
    )
    child = post(
        path + "/policy-assignments",
        {
            "policy_id": policies[1]["id"],
            "protocol": "a2a",
            "source": direct,
            "destination": destination,
            "coverage": "response",
            "exception_to_assignment_id": parent["id"],
        },
    )
    mcp = post(
        path + "/policy-assignments",
        {
            "policy_id": policies[0]["id"],
            "protocol": "mcp",
            "source": {"type": "any"},
            "destination": {"type": "mcp_server", "mcp_server_id": server},
        },
    )
    response = client.get(path, params={"include_policy_context": True})
    assert response.status_code == 200, response.text
    # Normalize only generated identities and timestamps. All wire keys, values,
    # default/null handling, UTF-8 content and read metadata come from FastAPI.
    identities = [
        workspace_id,
        mas["id"],
        agents["initiator"],
        agents["receiver"],
        server,
        policies[0]["id"],
        policies[1]["id"],
        team["id"],
        parent["id"],
        child["id"],
        mcp["id"],
    ]
    replacements = {value: reference(index) for index, value in enumerate(identities, 1)}
    assert all(str(UUID(value)) == value for value in identities)

    def normalize(value, key=None):
        if isinstance(value, dict):
            return {key: normalize(child, key) for key, child in value.items()}
        if isinstance(value, list):
            result = [normalize(child) for child in value]
            if key == "agents":
                return sorted(result, key=lambda row: row["agent_id"])
            return (
                sorted(result, key=lambda row: row["id"])
                if result and isinstance(result[0], dict) and "id" in result[0]
                else result
            )
        if isinstance(value, str):
            if key in {"created_at", "updated_at"}:
                assert value.endswith("Z")
                assert datetime.fromisoformat(value).utcoffset().total_seconds() == 0
                return "2026-01-01T00:00:00Z"
            return replacements.get(value, value)
        return value

    return normalize(response.json())


def test_management_policy_context_matches_shared_cfn_fixture(client, created_workspace):
    assert management_response(client, created_workspace) == json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_individually_valid_scopes_can_exceed_aggregate_context_limit():
    context = json.loads(FIXTURE.read_text(encoding="utf-8"))["policy_context"]
    template_group, template_assignment = context["groups"][0], context["assignments"][0]
    members = [f"{index:04d}" + "x" * 251 for index in range(512)]
    context["groups"] = [{**template_group, "id": reference(100 + index), "members": members} for index in range(128)]
    context["assignments"] = [
        {
            **template_assignment,
            "id": reference(300 + index),
            "source": {"type": "group", "group_id": context["groups"][2 * index]["id"]},
            "destination": {"type": "group", "group_id": context["groups"][2 * index + 1]["id"]},
        }
        for index in range(64)
    ]
    context["policies"] = context["policies"][:1]
    assert PolicyContextRead(**context).encoded_size() > MAX_CONTEXT_BYTES
    context["groups"] = context["groups"][:-2]
    context["assignments"] = context["assignments"][:-1]
    assert PolicyContextRead(**context).encoded_size(reserve_policy_capacity=True) < MAX_CONTEXT_BYTES
