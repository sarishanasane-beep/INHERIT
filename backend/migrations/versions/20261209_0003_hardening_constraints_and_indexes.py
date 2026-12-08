"""Add composite foreign key on integration_connections and tenant lookup indexes.

Revision ID: 20261209_0003
Revises: 20261209_0002
Create Date: 2026-12-09
"""

from __future__ import annotations

from alembic import op

revision = "20261209_0003"
down_revision = "20261209_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("integration_connections") as batch_op:
        batch_op.create_foreign_key(
            "fk_integration_connections_org_project",
            "projects",
            ["organization_id", "project_id"],
            ["organization_id", "id"],
            ondelete="CASCADE",
        )
        batch_op.create_index(
            "ix_integration_conn_org_proj",
            ["organization_id", "project_id"],
        )

    op.create_index(
        "ix_notifications_org_recipient_read",
        "notifications",
        ["organization_id", "recipient_user_id", "is_read"],
    )
    op.create_index(
        "ix_knowledge_facts_org_proj_status",
        "knowledge_facts",
        ["organization_id", "project_id", "validation_status"],
    )


def downgrade() -> None:
    op.drop_index("ix_knowledge_facts_org_proj_status", table_name="knowledge_facts")
    op.drop_index("ix_notifications_org_recipient_read", table_name="notifications")

    with op.batch_alter_table("integration_connections") as batch_op:
        batch_op.drop_index("ix_integration_conn_org_proj")
        batch_op.drop_constraint(
            "fk_integration_connections_org_project",
            type_="foreignkey",
        )
