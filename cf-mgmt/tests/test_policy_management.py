# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

"""Policy control-plane contracts and transactional integrity on disposable PostgreSQL."""

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy import event
from sqlalchemy.exc import IntegrityError

from server.authn.auth import get_auth_user
from server.authz.authz_service import authz_service
from server.database.relational_db.db import RelationalDB
from server.database.relational_db.models.agent import Agent
from server.database.relational_db.models.policy import (
    AgentPolicyGroup,
    AgentPolicyGroupMember,
    Policy,
    PolicyAssignment,
)
from server.main import app
from server.schemas.policy import AgentPolicyGroupWrite, PolicyAssignmentWrite, PolicyContextRead, PolicyWrite
from server.services.mas_metadata import lock_mas
from server.services.policy import policy_service
from server.services import policy as policy_module
from server.services import multi_agentic_system as mas_module

USER = {"id": "00000000-0000-0000-0000-000000000000", "role": "admin"}


def definition(**changes):
    return {"name": "Payment data", "description": "Payment credentials.", **changes}


def expect(response, status=200):
    assert response.status_code == status, response.text
    return response.json() if status != 204 else None


@pytest.fixture
def setup(client, created_workspace):
    base = f"/api/workspaces/{created_workspace}/multi-agentic-systems"
    mas_id = expect(
        client.post(
            base,
            json={
                "name": "Policy MAS",
                "agents": [{"agent_id": a} for a in ("a", "b", "c")],
                "mcp_servers": [{"name": "docs", "tools": []}],
            },
        ),
        201,
    )["id"]
    path = f"{base}/{mas_id}"
    policy = expect(client.post("/api/policies", json=definition(), params={"workspace_id": created_workspace}), 201)
    agents = {agent["agent_id"]: agent["cf_agent_id"] for agent in expect(client.get(path))["agents"]}
    return {"ws": created_workspace, "mas": mas_id, "base": base, "path": path, "policy": policy, "agents": agents}


def agent_selector(setup, agent_id="a"):
    return {"type": "agent", "cf_agent_id": setup["agents"][agent_id]}


def assignment(setup, **changes):
    return {
        "policy_id": setup["policy"]["id"],
        "effect": "allow" if changes.get("exception_to_assignment_id") else "deny",
        "protocol": "a2a",
        "source": {"type": "any"},
        "destination": {"type": "any"},
        **changes,
    }


def assign(client, setup, **changes):
    return expect(client.post(setup["path"] + "/policy-assignments", json=assignment(setup, **changes)), 201)


def writable_assignment(row):
    return {key: row[key] for key in PolicyAssignmentWrite.model_fields}


@pytest.mark.parametrize("value", [None, "", " \t\r\n", "\u0085\u00a0\u2003\u3000", "\x1c\x1f"])
def test_policy_description_is_nonblank_without_changing_group_descriptions(value):
    with pytest.raises(ValidationError):
        PolicyWrite(**definition(description=value))
    assert AgentPolicyGroupWrite(name="Empty", description="").description == ""
    assert AgentPolicyGroupWrite(name="Optional").description == ""


def test_policy_description_is_required_lossless_and_effect_is_forbidden(client, setup):
    body = definition()
    del body["description"]
    with pytest.raises(ValidationError):
        PolicyWrite(**body)
    for effect in (None, "allow", "deny"):
        expect(client.post("/api/policies", params={"workspace_id": setup["ws"]}, json=definition(effect=effect)), 422)
    value = " \n Payment credentials.\t\u00a0"
    row = expect(
        client.post(
            "/api/policies",
            params={"workspace_id": setup["ws"]},
            json=definition(description=value, extensions={"effect": "opaque"}),
        ),
        201,
    )
    assert row["description"] == value and row["extensions"] == {"effect": "opaque"} and "effect" not in row
    assert PolicyWrite(**definition(description="\ufeff")).description == "\ufeff"


@pytest.mark.parametrize("effect", [None, "block", True])
def test_root_decision_is_required(client, setup, effect):
    body = assignment(setup, effect=effect)
    expect(client.post(setup["path"] + "/policy-assignments", json=body), 422)
    body.pop("effect")
    expect(client.post(setup["path"] + "/policy-assignments", json=body), 422)


@pytest.mark.parametrize("submitted", ["omit", None, "allow"])
def test_exception_decisions_storage_reads_roundtrip_and_staleness(client, setup, submitted):
    path = setup["path"] + "/policy-assignments"
    root = assign(client, setup)
    body = assignment(setup, exception_to_assignment_id=root["id"], effect=submitted)
    if submitted == "omit":
        body.pop("effect")
    child = expect(client.post(path, json=body), 201)
    assert child["effect"] == "allow"
    with RelationalDB().get_session() as session:
        assert session.get(PolicyAssignment, child["id"]).effect is None
    child = expect(client.put(f"{path}/{child['id']}", json=writable_assignment(child)))
    before = child.copy()
    expect(client.put(f"{path}/{root['id']}", json=writable_assignment({**root, "effect": "allow"})))
    current = expect(client.get(f"{path}/{child['id']}"))
    assert current == {**before, "effect": "deny"}
    with RelationalDB().get_session() as session:
        assert session.get(PolicyAssignment, child["id"]).effect is None
    for offset in range(2):
        page = expect(client.get(path, params={"limit": 1, "offset": offset}))["assignments"]
        assert page[0]["effect"] == ("deny" if page[0]["id"] == child["id"] else "allow")
    context = expect(client.get(setup["path"], params={"include_policy_context": "true"}))["policy_context"]
    assert {row["id"]: row["effect"] for row in context["assignments"]} == {root["id"]: "allow", child["id"]: "deny"}
    error = expect(client.put(f"{path}/{child['id']}", json=writable_assignment(before)), 422)["detail"]
    assert error == {
        "code": "invalid_policy_scope",
        "message": "An exception must have the opposite effect of its parent",
    }
    assert expect(client.get(f"{path}/{child['id']}")) == current
    expect(client.put(f"{path}/{child['id']}", json=writable_assignment(current)))
    for omitted in (False, True):
        body = writable_assignment(before)
        if omitted:
            body.pop("effect")
        else:
            body["effect"] = None
        assert expect(client.put(f"{path}/{child['id']}", json=body))["effect"] == "deny"


def test_same_policy_opposite_roots_and_different_policy_exception(client, setup):
    root = assign(client, setup, effect="allow")
    assert assign(client, setup, effect="deny")["policy_id"] == root["policy_id"]
    other = expect(
        client.post("/api/policies", params={"workspace_id": setup["ws"]}, json=definition(name="Names")), 201
    )
    for policy_id in (root["policy_id"], other["id"]):
        assert (
            assign(client, setup, policy_id=policy_id, effect="deny", exception_to_assignment_id=root["id"])["effect"]
            == "deny"
        )
    expect(
        client.post(
            setup["path"] + "/policy-assignments",
            json=assignment(setup, effect="allow", exception_to_assignment_id=root["id"]),
        ),
        422,
    )


