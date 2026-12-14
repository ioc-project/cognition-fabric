# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

"""Verify the additive application ID migration on an isolated legacy schema."""

import sqlalchemy as sa
from alembic import command

from tests.test_agent_identity_migration import legacy_database  # noqa: F401


def test_application_id_upgrade_and_downgrade_preserve_mas(legacy_database):  # noqa: F811
    engine, config = legacy_database
    command.upgrade(config, "utc_timestamps_0010")
    with engine.connect() as connection:
        before = connection.execute(sa.text("SELECT * FROM multi_agentic_system ORDER BY id")).mappings().all()
    command.upgrade(config, "mas_application_id_0011")
    with engine.begin() as connection:
        assert connection.scalar(sa.text("SELECT version_num FROM alembic_version")) == "mas_application_id_0011"
        columns = {column["name"]: column for column in sa.inspect(connection).get_columns("multi_agentic_system")}
        assert columns["application_id"]["nullable"]
        rows = connection.execute(sa.text("SELECT * FROM multi_agentic_system ORDER BY id")).mappings().all()
        for old, new in zip(before, rows, strict=True):
            assert new["application_id"] is None
            assert {k: v for k, v in new.items() if k != "application_id"} == dict(old)
        connection.execute(sa.text("UPDATE multi_agentic_system SET application_id = 'legacy-app' WHERE id = 'mas-a'"))
    command.upgrade(config, "mas_application_id_0011")
    with engine.connect() as connection:
        assert (
            connection.scalar(sa.text("SELECT application_id FROM multi_agentic_system WHERE id = 'mas-a'"))
            == "legacy-app"
        )
    command.downgrade(config, "utc_timestamps_0010")
    with engine.connect() as connection:
        assert "application_id" not in {c["name"] for c in sa.inspect(connection).get_columns("multi_agentic_system")}
        assert connection.execute(sa.text("SELECT * FROM multi_agentic_system ORDER BY id")).mappings().all() == before
