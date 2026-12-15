# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

"""Transactional policy configuration. This module does not evaluate messages."""

from contextlib import contextmanager

from fastapi import HTTPException
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError

from server.database.relational_db.db import RelationalDB
from server.database.relational_db.models.agent import Agent
from server.database.relational_db.models.mcp_server import MCPServer
from server.database.relational_db.models.multi_agentic_system import MultiAgenticSystem
from server.database.relational_db.models.policy import (
    AgentPolicyGroup,
    AgentPolicyGroupMember,
    Policy,
    PolicyAssignment,
)
from server.database.relational_db.models.workspace import Workspace
from server.schemas.policy import (
    AgentPolicyGroupList,
    AgentPolicyGroupRead,
    MAX_ASSIGNMENTS,
    MAX_CONTEXT_BYTES,
    MAX_GROUPS,
    PolicyContextRead,
    PolicyAssignmentList,
    PolicyAssignmentRead,
    PolicyList,
    PolicyRead,
)
from server.services.mas_metadata import lock_mas
from server.utils import generate_uuid
from server.utils.timestamps import utc_now


def invalid(message):
    raise HTTPException(422, {"code": "invalid_policy_scope", "message": message})


@contextmanager
def transaction(write=False):
    session = RelationalDB().get_session()
    try:
        if not write:
            session.connection(execution_options={"isolation_level": "REPEATABLE READ", "postgresql_readonly": True})
        yield session
        if write:
            session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(409, {"code": "policy_conflict", "message": "Conflicting policy configuration"}) from None
    finally:
        # Also rolls back HTTP validation failures and unfinished read transactions.
        session.close()


def scoped_workspace(session, workspace_id, user, write=False):
    workspace = session.query(Workspace).filter(Workspace.id == workspace_id, Workspace.deleted_at.is_(None))
    if user["role"] != "super_admin":
        workspace = workspace.filter(Workspace.created_by == user["id"])
    if write:
        # Protect against workspace deletion without blocking MAS foreign-key inserts.
        workspace = workspace.with_for_update(read=True, key_share=True)
    row = workspace.first()
    if not row:
        raise HTTPException(404, "Workspace not found")
    return row


def visible_policy_scope(workspace_id):
    if workspace_id is None:
        return Policy.workspace_id.is_(None)
    return or_(Policy.workspace_id.is_(None), Policy.workspace_id == workspace_id)


def scoped_mas(session, workspace_id, mas_id, user, write=False):
    scoped_workspace(session, workspace_id, user)
    if write:
        return lock_mas(session, mas_id, workspace_id)
    row = (
        session.query(MultiAgenticSystem)
        .filter(
            MultiAgenticSystem.id == mas_id,
            MultiAgenticSystem.workspace_id == workspace_id,
            MultiAgenticSystem.deleted_at.is_(None),
        )
        .first()
    )
    if not row:
        raise HTTPException(404, "Multi-agentic system not found")
    return row


def metadata(user_id):
    now = utc_now()
    return {"id": generate_uuid(), "created_at": now, "updated_at": now, "created_by": user_id, "updated_by": user_id}


def touch(row, user_id):
    row.updated_at = utc_now()
    row.updated_by = user_id


def policy_read(row):
    return PolicyRead(**{key: getattr(row, key) for key in PolicyRead.model_fields})


def policy_row(session, policy_id, workspace_id=None, lock=False, shared=False):
    query = session.query(Policy).filter(
        Policy.id == str(policy_id), Policy.deleted_at.is_(None), visible_policy_scope(workspace_id)
    )
    if lock:
        query = query.with_for_update(read=shared).populate_existing()
    row = query.first()
    if not row:
        raise HTTPException(404, "Policy not found")
    return row


def owned_row(session, model, mas_id, row_id):
    row = session.query(model).filter(model.mas_id == mas_id, model.id == str(row_id)).first()
    if not row:
        raise HTTPException(404, "Policy configuration not found in this MAS")
    return row