def test_set_containment_allows_singleton_and_empty_groups_under_agent(client, setup):
    root = assign(client, setup, source=agent_selector(setup))
    for name, members in (("Singleton", ["a"]), ("Empty", [])):
        team = group(client, setup, name=name, members=members)
        assign(client, setup, source={"type": "group", "group_id": team["id"]}, exception_to_assignment_id=root["id"])
    expect(
        client.post(
            setup["path"] + "/policy-assignments", json=assignment(setup, exception_to_assignment_id=root["id"])
        ),
        422,
    )


def test_assignment_effect_database_checks(client, setup):
    root = assign(client, setup)
    child = assign(client, setup, exception_to_assignment_id=root["id"])
    for row_id, value in ((root["id"], None), (root["id"], "block"), (child["id"], "allow")):
        with RelationalDB().get_session() as session:
            session.get(PolicyAssignment, row_id).effect = value
            with pytest.raises(IntegrityError):
                session.flush()
            session.rollback()


def group(client, setup, name="team", members=None):
    return expect(
        client.post(setup["path"] + "/agent-policy-groups", json={"name": name, "members": members or []}), 201
    )


def test_catalogue_lossless_json_crud_and_server_metadata(created_workspace, client):
    extensions = {"array": [None, True, 1, 1.5, "café"], "safe": 9007199254740991, "opaque": {"scope": "sample"}}
    row = expect(
        client.post(
            "/api/policies", json=definition(extensions=extensions), params={"workspace_id": created_workspace}
        ),
        201,
    )
    assert row["extensions"] == extensions and row["readonly"] is False
    assert row["created_at"].endswith("Z") and row["updated_at"].endswith("Z")
    assert expect(client.get(f"/api/policies/{row['id']}", params={"workspace_id": created_workspace})) == row
    assert expect(client.get("/api/policies?limit=1", params={"workspace_id": created_workspace, "limit": 1}))[
        "policies"
    ] == [row]
    updated = expect(
        client.put(
            f"/api/policies/{row['id']}",
            json=definition(name="Updated"),
            params={"workspace_id": created_workspace},
        )
    )
    assert updated["id"] == row["id"] and updated["created_at"] == row["created_at"]
    assert updated["extensions"] == {} and "effect" not in updated
    expect(client.delete(f"/api/policies/{row['id']}", params={"workspace_id": created_workspace}), 204)
    expect(client.get(f"/api/policies/{row['id']}", params={"workspace_id": created_workspace}), 404)
    assert expect(client.get("/api/policies", params={"workspace_id": created_workspace}))["total"] == 0


@pytest.mark.parametrize(
    "field,value",
    [
        ("readonly", True),
        ("readonly", False),
        ("workspace_id", None),
        ("workspace_id", str(uuid4())),
        ("id", str(uuid4())),
        ("created_by", "other-user"),
    ],
)
def test_server_owned_policy_fields_rejected(created_workspace, client, field, value):
    expect(
        client.post("/api/policies", json=definition(**{field: value}), params={"workspace_id": created_workspace}), 422
    )
    row = expect(client.post("/api/policies", json=definition(), params={"workspace_id": created_workspace}), 201)
    expect(
        client.put(
            f"/api/policies/{row['id']}", json=definition(**{field: value}), params={"workspace_id": created_workspace}
        ),
        422,
    )


def test_readonly_definitions_still_assignable_and_mutations_rejected(created_workspace, client, setup):
    with RelationalDB().get_session() as session:
        session.query(Policy).filter_by(id=setup["policy"]["id"]).one().readonly = True
        session.commit()
    path = f"/api/policies/{setup['policy']['id']}"
    assert expect(client.get(path, params={"workspace_id": created_workspace}))["readonly"]
    assert (
        expect(client.put(path, json=definition(), params={"workspace_id": created_workspace}), 409)["detail"]["code"]
        == "readonly_policy"
    )
    expect(client.delete(path, params={"workspace_id": created_workspace}), 409)
    assert assign(client, setup)["policy_id"] == setup["policy"]["id"]


@pytest.mark.parametrize(
    "extensions",
    [
        {"number": 9007199254740992},
        {"number": -9007199254740992},
        {"value": "bad\x00text"},
        {"bad\x00key": 1},
        {"value": "\ud800"},
        {"value": "x" * 17000},
        {"many": [1] * 2049},
    ],
)
def test_untransportable_json_rejected_before_storage(extensions):
    with pytest.raises(ValidationError):
        PolicyWrite(**definition(extensions=extensions))


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -float("inf"), 9007199254740992.0])
def test_nonfinite_or_unsafe_integral_float_rejected(value):
    with pytest.raises(ValidationError):
        PolicyWrite(**definition(extensions={"value": value}))


def test_json_depth_and_core_strings_are_validated():
    nested = {}
    for _ in range(18):
        nested = {"child": nested}
    for body in (definition(extensions=nested), definition(name="bad\x00name"), definition(description="\udfff")):
        with pytest.raises(ValidationError):
            PolicyWrite(**body)


@pytest.mark.parametrize(
    "body",
    [
        definition(extensions={"value": "\ud800"}),
        definition(description="\udfff"),
        definition(extensions={"value": float("nan")}),
        definition(extensions={"value": float("inf")}),
        definition(**{"unknown\ud800": "never reflect this input"}),
    ],
)
def test_invalid_json_values_return_serializable_422_without_input_reflection(created_workspace, client, body):
    # Raw JSON exercises the HTTP error renderer; DTO-only tests miss this path.
    response = client.post(
        "/api/policies",
        content=json.dumps(body, ensure_ascii=True),
        headers={"Content-Type": "application/json"},
        params={"workspace_id": created_workspace},
    )
    details = expect(response, 422)["detail"]
    assert details and all(set(item) == {"loc", "msg", "type"} for item in details)
    response.content.decode("utf-8")
    assert "never reflect this input" not in response.text
    assert expect(client.get("/api/policies", params={"workspace_id": created_workspace}))["total"] == 0


def test_groups_store_cf_identity_and_direct_assignments_do_not_create_groups(client, setup):
    saved = group(client, setup, members=["a", "b"])
    selector = agent_selector(setup)
    destination = agent_selector(setup, "b")
    row = assign(client, setup, source=selector, destination=destination)
    with RelationalDB().get_session() as session:
        members = session.query(AgentPolicyGroupMember).filter_by(group_id=saved["id"]).all()
        assert {m.cf_agent_id for m in members} == {
            a.cf_agent_id
            for a in session.query(Agent).filter(Agent.mas_id == setup["mas"], Agent.agent_id.in_(["a", "b"]))
        }
        stored = session.query(PolicyAssignment).filter_by(id=row["id"]).one()
        assert stored.source_agent_id == setup["agents"]["a"]
        assert stored.destination_agent_id == setup["agents"]["b"]
    assert row["source"] == selector and row["destination"] == destination
    assert expect(client.get(setup["path"] + "/agent-policy-groups"))["total"] == 1
    expect(client.put(setup["path"], json={"agents": [{"agent_id": a, "name": a.upper()} for a in ("a", "b", "c")]}))
    assert expect(client.get(setup["path"] + f"/policy-assignments/{row['id']}"))["source"] == selector
    renamed = expect(
        client.put(
            setup["path"] + f"/agent-policy-groups/{saved['id']}", json={"name": "renamed", "members": ["b", "a"]}
        )
    )
    assert renamed["id"] == saved["id"] and renamed["members"] == ["a", "b"]


