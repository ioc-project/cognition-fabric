# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

"""Workspace policies, global defaults and MAS-owned application scopes."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "policy_management_0012"
down_revision = "mas_application_id_0011"
branch_labels = None
depends_on = None

SYSTEM_ACTOR_ID = "00000000-0000-0000-0000-000000000000"


def timestamps():
    return [
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")
        ),
        sa.Column("created_by", sa.String(255), nullable=False),
        sa.Column("updated_by", sa.String(255), nullable=False),
    ]


def selector_check(prefix, destination=False):
    # Frozen migration logic: do not import application models into history.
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


def upgrade():
    op.create_unique_constraint("uq_agent_mas_cf_agent_id", "agent", ["mas_id", "cf_agent_id"])
    op.create_unique_constraint("uq_mcp_server_mas_id", "mcp_server", ["mas_id", "id"])
    op.create_table(
        "policy",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("workspace_id", sa.String(36), sa.ForeignKey("workspace.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("schema_version", sa.String(16), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("readonly", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("extensions", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        *timestamps(),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("schema_version = '1'", name="ck_policy_schema_version"),
    )
    op.create_index("idx_policy_deleted_at", "policy", ["deleted_at"])
    op.create_index("idx_policy_workspace", "policy", ["workspace_id"])
    op.create_table(
        "agent_policy_group",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "mas_id", sa.String(36), sa.ForeignKey("multi_agentic_system.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        *timestamps(),
        sa.UniqueConstraint("mas_id", "id", name="uq_policy_group_mas_id"),
        sa.UniqueConstraint("mas_id", "name", name="uq_policy_group_mas_name"),
    )
    op.create_table(
        "agent_policy_group_member",
        sa.Column("mas_id", sa.String(36), nullable=False),
        sa.Column("group_id", sa.String(36), primary_key=True),
        sa.Column("cf_agent_id", postgresql.UUID(as_uuid=False), primary_key=True),
        sa.ForeignKeyConstraint(
            ["mas_id", "group_id"],
            ["agent_policy_group.mas_id", "agent_policy_group.id"],
            ondelete="CASCADE",
            name="fk_policy_member_group",
        ),
        sa.ForeignKeyConstraint(
            ["mas_id", "cf_agent_id"], ["agent.mas_id", "agent.cf_agent_id"], name="fk_policy_member_agent"
        ),
    )
    op.create_index("idx_policy_member_agent", "agent_policy_group_member", ["mas_id", "cf_agent_id"])
    op.create_table(
        "policy_assignment",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "mas_id", sa.String(36), sa.ForeignKey("multi_agentic_system.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("policy_id", sa.String(36), sa.ForeignKey("policy.id"), nullable=False),
        sa.Column("effect", sa.String(8), nullable=True),
        sa.Column("protocol", sa.String(8), nullable=False),
        sa.Column("coverage", sa.String(8), nullable=False, server_default="any"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("exception_to_assignment_id", sa.String(36)),
        sa.Column("source_type", sa.String(16), nullable=False),
        sa.Column("source_agent_id", postgresql.UUID(as_uuid=False)),
        sa.Column("source_group_id", sa.String(36)),
        sa.Column("destination_type", sa.String(16), nullable=False),
        sa.Column("destination_agent_id", postgresql.UUID(as_uuid=False)),
        sa.Column("destination_group_id", sa.String(36)),
        sa.Column("destination_mcp_server_id", sa.String(255)),
        *timestamps(),
        sa.UniqueConstraint("mas_id", "id", name="uq_policy_assignment_mas_id"),
        sa.ForeignKeyConstraint(
            ["mas_id", "exception_to_assignment_id"],
            ["policy_assignment.mas_id", "policy_assignment.id"],
            name="fk_policy_assignment_parent",
        ),
        sa.ForeignKeyConstraint(
            ["mas_id", "source_agent_id"], ["agent.mas_id", "agent.cf_agent_id"], name="fk_policy_source_agent"
        ),
        sa.ForeignKeyConstraint(
            ["mas_id", "destination_agent_id"], ["agent.mas_id", "agent.cf_agent_id"], name="fk_policy_dest_agent"
        ),
        sa.ForeignKeyConstraint(
            ["mas_id", "source_group_id"],
            ["agent_policy_group.mas_id", "agent_policy_group.id"],
            name="fk_policy_source_group",
        ),
        sa.ForeignKeyConstraint(
            ["mas_id", "destination_group_id"],
            ["agent_policy_group.mas_id", "agent_policy_group.id"],
            name="fk_policy_dest_group",
        ),
        sa.ForeignKeyConstraint(
            ["mas_id", "destination_mcp_server_id"], ["mcp_server.mas_id", "mcp_server.id"], name="fk_policy_dest_mcp"
        ),
        sa.CheckConstraint("effect IN ('allow', 'deny')", name="ck_policy_assignment_effect"),
        sa.CheckConstraint(
            "(exception_to_assignment_id IS NULL) = (effect IS NOT NULL)",
            name="ck_policy_assignment_effect_owner",
        ),
        sa.CheckConstraint("protocol IN ('a2a', 'mcp')", name="ck_policy_assignment_protocol"),
        sa.CheckConstraint("coverage IN ('any', 'request', 'response')", name="ck_policy_assignment_coverage"),
        sa.CheckConstraint(selector_check("source"), name="ck_policy_assignment_source"),
        sa.CheckConstraint(selector_check("destination", True), name="ck_policy_assignment_destination"),
        sa.CheckConstraint(
            "(protocol = 'a2a' AND destination_type IN ('any', 'agent', 'group')) OR "
            "(protocol = 'mcp' AND destination_type IN ('any', 'mcp_server'))",
            name="ck_policy_assignment_destination_protocol",
        ),
        sa.CheckConstraint("id <> exception_to_assignment_id", name="ck_policy_assignment_not_self"),
    )
    for suffix, columns in (
        ("policy", ["policy_id"]),
        ("parent", ["mas_id", "exception_to_assignment_id"]),
        ("source_group", ["mas_id", "source_group_id"]),
        ("dest_group", ["mas_id", "destination_group_id"]),
        ("source_agent", ["mas_id", "source_agent_id"]),
        ("dest_agent", ["mas_id", "destination_agent_id"]),
        ("dest_mcp", ["mas_id", "destination_mcp_server_id"]),
    ):
        op.create_index(f"idx_policy_assignment_{suffix}", "policy_assignment", columns)
    policy = sa.table(
        "policy",
        sa.column("id", sa.String),
        sa.column("schema_version", sa.String),
        sa.column("name", sa.String),
        sa.column("description", sa.Text),
        sa.column("readonly", sa.Boolean),
        sa.column("created_by", sa.String),
        sa.column("updated_by", sa.String),
    )
    op.bulk_insert(
        policy,
        [
            {
                "id": "6ed85c24-a550-4dc0-b97a-d72122e41c01",
                "schema_version": "1",
                "name": "Credentials",
                "description": "Passwords, API keys, access tokens and other authentication secrets.",
                "readonly": True,
                "created_by": SYSTEM_ACTOR_ID,
                "updated_by": SYSTEM_ACTOR_ID,
            },
            {
                "id": "6ed85c24-a550-4dc0-b97a-d72122e41c02",
                "schema_version": "1",
                "name": "Personal customer data",
                "description": "Personal customer data such as names, email addresses and phone numbers.",
                "readonly": True,
                "created_by": SYSTEM_ACTOR_ID,
                "updated_by": SYSTEM_ACTOR_ID,
            },
        ],
    )


def downgrade():
    # Explicit, destructive maintenance operation; never used as an automatic fallback.
    op.drop_table("policy_assignment")
    op.drop_table("agent_policy_group_member")
    op.drop_table("agent_policy_group")
    op.drop_table("policy")
    op.drop_constraint("uq_mcp_server_mas_id", "mcp_server", type_="unique")
    op.drop_constraint("uq_agent_mas_cf_agent_id", "agent", type_="unique")