def group_read(session, row):
    members = (
        session.query(Agent.agent_id)
        .join(
            AgentPolicyGroupMember,
            Agent.cf_agent_id == AgentPolicyGroupMember.cf_agent_id,
        )
        .filter(AgentPolicyGroupMember.group_id == row.id)
        .order_by(Agent.agent_id)
        .all()
    )
    fields = {key: getattr(row, key) for key in AgentPolicyGroupRead.model_fields if key != "members"}
    return AgentPolicyGroupRead(**fields, members=[item[0] for item in members])


def assignment_parents(session, rows):
    parent_ids = {row.exception_to_assignment_id for row in rows if row.exception_to_assignment_id}
    if not parent_ids:
        return {}
    return {row.id: row for row in session.query(PolicyAssignment).filter(PolicyAssignment.id.in_(parent_ids))}


def assignment_read(row, parents):

    def selector(prefix):
        kind = getattr(row, f"{prefix}_type")
        result = {"type": kind}
        if kind == "agent":
            result["cf_agent_id"] = getattr(row, f"{prefix}_agent_id")
        elif kind == "group":
            result["group_id"] = getattr(row, f"{prefix}_group_id")
        elif kind == "mcp_server":
            result["mcp_server_id"] = row.destination_mcp_server_id
        return result

    effect = row.effect
    if row.exception_to_assignment_id:
        parent = parents.get(row.exception_to_assignment_id)
        if (
            effect is not None
            or not parent
            or parent.mas_id != row.mas_id
            or parent.id == row.id
            or parent.exception_to_assignment_id
            or parent.effect not in {"allow", "deny"}
        ):
            raise HTTPException(500, "Invalid policy assignment decision")
        effect = "deny" if parent.effect == "allow" else "allow"
    if effect not in {"allow", "deny"}:
        raise HTTPException(500, "Invalid policy assignment decision")
    fields = {
        key: getattr(row, key)
        for key in PolicyAssignmentRead.model_fields
        if key not in {"source", "destination", "effect"}
    }
    fields["effect"] = effect
    return PolicyAssignmentRead(**fields, source=selector("source"), destination=selector("destination"))


def validate_policy_scopes(session, mas_id):
    """Revalidate all exception relationships after any MAS configuration mutation."""
    rows = {r.id: r for r in session.query(PolicyAssignment).filter(PolicyAssignment.mas_id == mas_id)}
    members = {}
    for member in session.query(AgentPolicyGroupMember).filter(AgentPolicyGroupMember.mas_id == mas_id):
        members.setdefault(member.group_id, set()).add(member.cf_agent_id)

    def contains(parent, child, prefix):
        parent_kind = getattr(parent, f"{prefix}_type")
        child_kind = getattr(child, f"{prefix}_type")
        if parent_kind == "any":
            return True
        if child_kind == "any":
            return False

        def ids(row, kind):
            if kind == "group":
                return members.get(getattr(row, f"{prefix}_group_id"), set())
            field = "mcp_server_id" if kind == "mcp_server" else "agent_id"
            return {getattr(row, f"{prefix}_{field}")}

        return ids(child, child_kind) <= ids(parent, parent_kind)

    for row in rows.values():
        if not row.exception_to_assignment_id:
            continue
        parent = rows.get(row.exception_to_assignment_id)
        if not parent or parent is row or parent.exception_to_assignment_id:
            invalid("Exceptions require a root assignment in the same MAS; only one exception level is supported")
        if row.protocol != parent.protocol or (parent.coverage != "any" and row.coverage != parent.coverage):
            invalid("Exception protocol and coverage must be contained in the parent scope")
        if not all(contains(parent, row, prefix) for prefix in ("source", "destination")):
            invalid("Exception endpoints must be contained in the parent scope")