@pytest.mark.parametrize(
    "changes",
    [
        {"coverage": "delegation"},
        {"coverage": "both"},
        {"coverage": ["request", "response"]},
        {"enabled": "true"},
        {"protocol": "llm"},
        {"source": ["a", "b"]},
        {"source": {"type": "any", "agent_id": "a"}},
        {"protocol": "mcp", "destination": {"type": "agent", "cf_agent_id": str(uuid4())}},
        {"destination": {"type": "mcp_server", "mcp_server_id": str(uuid4())}},
        {"source": {"type": "agent", "cf_agent_id": str(uuid4())}},
    ],
)
def test_invalid_assignment_shapes_and_references(client, setup, changes):
    expect(client.post(setup["path"] + "/policy-assignments", json=assignment(setup, **changes)), 422)


def test_agent_assignment_selectors_are_typed_and_canonical_uuids(client, setup):
    source = {"type": "agent", "cf_agent_id": setup["agents"]["a"].upper()}
    destination = {"type": "agent", "cf_agent_id": setup["agents"]["b"].upper()}
    body = assignment(setup, source=source, destination=destination)
    data = PolicyAssignmentWrite(**body)
    assert isinstance(data.source.cf_agent_id, UUID) and isinstance(data.destination.cf_agent_id, UUID)
    row = expect(client.post(setup["path"] + "/policy-assignments", json=body), 201)
    assert row["source"] == agent_selector(setup) and row["destination"] == agent_selector(setup, "b")
    updated = expect(
        client.put(
            setup["path"] + f"/policy-assignments/{row['id']}",
            json=assignment(setup, source=destination, destination=source),
        )
    )
    assert updated["source"] == agent_selector(setup, "b") and updated["destination"] == agent_selector(setup)
    with RelationalDB().get_session() as session:
        stored = session.query(PolicyAssignment).filter_by(id=row["id"]).one()
        assert stored.source_agent_id == setup["agents"]["b"]
        assert stored.destination_agent_id == setup["agents"]["a"]


@pytest.mark.parametrize("endpoint", ["source", "destination"])
@pytest.mark.parametrize("value", [None, "", "a", "not-a-uuid", 7, True, [], {}])
def test_agent_assignment_rejects_non_uuid_cf_agent_ids(client, setup, endpoint, value):
    body = assignment(setup, **{endpoint: {"type": "agent", "cf_agent_id": value}})
    expect(client.post(setup["path"] + "/policy-assignments", json=body), 422)
    assert expect(client.get(setup["path"] + "/policy-assignments"))["total"] == 0


@pytest.mark.parametrize("endpoint", ["source", "destination"])
def test_agent_assignment_rejects_legacy_agent_id_even_with_cf_uuid(client, setup, endpoint):
    row = assign(client, setup)
    collection = setup["path"] + "/policy-assignments"
    for value in ("a", setup["agents"]["a"]):
        for selector in (
            {"type": "agent", "agent_id": value},
            {**agent_selector(setup), "agent_id": value},
        ):
            body = assignment(setup, **{endpoint: selector})
            for response in (
                client.post(collection, json=body),
                client.put(f"{collection}/{row['id']}", json=body),
            ):
                details = expect(response, 422)["detail"]
                assert any(item["type"] == "extra_forbidden" and item["loc"][-1] == "agent_id" for item in details)
    assert expect(client.get(collection)) == {"assignments": [row], "total": 1}


@pytest.mark.parametrize("endpoint", ["source", "destination"])
def test_agent_assignment_rejects_unknown_and_cross_mas_cf_uuids(client, setup, endpoint):
    other_id = expect(
        client.post(setup["base"], json={"name": "Other UUID owner", "agents": [{"agent_id": "a"}]}), 201
    )["id"]
    other_agent = expect(client.get(f"{setup['base']}/{other_id}"))["agents"][0]
    row = assign(client, setup, source=agent_selector(setup), destination=agent_selector(setup, "b"))
    collection = setup["path"] + "/policy-assignments"
    for cf_agent_id in (str(uuid4()), other_agent["cf_agent_id"]):
        body = assignment(setup, **{endpoint: {"type": "agent", "cf_agent_id": cf_agent_id}})
        for response in (
            client.post(collection, json=body),
            client.put(f"{collection}/{row['id']}", json=body),
        ):
            assert expect(response, 422)["detail"]["code"] == "invalid_policy_scope"
    assert expect(client.get(f"{collection}/{row['id']}")) == row
    assert expect(client.get(collection)) == {"assignments": [row], "total": 1}


def test_existing_uuid_assignment_readback_survives_retained_agent_runtime_id_changes(client, setup):
    team = group(client, setup, members=["a", "b"])
    assignment_id = str(uuid4())
    # Existing rows already store CF UUIDs; reading them needs no data conversion.
    with RelationalDB().get_session() as session:
        session.add(
            PolicyAssignment(
                id=assignment_id,
                mas_id=setup["mas"],
                policy_id=setup["policy"]["id"],
                effect="deny",
                protocol="a2a",
                source_type="agent",
                source_agent_id=setup["agents"]["a"],
                destination_type="agent",
                destination_agent_id=setup["agents"]["b"],
                created_by=USER["id"],
                updated_by=USER["id"],
            )
        )
        session.commit()
    collection = setup["path"] + "/policy-assignments"
    before = expect(client.get(f"{collection}/{assignment_id}"))
    assert before["source"] == agent_selector(setup) and before["destination"] == agent_selector(setup, "b")
    # Simulate a runtime-ID change on the retained inventory rows, preserving their UUIDs.
    with RelationalDB().get_session() as session:
        for runtime_id in ("a", "b"):
            agent = session.get(Agent, setup["agents"][runtime_id])
            agent.agent_id = f"renamed-{runtime_id}"
        session.commit()
    assert expect(client.get(f"{collection}/{assignment_id}")) == before
    assert expect(client.get(collection)) == {"assignments": [before], "total": 1}
    snapshot = expect(client.get(setup["path"], params={"include_policy_context": "true"}))["policy_context"]
    assert snapshot["assignments"] == [before]
    assert expect(client.get(setup["path"] + f"/agent-policy-groups/{team['id']}"))["members"] == [
        "renamed-a",
        "renamed-b",
    ]


@pytest.mark.parametrize("parent_coverage", ["any", "request", "response"])
@pytest.mark.parametrize("coverage", ["any", "request", "response"])
def test_parent_exception_coverage_containment(client, setup, parent_coverage, coverage):
    parent = assign(client, setup, coverage=parent_coverage)
    response = client.post(
        setup["path"] + "/policy-assignments",
        json=assignment(setup, coverage=coverage, exception_to_assignment_id=parent["id"]),
    )
    expect(response, 201 if parent_coverage == "any" or coverage == parent_coverage else 422)


