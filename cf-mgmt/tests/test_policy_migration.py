# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

"""New policy lineage, stable seeds and rollback, in an isolated disposable schema."""

import sqlalchemy as sa
from alembic import command

from tests.test_agent_identity_migration import legacy_database  # noqa: F401


def test_policy_upgrade_preserves_inventory_and_seeds_once(legacy_database):  # noqa: F811
    engine, config = legacy_database
    command.upgrade(config, "mas_application_id_0011")
    with engine.connect() as connection:
        before = {
            name: connection.execute(sa.text(f'SELECT * FROM "{name}" ORDER BY 1')).mappings().all()
            for name in ("multi_agentic_system", "agent", "mcp_server", "workspace", "cognition_fabric_node")
        }
    command.upgrade(config, "head")
    with engine.begin() as connection:
        assert connection.scalar(sa.text("SELECT version_num FROM alembic_version")) == "policy_management_0012"
        seeds = (
            connection.execute(
                sa.text(
                    "SELECT id, name, readonly, description, workspace_id, created_by, updated_by FROM policy ORDER BY id"
                )
            )
            .mappings()
            .all()
        )
        assert [row["id"] for row in seeds] == [
            "6ed85c24-a550-4dc0-b97a-d72122e41c01",
            "6ed85c24-a550-4dc0-b97a-d72122e41c02",
        ]
        assert all(row["readonly"] and row["workspace_id"] is None for row in seeds)
        assert all(row["created_by"] == row["updated_by"] == "00000000-0000-0000-0000-000000000000" for row in seeds)
        assert [row["description"] for row in seeds] == [
            "Passwords, API keys, access tokens and other authentication secrets.",
            "Personal customer data such as names, email addresses and phone numbers.",
        ]
        assert "effect" not in {c["name"] for c in sa.inspect(connection).get_columns("policy")}
        checks = {c["name"] for c in sa.inspect(connection).get_check_constraints("policy_assignment")}
        assert {"ck_policy_assignment_effect", "ck_policy_assignment_effect_owner"} <= checks
        assert next(c for c in sa.inspect(connection).get_columns("policy") if c["name"] == "workspace_id")["nullable"]
        assert any(
            fk["constrained_columns"] == ["workspace_id"] and fk["referred_table"] == "workspace"
            for fk in sa.inspect(connection).get_foreign_keys("policy")
        )
        assert connection.scalar(sa.text("SELECT count(*) FROM policy_assignment")) == 0
        assert connection.scalar(sa.text("SELECT count(*) FROM agent_policy_group")) == 0
        for name, old in before.items():
            assert connection.execute(sa.text(f'SELECT * FROM "{name}" ORDER BY 1')).mappings().all() == old
        connection.execute(
            sa.text("UPDATE policy SET name = 'Maintenance change', readonly = false WHERE id = :id"),
            {"id": seeds[0]["id"]},
        )
    command.upgrade(config, "head")
    with engine.connect() as connection:
        row = connection.execute(
            sa.text("SELECT name, readonly FROM policy WHERE id = :id"), {"id": seeds[0]["id"]}
        ).one()
        assert row == ("Maintenance change", False)
        assert connection.scalar(sa.text("SELECT count(*) FROM policy")) == 2
    command.downgrade(config, "mas_application_id_0011")
    with engine.connect() as connection:
        assert "policy" not in sa.inspect(connection).get_table_names()
        for name, old in before.items():
            assert connection.execute(sa.text(f'SELECT * FROM "{name}" ORDER BY 1')).mappings().all() == old


def test_fresh_database_upgrade_to_policy_head(legacy_database):  # noqa: F811
    engine, config = legacy_database
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    with engine.connect() as connection:
        assert connection.scalar(sa.text("SELECT count(*) FROM policy WHERE readonly")) == 2
        actors = connection.execute(sa.text("SELECT created_by, updated_by FROM policy")).all()
        assert all(
            created_by == updated_by == "00000000-0000-0000-0000-000000000000" for created_by, updated_by in actors
        )
        assert connection.scalar(sa.text("SELECT count(*) FROM policy_assignment")) == 0