def guard_inventory_removal(session, mas_id, agent_ids=None, mcp_names=None):
    """Run before destructive inventory synchronization or its intermediate flushes."""
    removed_agents = {}
    removed_servers = set()
    if agent_ids is not None:
        removed_agents = {
            a.cf_agent_id: a.agent_id
            for a in session.query(Agent).filter(Agent.mas_id == mas_id)
            if a.agent_id not in agent_ids
        }
    if mcp_names is not None:
        removed_servers = {
            s.id for s in session.query(MCPServer).filter(MCPServer.mas_id == mas_id) if s.name not in mcp_names
        }
    if not removed_agents and not removed_servers:
        return
    references = []
    if removed_agents:
        for member in session.query(AgentPolicyGroupMember).filter(
            AgentPolicyGroupMember.mas_id == mas_id,
            AgentPolicyGroupMember.cf_agent_id.in_(removed_agents),
        ):
            references.append(
                {
                    "kind": "policy_group_member",
                    "group_id": member.group_id,
                    "agent_id": removed_agents[member.cf_agent_id],
                }
            )
    for assignment in session.query(PolicyAssignment).filter(PolicyAssignment.mas_id == mas_id):
        for prefix in ("source", "destination"):
            agent = getattr(assignment, f"{prefix}_agent_id")
            if agent in removed_agents:
                references.append(
                    {
                        "kind": "policy_assignment",
                        "assignment_id": assignment.id,
                        "path": prefix,
                        "agent_id": removed_agents[agent],
                    }
                )
        if assignment.destination_mcp_server_id in removed_servers:
            references.append(
                {
                    "kind": "policy_assignment",
                    "assignment_id": assignment.id,
                    "path": "destination",
                    "mcp_server_id": assignment.destination_mcp_server_id,
                }
            )
    if references:
        raise HTTPException(
            422,
            {
                "code": "dangling_references",
                "message": "Remove or update the policy group/assignment references through their APIs first, "
                "then retry the inventory change. These references cannot be edited in the MAS payload.",
                "references": references,
            },
        )


def delete_mas_policy_configuration(session, mas_id):
    """Remove MAS-owned dependencies before its agents; policy definitions survive."""
    session.query(PolicyAssignment).filter(
        PolicyAssignment.mas_id == mas_id,
        PolicyAssignment.exception_to_assignment_id.is_not(None),
    ).delete(synchronize_session=False)
    session.query(PolicyAssignment).filter(PolicyAssignment.mas_id == mas_id).delete(synchronize_session=False)
    session.query(AgentPolicyGroupMember).filter(AgentPolicyGroupMember.mas_id == mas_id).delete(
        synchronize_session=False
    )
    session.query(AgentPolicyGroup).filter(AgentPolicyGroup.mas_id == mas_id).delete(synchronize_session=False)


def save_group_in_session(session, mas_id, data, user_id, group_id=None):
    """Write using the caller-owned transaction, after permission and ownership checks."""
    agents = {a.agent_id: a for a in session.query(Agent).filter(Agent.mas_id == mas_id)}
    if set(data.members) - agents.keys():
        invalid("Every group member must be a registered agent in this MAS")
    if group_id is None:
        if session.query(AgentPolicyGroup).filter(AgentPolicyGroup.mas_id == mas_id).count() >= MAX_GROUPS:
            invalid(f"A MAS supports at most {MAX_GROUPS} policy groups")
        row = AgentPolicyGroup(**metadata(user_id), mas_id=mas_id)
        session.add(row)
    else:
        row = owned_row(session, AgentPolicyGroup, mas_id, group_id)
        touch(row, user_id)
        session.query(AgentPolicyGroupMember).filter(AgentPolicyGroupMember.group_id == row.id).delete()
    row.name, row.description = data.name, data.description
    session.flush()
    session.add_all(
        [
            AgentPolicyGroupMember(mas_id=mas_id, group_id=row.id, cf_agent_id=agents[a].cf_agent_id)
            for a in data.members
        ]
    )
    session.flush()
    validate_policy_scopes(session, mas_id)
    validate_context_capacity(session, mas_id)
    return group_read(session, row)