def test_group_scope_revalidation_rolls_back_expansion_and_parent_shrink(client, setup):
    parent_group = group(client, setup, members=["a", "b"])
    child_group = group(client, setup, "exception", ["a"])
    parent = assign(client, setup, source={"type": "group", "group_id": parent_group["id"]})
    assign(
        client,
        setup,
        source={"type": "group", "group_id": child_group["id"]},
        exception_to_assignment_id=parent["id"],
        coverage="response",
    )
    for saved, members in ((child_group, ["a", "c"]), (parent_group, ["b"])):
        path = setup["path"] + f"/agent-policy-groups/{saved['id']}"
        expect(client.put(path, json={"name": saved["name"], "members": members}), 422)
        assert expect(client.get(path)) == saved
    # Even a finite group containing the entire current inventory is not 'any'.
    expect(
        client.put(
            setup["path"] + f"/agent-policy-groups/{parent_group['id']}",
            json={"name": "team", "members": ["a", "b", "c"]},
        )
    )
    expect(
        client.post(
            setup["path"] + "/policy-assignments", json=assignment(setup, exception_to_assignment_id=parent["id"])
        ),
        422,
    )


def test_no_nested_or_orphan_exceptions_and_dependency_deletion(created_workspace, client, setup):
    team = group(client, setup, members=["a"])
    parent = assign(client, setup, source={"type": "group", "group_id": team["id"]}, enabled=False)
    child = assign(client, setup, source=agent_selector(setup), exception_to_assignment_id=parent["id"], enabled=False)
    other = assign(client, setup)
    collection = setup["path"] + "/policy-assignments"
    expect(client.post(collection, json=assignment(setup, exception_to_assignment_id=child["id"])), 422)
    expect(
        client.put(f"{collection}/{parent['id']}", json=assignment(setup, exception_to_assignment_id=other["id"])), 422
    )
    expect(client.delete(f"{collection}/{parent['id']}"), 409)
    expect(client.delete(setup["path"] + f"/agent-policy-groups/{team['id']}"), 409)
    expect(client.delete(f"/api/policies/{setup['policy']['id']}", params={"workspace_id": created_workspace}), 409)
    expect(client.delete(f"{collection}/{child['id']}"), 204)
    expect(client.delete(f"{collection}/{parent['id']}"), 204)
    expect(client.delete(setup["path"] + f"/agent-policy-groups/{team['id']}"), 204)


@pytest.mark.parametrize("reference", ["group", "assignment"])
def test_inventory_agent_removal_preflight_and_rollback(client, setup, reference):
    if reference == "group":
        group(client, setup, members=["a"])
    else:
        assign(client, setup, source=agent_selector(setup), enabled=False)
    before = expect(client.get(setup["path"]))
    response = expect(client.put(setup["path"], json={"description": "must roll back", "agents": []}), 422)
    assert response["detail"]["code"] == "dangling_references"
    assert response["detail"]["references"][0]["agent_id"] == "a"
    assert "first" in response["detail"]["message"] and "MAS payload" in response["detail"]["message"]
    assert expect(client.get(setup["path"])) == before


def test_mcp_uuid_assignment_rename_guard_and_mas_deletion(created_workspace, client, setup):
    before = expect(client.get(setup["path"]))
    server_id = before["mcp_servers"][0]["id"]
    row = assign(
        client,
        setup,
        protocol="mcp",
        source=agent_selector(setup),
        destination={"type": "mcp_server", "mcp_server_id": server_id},
    )
    group(client, setup, members=["a"])
    response = expect(client.put(setup["path"], json={"mcp_servers": [{"name": "renamed"}]}), 422)
    assert response["detail"]["references"][0]["mcp_server_id"] == server_id
    expect(client.delete(setup["path"] + f"/policy-assignments/{row['id']}"), 204)
    updated = expect(client.put(setup["path"], json={"mcp_servers": [{"name": "renamed"}]}))
    assert updated["mcp_servers"][0]["id"] != server_id
    parent = assign(client, setup)
    assign(client, setup, exception_to_assignment_id=parent["id"])
    expect(client.delete(setup["path"]), 204)
    with RelationalDB().get_session() as session:
        assert session.query(PolicyAssignment).filter_by(mas_id=setup["mas"]).count() == 0
        assert session.query(AgentPolicyGroupMember).filter_by(mas_id=setup["mas"]).count() == 0
    expect(client.get(f"/api/policies/{setup['policy']['id']}", params={"workspace_id": created_workspace}))


def test_wrong_mas_references_and_shared_workspace_catalogue(client, setup):
    other_id = expect(client.post(setup["base"], json={"name": "Other MAS", "agents": [{"agent_id": "a"}]}), 201)["id"]
    other = {**setup, "path": setup["base"] + "/" + other_id, "mas": other_id}
    team = group(client, setup, members=["a"])
    row = assign(client, setup)
    expect(client.get(other["path"] + f"/agent-policy-groups/{team['id']}"), 404)
    expect(client.delete(other["path"] + f"/policy-assignments/{row['id']}"), 404)
    expect(
        client.post(
            other["path"] + "/policy-assignments",
            json=assignment(other, source={"type": "group", "group_id": team["id"]}),
        ),
        422,
    )
    # The same workspace definition is reusable; each MAS still resolves its own agent identities.
    other_assignment = assign(client, other)
    assert other_assignment["policy_id"] == setup["policy"]["id"]
    with RelationalDB().get_session() as session:
        foreign_agent = session.query(Agent).filter_by(mas_id=other_id).one()
        session.add(
            AgentPolicyGroupMember(mas_id=setup["mas"], group_id=team["id"], cf_agent_id=foreign_agent.cf_agent_id)
        )
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()
        stored = session.query(PolicyAssignment).filter_by(id=row["id"]).one()
        stored.exception_to_assignment_id = other_assignment["id"]
        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()


@pytest.mark.parametrize(
    "role,actions",
    [("admin", {"create", "get", "list", "update", "delete"}), ("viewer", {"get", "list"}), ("guest", set())],
)
def test_policy_rbac(role, actions):
    for resource in ("policy", "agent_policy_group", "policy_assignment"):
        for action in ("create", "get", "list", "update", "delete"):
            assert authz_service.check_permission({"id": "test", "role": role}, action, resource) == (action in actions)


def test_workspace_ownership_and_endpoint_permission_checks(created_workspace, client, setup):
    try:
        app.dependency_overrides[get_auth_user] = lambda: {**USER, "role": "viewer"}
        expect(client.get(setup["path"] + "/policy-assignments"))
        expect(client.post("/api/policies", json=definition(), params={"workspace_id": created_workspace}), 403)
        app.dependency_overrides[get_auth_user] = lambda: {"id": str(uuid4()), "role": "admin"}
        expect(client.get(setup["path"] + "/policy-assignments"), 404)
        expect(client.get("/api/policies", params={"workspace_id": created_workspace}), 404)
    finally:
        app.dependency_overrides.pop(get_auth_user, None)


