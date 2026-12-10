"""Add assistant metadata, message idempotency keys, and usage conversation correlation.

Revision ID: 20261210_0007
Revises: 20261210_0006
Create Date: 2026-12-10
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261210_0007"
down_revision = "20261210_0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("messages") as batch_op:
        batch_op.add_column(
            sa.Column("assistant_metadata_json", sa.Text(), server_default="{}", nullable=False)
        )
        batch_op.add_column(sa.Column("idempotency_key", sa.String(length=128), nullable=True))
        batch_op.create_index(op.f("ix_messages_idempotency_key"), ["idempotency_key"])

    op.create_index(
        "uq_messages_user_idempotency",
        "messages",
        ["organization_id", "project_id", "author_user_id", "idempotency_key"],
        unique=True,
        sqlite_where=sa.text("idempotency_key IS NOT NULL AND author_user_id IS NOT NULL"),
        postgresql_where=sa.text("idempotency_key IS NOT NULL AND author_user_id IS NOT NULL"),
    )

    with op.batch_alter_table("ai_usage_records") as batch_op:
        batch_op.add_column(sa.Column("conversation_id", sa.String(length=36), nullable=True))
        batch_op.create_index(op.f("ix_ai_usage_records_conversation_id"), ["conversation_id"])


def downgrade() -> None:
    with op.batch_alter_table("ai_usage_records") as batch_op:
        batch_op.drop_index(op.f("ix_ai_usage_records_conversation_id"))
        batch_op.drop_column("conversation_id")

    op.drop_index("uq_messages_user_idempotency", table_name="messages")

    with op.batch_alter_table("messages") as batch_op:
        batch_op.drop_index(op.f("ix_messages_idempotency_key"))
        batch_op.drop_column("idempotency_key")
        batch_op.drop_column("assistant_metadata_json")
