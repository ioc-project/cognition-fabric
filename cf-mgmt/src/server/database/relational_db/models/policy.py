# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

"""Workspace policy definitions, global defaults and MAS-owned application scopes."""

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

from server.database.relational_db.models import Base
from server.utils import generate_uuid


class Policy(Base):
    __tablename__ = "policy"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    workspace_id = Column(String(36), ForeignKey("workspace.id", ondelete="RESTRICT"), nullable=True)
    schema_version = Column(String(16), nullable=False, default="1")
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=False)
    readonly = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    extensions = Column(JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb"))
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP"))
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP"))
    created_by = Column(String(255), nullable=False)
    updated_by = Column(String(255), nullable=False)
    deleted_at = Column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint("schema_version = '1'", name="ck_policy_schema_version"),
        Index("idx_policy_deleted_at", "deleted_at"),
        Index("idx_policy_workspace", "workspace_id"),
    )


class AgentPolicyGroup(Base):
    __tablename__ = "agent_policy_group"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    mas_id = Column(String(36), ForeignKey("multi_agentic_system.id", ondelete="CASCADE"), nullable=False)
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=False, default="")
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP"))
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP"))
    created_by = Column(String(255), nullable=False)
    updated_by = Column(String(255), nullable=False)

    __table_args__ = (
        UniqueConstraint("mas_id", "id", name="uq_policy_group_mas_id"),
        UniqueConstraint("mas_id", "name", name="uq_policy_group_mas_name"),
    )


class AgentPolicyGroupMember(Base):
    __tablename__ = "agent_policy_group_member"

    mas_id = Column(String(36), nullable=False)
    group_id = Column(String(36), primary_key=True)
    cf_agent_id = Column(UUID(as_uuid=False), primary_key=True)

    __table_args__ = (
        ForeignKeyConstraint(
            ["mas_id", "group_id"],
            ["agent_policy_group.mas_id", "agent_policy_group.id"],
            ondelete="CASCADE",
            name="fk_policy_member_group",
        ),
        ForeignKeyConstraint(
            ["mas_id", "cf_agent_id"],
            ["agent.mas_id", "agent.cf_agent_id"],
            name="fk_policy_member_agent",
        ),
        Index("idx_policy_member_agent", "mas_id", "cf_agent_id"),
    )


def selector_check(prefix, destination=False):
    """Exactly one relational reference for the selected endpoint kind."""
    columns = [f"{prefix}_agent_id", f"{prefix}_group_id"]
    kinds = ["agent", "group"]
    if destination:
        columns.append(f"{prefix}_mcp_server_id")
        kinds.append("mcp_server")
    alternatives = [f"({prefix}_type = 'any' AND " + " AND ".join(f"{c} IS NULL" for c in columns) + ")"]
    for kind, selected in zip(kinds, columns):
        tests = [f"{c} IS {'NOT ' if c == selected else ''}NULL" for c in columns]
        alternatives.append(f"({prefix}_type = '{kind}' AND " + " AND ".join(tests) + ")")
    return " OR ".join(alternatives)


class PolicyAssignment(Base):
    __tablename__ = "policy_assignment"

    id = Column(String(36), primary_key=True, default=generate_uuid)
    mas_id = Column(String(36), ForeignKey("multi_agentic_system.id", ondelete="CASCADE"), nullable=False)
    policy_id = Column(String(36), ForeignKey("policy.id"), nullable=False)
    effect = Column(String(8), nullable=True)
    protocol = Column(String(8), nullable=False)
    coverage = Column(String(8), nullable=False, default="any", server_default="any")
    enabled = Column(Boolean, nullable=False, default=True, server_default=text("true"))
    exception_to_assignment_id = Column(String(36))
    source_type = Column(String(16), nullable=False)
    source_agent_id = Column(UUID(as_uuid=False))
    source_group_id = Column(String(36))
    destination_type = Column(String(16), nullable=False)
    destination_agent_id = Column(UUID(as_uuid=False))
    destination_group_id = Column(String(36))
    destination_mcp_server_id = Column(String(255))
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP"))
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP"))
    created_by = Column(String(255), nullable=False)
    updated_by = Column(String(255), nullable=False)

    __table_args__ = (
        UniqueConstraint("mas_id", "id", name="uq_policy_assignment_mas_id"),
        ForeignKeyConstraint(
            ["mas_id", "exception_to_assignment_id"],
            ["policy_assignment.mas_id", "policy_assignment.id"],
            name="fk_policy_assignment_parent",
        ),
        ForeignKeyConstraint(
            ["mas_id", "source_agent_id"],
            ["agent.mas_id", "agent.cf_agent_id"],
            name="fk_policy_source_agent",
        ),
        ForeignKeyConstraint(
            ["mas_id", "destination_agent_id"],
            ["agent.mas_id", "agent.cf_agent_id"],
            name="fk_policy_dest_agent",
        ),
        ForeignKeyConstraint(
            ["mas_id", "source_group_id"],
            ["agent_policy_group.mas_id", "agent_policy_group.id"],
            name="fk_policy_source_group",
        ),
        ForeignKeyConstraint(
            ["mas_id", "destination_group_id"],
            ["agent_policy_group.mas_id", "agent_policy_group.id"],
            name="fk_policy_dest_group",
        ),
        ForeignKeyConstraint(
            ["mas_id", "destination_mcp_server_id"],
            ["mcp_server.mas_id", "mcp_server.id"],
            name="fk_policy_dest_mcp",
        ),
        CheckConstraint("effect IN ('allow', 'deny')", name="ck_policy_assignment_effect"),
        CheckConstraint(
            "(exception_to_assignment_id IS NULL) = (effect IS NOT NULL)",
            name="ck_policy_assignment_effect_owner",
        ),
        CheckConstraint("protocol IN ('a2a', 'mcp')", name="ck_policy_assignment_protocol"),
        CheckConstraint("coverage IN ('any', 'request', 'response')", name="ck_policy_assignment_coverage"),
        CheckConstraint(selector_check("source"), name="ck_policy_assignment_source"),
        CheckConstraint(selector_check("destination", True), name="ck_policy_assignment_destination"),
        CheckConstraint(
            "(protocol = 'a2a' AND destination_type IN ('any', 'agent', 'group')) OR "
            "(protocol = 'mcp' AND destination_type IN ('any', 'mcp_server'))",
            name="ck_policy_assignment_destination_protocol",
        ),
        CheckConstraint("id <> exception_to_assignment_id", name="ck_policy_assignment_not_self"),
        Index("idx_policy_assignment_policy", "policy_id"),
        Index("idx_policy_assignment_parent", "mas_id", "exception_to_assignment_id"),
        Index("idx_policy_assignment_source_group", "mas_id", "source_group_id"),
        Index("idx_policy_assignment_dest_group", "mas_id", "destination_group_id"),
        Index("idx_policy_assignment_source_agent", "mas_id", "source_agent_id"),
        Index("idx_policy_assignment_dest_agent", "mas_id", "destination_agent_id"),
        Index("idx_policy_assignment_dest_mcp", "mas_id", "destination_mcp_server_id"),
    )