def test_workspace_catalogue_rejects_cross_workspace_assignments(client, setup):
    cfn_id = expect(client.get(f"/api/workspaces/{setup['ws']}"))["cfn_id"]
    ws = expect(client.post("/api/workspaces/create", json={"name": "Second workspace", "cfn_id": cfn_id}), 201)["id"]
    base = f"/api/workspaces/{ws}/multi-agentic-systems"
    mas = expect(client.post(base, json={"name": "Second workspace MAS"}), 201)["id"]
    other = {**setup, "ws": ws, "mas": mas, "path": f"{base}/{mas}"}
    expect(client.post(other["path"] + "/policy-assignments", json=assignment(other)), 422)
    expect(client.post(other["path"] + "/agent-policy-groups", json={"name": "Invalid", "members": ["a"]}), 422)
    expect(client.post(setup["path"] + "/agent-policy-groups", json={"name": "Invalid", "members": ["a", "a"]}), 422)
    foreign_policy = expect(client.post("/api/policies", params={"workspace_id": ws}, json=definition()), 201)
    row = assign(
        client,
        setup,
        source=agent_selector(setup),
        destination=agent_selector(setup, "b"),
        coverage="response",
        enabled=False,
    )
    collection = setup["path"] + "/policy-assignments"
    before_assignments = expect(client.get(collection))
    before_mas = expect(client.get(setup["path"]))
    rejected = expect(
        client.put(
            f"{collection}/{row['id']}",
            json=assignment(setup, policy_id=foreign_policy["id"], coverage="request", enabled=True),
        ),
        422,
    )
    assert rejected["detail"]["code"] == "invalid_policy_scope"
    assert expect(client.get(f"{collection}/{row['id']}")) == row
    assert expect(client.get(collection)) == before_assignments
    assert expect(client.get(setup["path"])) == before_mas


def test_protocol_mismatch_reparenting_and_assignment_replace(client, setup):
    root = assign(client, setup, source=agent_selector(setup))
    collection = setup["path"] + "/policy-assignments"
    expect(client.post(collection, json=assignment(setup, protocol="mcp", exception_to_assignment_id=root["id"])), 422)
    row = assign(
        client,
        setup,
        source=agent_selector(setup),
        destination=agent_selector(setup, "b"),
        coverage="response",
        exception_to_assignment_id=root["id"],
    )
    before = expect(client.get(f"{collection}/{row['id']}"))
    expect(client.put(f"{collection}/{row['id']}", json=assignment(setup, exception_to_assignment_id=row["id"])), 422)
    assert expect(client.get(f"{collection}/{row['id']}")) == before
    updated = expect(client.put(f"{collection}/{row['id']}", json=assignment(setup, enabled=False)))
    assert updated["source"] == updated["destination"] == {"type": "any"}
    assert updated["exception_to_assignment_id"] is None and not updated["enabled"]


def test_policy_configuration_keeps_mas_freshness_and_published_config_unchanged(created_workspace, client, setup):
    other_id = expect(client.post(setup["base"], json={"name": "Unrelated config writer"}), 201)["id"]
    cfn_id = expect(client.get(f"/api/workspaces/{setup['ws']}"))["cfn_id"]

    def published_mas():
        node = expect(client.get(f"/api/cognition-fabric-nodes/{cfn_id}"))
        return next(
            mas
            for workspace in node["config"]["workspaces"]
            for mas in workspace["multi_agentic_systems"]
            if mas["id"] == setup["mas"]
        )

    before = expect(client.get(setup["path"]))
    before_published = published_mas()
    team = group(client, setup, members=["a"])
    root = assign(client, setup, source={"type": "group", "group_id": team["id"]})
    expect(
        client.put(setup["path"] + f"/agent-policy-groups/{team['id']}", json={"name": "Edited", "members": ["a", "b"]})
    )
    expect(client.put(setup["path"] + f"/policy-assignments/{root['id']}", json=assignment(setup, coverage="response")))
    expect(client.delete(setup["path"] + f"/policy-assignments/{root['id']}"), 204)
    expect(client.delete(setup["path"] + f"/agent-policy-groups/{team['id']}"), 204)
    expect(
        client.put(
            f"/api/policies/{setup['policy']['id']}",
            json=definition(description="Edited definition"),
            params={"workspace_id": created_workspace},
        )
    )
    assert expect(client.get(setup["path"])) == before
    assert published_mas() == before_published
    # A later unrelated config regeneration must not publish a delayed policy-only change.
    expect(client.put(f"{setup['base']}/{other_id}", json={"description": "Regenerate workspace config"}))
    assert published_mas() == before_published


def test_assignment_list_returns_cf_uuids_without_agent_identity_queries(client, setup):
    for _ in range(4):
        assign(client, setup, source=agent_selector(setup), destination=agent_selector(setup, "b"))
    reads = []

    def observe(connection, cursor, statement, parameters, context, executemany):
        if "FROM agent " in statement:
            reads.append(statement)

    engine = RelationalDB().engine
    event.listen(engine, "before_cursor_execute", observe)
    try:
        rows = expect(client.get(setup["path"] + "/policy-assignments"))["assignments"]
    finally:
        event.remove(engine, "before_cursor_execute", observe)
    assert len(rows) == 4 and reads == []
    assert all(
        row["source"] == agent_selector(setup) and row["destination"] == agent_selector(setup, "b") for row in rows
    )


def test_assignment_waits_for_policy_soft_delete_then_rejects(client, setup):
    writer = RelationalDB().get_session()
    waiting = Event()
    engine = RelationalDB().engine

    def observe(connection, cursor, statement, parameters, context, executemany):
        if "FROM policy " in statement and "FOR SHARE" in statement:
            waiting.set()

    data = PolicyAssignmentWrite(**assignment(setup))
    event.listen(engine, "before_cursor_execute", observe)
    try:
        row = writer.query(Policy).filter_by(id=setup["policy"]["id"]).with_for_update().one()
        from server.utils.timestamps import utc_now

        row.deleted_at = utc_now()
        writer.flush()
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(policy_service.save_assignment, setup["ws"], setup["mas"], data, USER)
            try:
                assert waiting.wait(3)
                assert not future.done()
                writer.commit()
            finally:
                writer.rollback()
            with pytest.raises(HTTPException) as error:
                future.result(timeout=5)
            assert error.value.status_code == 422
        with RelationalDB().get_session() as session:
            assert session.query(PolicyAssignment).count() == 0
    finally:
        writer.close()
        event.remove(engine, "before_cursor_execute", observe)


def test_other_mas_policy_writes_do_not_wait_for_independent_mas_lock(client, setup):
    other = expect(client.post(setup["base"], json={"name": "Independent"}), 201)["id"]
    writer = RelationalDB().get_session()
    try:
        lock_mas(writer, setup["mas"], setup["ws"])
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(
                policy_service.save_group, setup["ws"], other, AgentPolicyGroupWrite(name="Empty group"), USER
            )
            try:
                assert future.result(timeout=3).members == []
            finally:
                writer.rollback()
    finally:
        writer.close()


def test_policy_delete_waits_for_reference_creation_then_returns_conflict(created_workspace, client, setup):
    locked, resume, deleting = Event(), Event(), Event()
    engine = RelationalDB().engine

    def after_query(connection, cursor, statement, parameters, context, executemany):
        if "FROM policy " in statement and "FOR SHARE" in statement:
            locked.set()
            assert resume.wait(5)

    def before_query(connection, cursor, statement, parameters, context, executemany):
        if "FROM policy " in statement and "FOR UPDATE" in statement:
            deleting.set()

    event.listen(engine, "after_cursor_execute", after_query)
    event.listen(engine, "before_cursor_execute", before_query)
    try:
        with ThreadPoolExecutor(2) as pool:
            created = pool.submit(
                policy_service.save_assignment,
                setup["ws"],
                setup["mas"],
                PolicyAssignmentWrite(**assignment(setup)),
                USER,
            )
            try:
                assert locked.wait(3)
                removed = pool.submit(policy_service.delete_policy, setup["policy"]["id"], USER, setup["ws"])
                assert deleting.wait(3)
                assert not removed.done()
            finally:
                resume.set()
            assert created.result(timeout=5).policy_id
            with pytest.raises(HTTPException) as error:
                removed.result(timeout=5)
            assert error.value.status_code == 409
        expect(client.get(f"/api/policies/{setup['policy']['id']}", params={"workspace_id": created_workspace}))
    finally:
        resume.set()
        event.remove(engine, "after_cursor_execute", after_query)
        event.remove(engine, "before_cursor_execute", before_query)


