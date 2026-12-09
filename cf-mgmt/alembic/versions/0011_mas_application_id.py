# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# SPDX-License-Identifier: Apache-2.0

"""Add the optional MAS telemetry application identifier."""

from alembic import op
import sqlalchemy as sa

revision = "mas_application_id_0011"
down_revision = "utc_timestamps_0010"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("multi_agentic_system", sa.Column("application_id", sa.Text(), nullable=True))


def downgrade():
    op.drop_column("multi_agentic_system", "application_id")
