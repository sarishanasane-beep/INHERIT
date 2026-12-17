"""Add conversation mode column for General AI vs Project Intelligence isolation."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261218_0010"
down_revision = "20261214_0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "conversations",
        sa.Column(
            "mode",
            sa.String(length=32),
            nullable=False,
            server_default="project_intelligence",
        ),
    )


def downgrade() -> None:
    op.drop_column("conversations", "mode")