def test_group_deletion_serializes_with_new_assignment(client, setup):
    team = group(client, setup)
    writer = RelationalDB().get_session()
    waiting = Event()
    engine = RelationalDB().engine

    def observe(connection, cursor, statement, parameters, context, executemany):
        if "FROM multi_agentic_system " in statement and "FOR UPDATE" in statement:
            waiting.set()

    event.listen(engine, "before_cursor_execute", observe)
    try:
        lock_mas(writer, setup["mas"], setup["ws"])
        waiting.clear()
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(
                policy_service.save_assignment,
                setup["ws"],
                setup["mas"],
                PolicyAssignmentWrite(**assignment(setup, source={"type": "group", "group_id": team["id"]})),
                USER,
            )
            try:
                assert waiting.wait(3)
                assert not future.done()
                writer.query(AgentPolicyGroup).filter_by(id=team["id"]).delete()
                writer.commit()
            finally:
                writer.rollback()
            with pytest.raises(HTTPException) as error:
                future.result(timeout=5)
            assert error.value.status_code == 422
    finally:
        writer.close()
        event.remove(engine, "before_cursor_execute", observe)


def test_opt_in_policy_context_is_scoped_complete_and_fresh(created_workspace, client, setup):
    unrelated = expect(
        client.post("/api/policies", json=definition(name="Unassigned"), params={"workspace_id": created_workspace}),
        201,
    )
    agents = group(client, setup, members=["a", "b"])
    parent = assign(client, setup, source={"type": "group", "group_id": agents["id"]})
    child = assign(
        client,
        setup,
        source=agent_selector(setup),
        exception_to_assignment_id=parent["id"],
        coverage="response",
    )
    before = expect(client.get(setup["path"]))
    assert "policy_context" not in before
    result = expect(client.get(setup["path"], params={"include_policy_context": "true"}))
    snapshot = result.pop("policy_context")
    assert result == before
    assert snapshot["schema_version"] == "1" and snapshot["mas_id"] == setup["mas"]
    assert snapshot["policies"] == [setup["policy"]]
    assert snapshot["groups"] == [agents]
    assert {row["id"] for row in snapshot["assignments"]} == {parent["id"], child["id"]}
    assert unrelated["id"] not in {row["id"] for row in snapshot["policies"]}
    updated = expect(
        client.put(
            "/api/policies/" + setup["policy"]["id"],
            json=definition(name="New name"),
            params={"workspace_id": created_workspace},
        )
    )
    next_snapshot = expect(client.get(setup["path"], params={"include_policy_context": "true"}))
    assert next_snapshot["updated_at"] == before["updated_at"]
    assert next_snapshot["policy_context"]["policies"] == [updated]
    assert snapshot["policies"] == [setup["policy"]]  # Previous read is immutable.
    expect(client.delete(setup["path"] + "/policy-assignments/" + child["id"]), 204)
    expect(client.delete(setup["path"] + "/policy-assignments/" + parent["id"]), 204)
    empty = expect(client.get(setup["path"], params={"include_policy_context": "true"}))["policy_context"]
    assert empty == {"schema_version": "1", "mas_id": setup["mas"], "policies": [], "groups": [], "assignments": []}


def test_context_capacity_rejects_assignment_growth_atomically(client, setup, monkeypatch):
    row = assign(client, setup, enabled=False)
    path = setup["path"] + "/policy-assignments"
    before = expect(client.get(setup["path"], params={"include_policy_context": True}))["policy_context"]
    budget = PolicyContextRead(**before).encoded_size(reserve_policy_capacity=True)
    monkeypatch.setattr(policy_module, "MAX_CONTEXT_BYTES", budget)

    # Disabled assignments also consume the snapshot budget. Equality is allowed.
    expect(client.put(path + "/" + row["id"], json=assignment(setup, enabled=False)))
    unchanged = expect(client.get(path + "/" + row["id"]))
    rejected = expect(
        client.put(path + "/" + row["id"], json=assignment(setup, enabled=False, coverage="response")), 422
    )
    assert rejected["detail"]["code"] == "invalid_policy_scope"
    assert expect(client.get(path + "/" + row["id"])) == unchanged
    expect(client.post(path, json=assignment(setup)), 422)
    assert expect(client.get(path))["assignments"] == [unchanged]
    assert expect(client.get(setup["path"], params={"include_policy_context": True}))["policy_context"] == {
        **before,
        "assignments": [unchanged],
    }


def test_context_read_capacity_matches_rest_encoding_and_redacts_errors(client, setup, monkeypatch):
    expect(
        client.put(
            "/api/policies/" + setup["policy"]["id"],
            params={"workspace_id": setup["ws"]},
            json=definition(extensions={"text": '雪\t"x\n', "number": 1e-9}),
        )
    )
    assign(client, setup)
    context = expect(client.get(setup["path"], params={"include_policy_context": True}))["policy_context"]
    size = len(JSONResponse(context).body)
    assert PolicyContextRead(**context).encoded_size() == size
    monkeypatch.setattr(mas_module, "MAX_CONTEXT_BYTES", size)
    expect(client.get(setup["path"], params={"include_policy_context": True}))
    monkeypatch.setattr(mas_module, "MAX_CONTEXT_BYTES", size - 1)
    assert expect(client.get(setup["path"], params={"include_policy_context": True}), 500) == {
        "detail": "Invalid or oversized policy context"
    }
    expect(client.get(setup["path"]))


def test_context_capacity_rejects_referenced_group_growth_atomically(client, setup, monkeypatch):
    team = group(client, setup, members=["a"])
    assign(client, setup, source={"type": "group", "group_id": team["id"]})
    before = expect(client.get(setup["path"], params={"include_policy_context": True}))["policy_context"]
    monkeypatch.setattr(
        policy_module, "MAX_CONTEXT_BYTES", PolicyContextRead(**before).encoded_size(reserve_policy_capacity=True)
    )
    path = setup["path"] + "/agent-policy-groups/" + team["id"]
    rejected = expect(client.put(path, json={"name": team["name"], "members": ["a", "b"]}), 422)
    assert rejected["detail"]["code"] == "invalid_policy_scope"
    assert expect(client.get(path)) == team
    assert expect(client.get(setup["path"], params={"include_policy_context": True}))["policy_context"] == before

    # Unreferenced groups are absent from enforcement context and need no reservation.
    unused = group(client, setup, name="Unused", members=["a", "b", "c"])
    expect(client.put(setup["path"] + "/agent-policy-groups/" + unused["id"], json={"name": "Unused", "members": []}))
    expect(
        client.post(
            setup["path"] + "/policy-assignments",
            json=assignment(setup, source={"type": "group", "group_id": unused["id"]}),
        ),
        422,
    )