class PolicyService:
    def list_policies(self, limit, offset, workspace_id=None, user=None):
        with transaction() as session:
            if workspace_id is not None:
                scoped_workspace(session, workspace_id, user)
            query = session.query(Policy).filter(Policy.deleted_at.is_(None), visible_policy_scope(workspace_id))
            return PolicyList(
                total=query.count(),
                policies=[policy_read(r) for r in query.order_by(Policy.id).offset(offset).limit(limit)],
            )

    def get_policy(self, policy_id, workspace_id=None, user=None):
        with transaction() as session:
            if workspace_id is not None:
                scoped_workspace(session, workspace_id, user)
            return policy_read(policy_row(session, policy_id, workspace_id))

    def save_policy(self, data, user, workspace_id, policy_id=None):
        with transaction(write=True) as session:
            scoped_workspace(session, workspace_id, user, write=True)
            if policy_id is None:
                row = Policy(**metadata(user["id"]), **data.model_dump(), readonly=False, workspace_id=workspace_id)
                session.add(row)
            else:
                row = policy_row(session, policy_id, workspace_id, lock=True)
                if row.readonly or row.workspace_id is None:
                    raise HTTPException(409, {"code": "readonly_policy", "message": "This policy is read-only"})
                for key, value in data.model_dump().items():
                    setattr(row, key, value)
                touch(row, user["id"])
            try:
                result = policy_read(row)
            except ValueError:
                raise HTTPException(422, "Complete policy representation exceeds supported JSON limits") from None
            session.flush()
            return result

    def delete_policy(self, policy_id, user, workspace_id):
        with transaction(write=True) as session:
            scoped_workspace(session, workspace_id, user, write=True)
            row = policy_row(session, policy_id, workspace_id, lock=True)
            if row.readonly or row.workspace_id is None:
                raise HTTPException(409, {"code": "readonly_policy", "message": "This policy is read-only"})
            if session.query(PolicyAssignment.id).filter(PolicyAssignment.policy_id == row.id).first():
                raise HTTPException(409, {"code": "policy_in_use", "message": "Remove policy assignments first"})
            row.deleted_at = utc_now()

    def list_owned(self, workspace_id, mas_id, user, resource, limit, offset):
        model, wrapper, field = (
            (AgentPolicyGroup, AgentPolicyGroupList, "groups")
            if resource == "groups"
            else (PolicyAssignment, PolicyAssignmentList, "assignments")
        )
        with transaction() as session:
            scoped_mas(session, workspace_id, mas_id, user)
            query = session.query(model).filter(model.mas_id == mas_id)
            total = query.count()
            rows = query.order_by(model.id).offset(offset).limit(limit).all()
            if resource == "groups":
                items = [group_read(session, row) for row in rows]
            else:
                parents = assignment_parents(session, rows)
                items = [assignment_read(row, parents) for row in rows]
            return wrapper(total=total, **{field: items})

    def get_owned(self, workspace_id, mas_id, row_id, user, resource):
        model = AgentPolicyGroup if resource == "groups" else PolicyAssignment
        with transaction() as session:
            scoped_mas(session, workspace_id, mas_id, user)
            row = owned_row(session, model, mas_id, row_id)
            if resource == "groups":
                return group_read(session, row)
            return assignment_read(row, assignment_parents(session, [row]))

    def save_group(self, workspace_id, mas_id, data, user, group_id=None):
        with transaction(write=True) as session:
            scoped_mas(session, workspace_id, mas_id, user, write=True)
            return save_group_in_session(session, mas_id, data, user["id"], group_id)

    def _selector(self, session, mas_id, prefix, selector):
        result = {f"{prefix}_type": selector.type, f"{prefix}_agent_id": None, f"{prefix}_group_id": None}
        if prefix == "destination":
            result["destination_mcp_server_id"] = None
        if selector.type == "agent":
            agent = (
                session.query(Agent)
                .filter(Agent.mas_id == mas_id, Agent.cf_agent_id == str(selector.cf_agent_id))
                .first()
            )
            if not agent:
                invalid("Selected agent is not registered in this MAS")
            result[f"{prefix}_agent_id"] = agent.cf_agent_id
        elif selector.type == "group":
            group = (
                session.query(AgentPolicyGroup)
                .filter(
                    AgentPolicyGroup.mas_id == mas_id,
                    AgentPolicyGroup.id == str(selector.group_id),
                )
                .first()
            )
            if not group:
                invalid("Selected group is not defined in this MAS")
            result[f"{prefix}_group_id"] = group.id
        elif selector.type == "mcp_server":
            server = (
                session.query(MCPServer)
                .filter(MCPServer.mas_id == mas_id, MCPServer.id == str(selector.mcp_server_id))
                .first()
            )
            if not server:
                invalid("Selected MCP server is not registered in this MAS")
            result["destination_mcp_server_id"] = server.id
        return result

    def save_assignment(self, workspace_id, mas_id, data, user, assignment_id=None):
        with transaction(write=True) as session:
            scoped_mas(session, workspace_id, mas_id, user, write=True)
            row = owned_row(session, PolicyAssignment, mas_id, assignment_id) if assignment_id else None
            # FOR SHARE, not FOR KEY SHARE: a non-key soft-delete must conflict.
            policy_ids = {str(data.policy_id)} | ({row.policy_id} if row else set())
            for policy_id in sorted(policy_ids):
                if (
                    not session.query(Policy)
                    .filter(Policy.id == policy_id, Policy.deleted_at.is_(None), visible_policy_scope(workspace_id))
                    .with_for_update(read=True)
                    .populate_existing()
                    .first()
                ):
                    invalid("Selected policy is not available in this workspace")
            values = {
                "policy_id": str(data.policy_id),
                "effect": data.effect if data.exception_to_assignment_id is None else None,
                "protocol": data.protocol,
                "coverage": data.coverage,
                "enabled": data.enabled,
                "exception_to_assignment_id": (
                    str(data.exception_to_assignment_id) if data.exception_to_assignment_id else None
                ),
            }
            for prefix in ("source", "destination"):
                values.update(self._selector(session, mas_id, prefix, getattr(data, prefix)))
            if values["exception_to_assignment_id"]:
                parent = (
                    session.query(PolicyAssignment)
                    .filter(
                        PolicyAssignment.mas_id == mas_id,
                        PolicyAssignment.id == values["exception_to_assignment_id"],
                    )
                    .first()
                )
                if not parent or parent.exception_to_assignment_id or (row and parent.id == row.id):
                    invalid("Exceptions require a different root assignment in the same MAS")
                if parent.effect not in {"allow", "deny"}:
                    raise HTTPException(500, "Invalid policy assignment decision")
                if data.effect is not None and data.effect == parent.effect:
                    invalid("An exception must have the opposite effect of its parent")
            if row is None:
                if session.query(PolicyAssignment).filter(PolicyAssignment.mas_id == mas_id).count() >= MAX_ASSIGNMENTS:
                    invalid(f"A MAS supports at most {MAX_ASSIGNMENTS} policy assignments, including exceptions")
                row = PolicyAssignment(**metadata(user["id"]), mas_id=mas_id, **values)
                session.add(row)
            else:
                for key, value in values.items():
                    setattr(row, key, value)
                touch(row, user["id"])
            session.flush()
            validate_policy_scopes(session, mas_id)
            validate_context_capacity(session, mas_id)
            return assignment_read(row, assignment_parents(session, [row]))

    def delete_owned(self, workspace_id, mas_id, row_id, user, resource):
        with transaction(write=True) as session:
            scoped_mas(session, workspace_id, mas_id, user, write=True)
            model = AgentPolicyGroup if resource == "groups" else PolicyAssignment
            row = owned_row(session, model, mas_id, row_id)
            query = session.query(PolicyAssignment.id).filter(PolicyAssignment.mas_id == mas_id)
            if resource == "groups":
                used = query.filter(
                    or_(PolicyAssignment.source_group_id == row.id, PolicyAssignment.destination_group_id == row.id)
                ).first()
            else:
                used = query.filter(PolicyAssignment.exception_to_assignment_id == row.id).first()
            if used:
                raise HTTPException(
                    409, {"code": "policy_configuration_in_use", "message": "Remove dependent assignments first"}
                )
            if resource == "groups":
                session.query(AgentPolicyGroupMember).filter(AgentPolicyGroupMember.group_id == row.id).delete()
            session.delete(row)