def test_context_capacity_reserves_definition_growth_and_distinct_policies(client, setup, monkeypatch):
    row = assign(client, setup)
    before = expect(client.get(setup["path"], params={"include_policy_context": True}))["policy_context"]
    budget = PolicyContextRead(**before).encoded_size(reserve_policy_capacity=True)
    monkeypatch.setattr(policy_module, "MAX_CONTEXT_BYTES", budget)
    # A policy can grow without acquiring locks on every referencing MAS.
    updated = expect(
        client.put(
            "/api/policies/" + setup["policy"]["id"],
            params={"workspace_id": setup["ws"]},
            json=definition(description="é" * 4000, extensions={"padding": "x" * 7000}),
        )
    )
    after = expect(client.get(setup["path"], params={"include_policy_context": True}))["policy_context"]
    assert after["policies"] == [updated]
    assert PolicyContextRead(**after).encoded_size() <= budget
    other = expect(
        client.post("/api/policies", params={"workspace_id": setup["ws"]}, json=definition(name="Other")), 201
    )
    # Replacing a single reference fits; introducing a second distinct definition does not.
    expect(
        client.put(setup["path"] + "/policy-assignments/" + row["id"], json=assignment(setup, policy_id=other["id"]))
    )
    # There is room for another assignment, but not another reserved definition.
    monkeypatch.setattr(policy_module, "MAX_CONTEXT_BYTES", budget + 4096)
    assign(client, setup, policy_id=other["id"])
    rejected = expect(client.post(setup["path"] + "/policy-assignments", json=assignment(setup)), 422)
    assert rejected["detail"]["code"] == "invalid_policy_scope"
    context = expect(client.get(setup["path"], params={"include_policy_context": True}))["policy_context"]
    assert [policy["id"] for policy in context["policies"]] == [other["id"]]
    assert len(context["assignments"]) == 2


def test_policy_context_uses_existing_nonblocking_repeatable_read(client, setup):
    """A definition commits between queries; current read stays coherent, next is fresh."""
    from server.services.multi_agentic_system import multi_agentic_system_service

    row = assign(client, setup)
    started, release = Event(), Event()
    session_factory = RelationalDB().get_session
    probe = session_factory()
    engine = probe.get_bind()
    probe.close()

    def pause_after_assignment_read(conn, cursor, statement, parameters, context, executemany):
        if "policy_assignment" in statement and statement.lstrip().upper().startswith("SELECT"):
            started.set()
            assert release.wait(5), "writer did not finish without waiting for the reader"

    event.listen(engine, "after_cursor_execute", pause_after_assignment_read)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(multi_agentic_system_service.get, setup["ws"], setup["mas"], True)
            assert started.wait(5)
            try:
                updated = policy_service.save_policy(
                    PolicyWrite(**definition(name="Concurrent")), USER, setup["ws"], setup["policy"]["id"]
                )
            finally:
                release.set()
            snapshot = future.result(timeout=5).policy_context.model_dump(mode="json")
        assert snapshot["policies"][0]["name"] == setup["policy"]["name"]
        assert snapshot["assignments"][0]["id"] == row["id"]
    finally:
        release.set()
        event.remove(engine, "after_cursor_execute", pause_after_assignment_read)
    next_read = multi_agentic_system_service.get(setup["ws"], setup["mas"], True)
    assert next_read.policy_context.policies[0].name == updated.name


def test_groups_created_atomically_during_mas_onboarding(client, created_workspace, monkeypatch):
    from server.services.cognition_fabric_node import cognition_fabric_node_service

    published = []
    monkeypatch.setattr(
        cognition_fabric_node_service,
        "update_config_for_workspace",
        lambda workspace_id: published.append(workspace_id),
    )
    base = f"/api/workspaces/{created_workspace}/multi-agentic-systems"
    payload = {
        "name": "Onboarded groups",
        "agents": [{"agent_id": "a"}, {"agent_id": "b"}],
        "agent_policy_groups": [
            {"name": "Team", "members": ["a", "b"]},
            {"name": "Empty", "members": []},
        ],
    }
    mas_id = expect(client.post(base, json=payload), 201)["id"]
    assert published == [created_workspace]
    path = f"{base}/{mas_id}"
    groups = expect(client.get(path + "/agent-policy-groups"))
    assert groups["total"] == 2
    team = next(row for row in groups["groups"] if row["name"] == "Team")
    assert team["members"] == ["a", "b"] and team["created_by"] == USER["id"]
    assert expect(client.get(path + "/policy-assignments"))["total"] == 0
    before = expect(client.get(path))
    assert "agent_policy_groups" not in before and "policy_context" not in before
    expect(client.put(path, json={"agent_policy_groups": []}), 422)
    expect(client.put(path, json={"agents": [{"agent_id": "a"}]}), 422)
    assert expect(client.get(path)) == before
    policy = expect(client.post("/api/policies", json=definition(), params={"workspace_id": created_workspace}), 201)
    selected = {
        "policy_id": policy["id"],
        "protocol": "a2a",
        "effect": "deny",
        "source": {"type": "group", "group_id": team["id"]},
        "destination": {"type": "any"},
    }
    assert expect(client.post(path + "/policy-assignments", json=selected), 201)["source"]["group_id"] == team["id"]
    assert published == [created_workspace]


@pytest.mark.parametrize(
    "groups",
    [
        None,
        [{"name": "A"}, {"name": "A"}],
        [{"name": "A", "members": ["a", "a"]}],
        [{"name": "A", "id": str(uuid4())}],
        [{"name": "A"}, {"name": "Missing", "members": ["not-in-this-mas"]}],
        [{"name": "\ud800"}],
        [{"name": str(i)} for i in range(129)],
    ],
)
def test_invalid_onboarding_groups_leave_no_partial_mas(client, created_workspace, monkeypatch, groups):
    from server.services.cognition_fabric_node import cognition_fabric_node_service

    base = f"/api/workspaces/{created_workspace}/multi-agentic-systems"
    before = expect(client.get(base))
    published = []
    monkeypatch.setattr(
        cognition_fabric_node_service, "update_config_for_workspace", lambda *args: published.append(args)
    )
    payload = {"name": "Rejected grouped MAS", "agents": [{"agent_id": "a"}], "agent_policy_groups": groups}
    # ensure_ascii keeps the malformed Unicode case representable on the wire.
    response = client.post(
        base, content=json.dumps(payload, ensure_ascii=True), headers={"Content-Type": "application/json"}
    )
    expect(response, 422)
    assert expect(client.get(base)) == before
    assert published == []
    with RelationalDB().get_session() as session:
        assert session.query(AgentPolicyGroup).count() == 0
        assert session.query(AgentPolicyGroupMember).count() == 0


def test_onboarding_cannot_bypass_group_workspace_ownership(client, created_workspace):
    base = f"/api/workspaces/{created_workspace}/multi-agentic-systems"
    before = expect(client.get(base))
    try:
        app.dependency_overrides[get_auth_user] = lambda: {"id": str(uuid4()), "role": "admin"}
        expect(client.post(base, json={"name": "Not owner", "agent_policy_groups": [{"name": "Empty"}]}), 404)
    finally:
        app.dependency_overrides.pop(get_auth_user, None)
    assert expect(client.get(base)) == before


def test_onboarding_requires_group_create_permission(client, created_workspace, monkeypatch):
    base = f"/api/workspaces/{created_workspace}/multi-agentic-systems"
    before = expect(client.get(base))
    original = authz_service.require_permission

    def permission(user, action, resource, detail=None):
        if action == "create" and resource == "agent_policy_group":
            raise HTTPException(403, "Group creation denied")
        return original(user, action, resource, detail)

    monkeypatch.setattr(authz_service, "require_permission", permission)
    from server.schemas.multi_agentic_system import MultiAgenticSystemRequest

    service_create = mas_module.multi_agentic_system_service.create
    service_calls, mutations = [], []

    def create(*args, **kwargs):
        service_calls.append(True)
        return service_create(*args, **kwargs)

    def observe(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().split()[0].upper() in {"INSERT", "UPDATE", "DELETE"}:
            mutations.append(statement)

    monkeypatch.setattr(mas_module.multi_agentic_system_service, "create", create)
    with RelationalDB().get_session() as session:
        engine = session.get_bind()
    payload = {"name": "No group permission", "agents": [{"agent_id": "a"}], "agent_policy_groups": [{"name": "Empty"}]}
    event.listen(engine, "before_cursor_execute", observe)
    try:
        expect(client.post(base, json=payload), 403)
        assert service_calls == []  # Endpoint rejects before entering creation.
        for caller in [USER, None]:
            with pytest.raises(HTTPException) as error:
                service_create(created_workspace, MultiAgenticSystemRequest(**payload), USER["id"], group_user=caller)
            assert error.value.status_code == 403
        assert mutations == []  # Direct service callers also fail before writes.
    finally:
        event.remove(engine, "before_cursor_execute", observe)
    assert expect(client.get(base)) == before


def test_workspace_policy_visibility_globals_and_write_boundaries(client, setup):
    cfn_id = expect(client.get(f"/api/workspaces/{setup['ws']}"))["cfn_id"]
    other_ws = expect(client.post("/api/workspaces/create", json={"name": "Other policies", "cfn_id": cfn_id}), 201)[
        "id"
    ]
    local = {"workspace_id": setup["ws"]}
    other = {"workspace_id": other_ws}
    own_id = setup["policy"]["id"]
    other_policy = expect(client.post("/api/policies", params=other, json=definition(name="Other")), 201)
    global_id = str(uuid4())
    with RelationalDB().get_session() as session:
        session.add(
            Policy(
                id=global_id,
                workspace_id=None,
                readonly=True,
                created_by=USER["id"],
                updated_by=USER["id"],
                **definition(name="Global"),
            )
        )
        session.commit()
    assert setup["policy"]["workspace_id"] == setup["ws"]
    assert {p["id"] for p in expect(client.get("/api/policies", params=local))["policies"]} == {own_id, global_id}
    assert {p["id"] for p in expect(client.get("/api/policies", params=other))["policies"]} == {
        other_policy["id"],
        global_id,
    }
    assert {p["id"] for p in expect(client.get("/api/policies"))["policies"]} == {global_id}
    assert expect(client.get(f"/api/policies/{global_id}"))["workspace_id"] is None
    expect(client.get(f"/api/policies/{own_id}"), 404)
    expect(client.get(f"/api/policies/{own_id}", params=other), 404)
    expect(client.put(f"/api/policies/{own_id}", params=other, json=definition()), 404)
    expect(client.delete(f"/api/policies/{own_id}", params=other), 404)
    expect(client.post("/api/policies", json=definition()), 422)
    expect(client.put(f"/api/policies/{own_id}", json=definition()), 422)
    expect(client.delete(f"/api/policies/{own_id}"), 422)
    expect(client.post("/api/policies", params=local, json=definition(workspace_id=None)), 422)
    expect(client.put(f"/api/policies/{own_id}", params=local, json=definition(workspace_id=other_ws)), 422)
    assert assign(client, setup, policy_id=global_id)["policy_id"] == global_id
    expect(client.put(f"/api/policies/{global_id}", params=local, json=definition()), 409)
    # Global scope and readonly are independent: user APIs never edit global rows.
    with RelationalDB().get_session() as session:
        session.query(Policy).filter_by(id=global_id).one().readonly = False
        session.commit()
    expect(client.put(f"/api/policies/{global_id}", params=other, json=definition()), 409)
    expect(client.delete(f"/api/policies/{global_id}", params=other), 409)
    other_mas = expect(client.post(f"/api/workspaces/{other_ws}/multi-agentic-systems", json={"name": "Other"}), 201)[
        "id"
    ]
    other_setup = {
        **setup,
        "ws": other_ws,
        "mas": other_mas,
        "path": f"/api/workspaces/{other_ws}/multi-agentic-systems/{other_mas}",
    }
    expect(client.post(other_setup["path"] + "/policy-assignments", json=assignment(other_setup)), 422)
    assert assign(client, other_setup, policy_id=global_id)["policy_id"] == global_id
    try:
        app.dependency_overrides[get_auth_user] = lambda: {"id": str(uuid4()), "role": "admin"}
        expect(client.get("/api/policies", params=local), 404)
        expect(client.get(f"/api/policies/{own_id}", params=local), 404)
        expect(client.post("/api/policies", params=local, json=definition()), 404)
        expect(client.put(f"/api/policies/{own_id}", params=local, json=definition()), 404)
        expect(client.delete(f"/api/policies/{own_id}", params=local), 404)
    finally:
        app.dependency_overrides.pop(get_auth_user, None)


def test_workspace_deletion_requires_removing_its_policies(client, created_workspace):
    cfn_id = expect(client.get(f"/api/workspaces/{created_workspace}"))["cfn_id"]
    workspace = expect(client.post("/api/workspaces/create", json={"name": "Policy ownership", "cfn_id": cfn_id}), 201)[
        "id"
    ]
    params = {"workspace_id": workspace}
    row = expect(client.post("/api/policies", params=params, json=definition()), 201)
    response = client.delete(f"/api/workspaces/{workspace}")
    assert response.status_code == 409 and "policies" in response.json()["detail"]
    expect(client.delete(f"/api/policies/{row['id']}", params=params), 204)
    response = client.delete(f"/api/workspaces/{workspace}")
    assert response.status_code == 204, response.text


def test_policy_context_rejects_cross_workspace_reference_corruption(client, setup):
    assign(client, setup)
    context = expect(client.get(setup["path"], params={"include_policy_context": "true"}))["policy_context"]
    assert context["policies"][0]["workspace_id"] == setup["ws"]
    cfn_id = expect(client.get(f"/api/workspaces/{setup['ws']}"))["cfn_id"]
    other_ws = expect(client.post("/api/workspaces/create", json={"name": "Corruption check", "cfn_id": cfn_id}), 201)[
        "id"
    ]
    with RelationalDB().get_session() as session:
        session.query(Policy).filter_by(id=setup["policy"]["id"]).one().workspace_id = other_ws
        session.commit()
    expect(client.get(setup["path"], params={"include_policy_context": "true"}), 500)