policy_service = PolicyService()


def validate_context_capacity(session, mas_id):
    """Called under the MAS write lock; a failure rolls back the entire write.

    Reserve definition capacity instead of locking policies from group writes
    or locking every referencing MAS from a policy edit. All valid definition
    edits fit this reservation, including edits concurrent with scope writes.
    """
    if enforcement_context(session, mas_id).encoded_size(reserve_policy_capacity=True) > MAX_CONTEXT_BYTES:
        invalid("Policy configuration exceeds the supported enforcement context size")


def enforcement_context(session, mas_id):
    """Use the caller's MAS read transaction; never lock or open another session."""
    workspace_id = (
        session.query(MultiAgenticSystem.workspace_id)
        .filter(MultiAgenticSystem.id == mas_id, MultiAgenticSystem.deleted_at.is_(None))
        .scalar()
    )
    if workspace_id is None:
        raise HTTPException(404, "MAS not found")
    assignments = (
        session.query(PolicyAssignment).filter(PolicyAssignment.mas_id == mas_id).order_by(PolicyAssignment.id).all()
    )
    policy_ids = {row.policy_id for row in assignments}
    policies = (
        session.query(Policy)
        .filter(Policy.id.in_(policy_ids), Policy.deleted_at.is_(None), visible_policy_scope(workspace_id))
        .order_by(Policy.id)
        .all()
    )
    group_ids = {
        group_id
        for row in assignments
        for group_id in (row.source_group_id, row.destination_group_id)
        if group_id is not None
    }
    groups = (
        session.query(AgentPolicyGroup)
        .filter(AgentPolicyGroup.mas_id == mas_id, AgentPolicyGroup.id.in_(group_ids))
        .order_by(AgentPolicyGroup.id)
        .all()
    )
    if {row.id for row in policies} != policy_ids or {row.id for row in groups} != group_ids:
        raise HTTPException(500, "Invalid policy context references")
    members = {row.id: [] for row in groups}
    member_rows = (
        session.query(AgentPolicyGroupMember.group_id, Agent.agent_id)
        .join(Agent, Agent.cf_agent_id == AgentPolicyGroupMember.cf_agent_id)
        .filter(
            AgentPolicyGroupMember.mas_id == mas_id,
            Agent.mas_id == mas_id,
            AgentPolicyGroupMember.group_id.in_(group_ids),
        )
        .order_by(AgentPolicyGroupMember.group_id, Agent.agent_id)
        .all()
    )
    for group_id, agent_id in member_rows:
        members[group_id].append(agent_id)
    assignment_map = {row.id: row for row in assignments}
    return PolicyContextRead(
        mas_id=mas_id,
        policies=[policy_read(row) for row in policies],
        groups=[
            AgentPolicyGroupRead(
                **{key: getattr(row, key) for key in AgentPolicyGroupRead.model_fields if key != "members"},
                members=members[row.id],
            )
            for row in groups
        ],
        assignments=[assignment_read(row, assignment_map) for row in assignments],
    )
