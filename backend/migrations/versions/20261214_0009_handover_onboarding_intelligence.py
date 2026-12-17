"""Add handover lifecycle, onboarding intelligence, member card coverage, and notification idempotency columns."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261214_0009"
down_revision = "20261211_0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name if bind is not None else "sqlite"

    with op.batch_alter_table("handovers") as batch_op:
        batch_op.add_column(
            sa.Column("handover_reason", sa.String(length=64), nullable=False, server_default="leaving_project")
        )
        batch_op.add_column(sa.Column("expected_transition_date", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("incoming_user_id", sa.String(length=36), nullable=True))
        batch_op.add_column(sa.Column("reviewer_user_id", sa.String(length=36), nullable=True))
        batch_op.add_column(
            sa.Column("relevant_responsibilities_json", sa.Text(), nullable=False, server_default="[]")
        )
        batch_op.add_column(sa.Column("initiator_notes", sa.Text(), nullable=False, server_default=""))
        batch_op.add_column(
            sa.Column("onboarding_adjustments_json", sa.Text(), nullable=False, server_default="{}")
        )
        if dialect != "sqlite":
            batch_op.create_foreign_key(
                "fk_handovers_incoming_user_id", "users", ["incoming_user_id"], ["id"], ondelete="SET NULL"
            )
            batch_op.create_foreign_key(
                "fk_handovers_reviewer_user_id", "users", ["reviewer_user_id"], ["id"], ondelete="SET NULL"
            )

    with op.batch_alter_table("handover_versions") as batch_op:
        batch_op.add_column(sa.Column("review_notes", sa.Text(), nullable=False, server_default=""))
        batch_op.add_column(sa.Column("reviewed_by_user_id", sa.String(length=36), nullable=True))
        batch_op.add_column(sa.Column("submitted_for_review_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(
            sa.Column("onboarding_plan_json", sa.Text(), nullable=False, server_default="{}")
        )
        if dialect != "sqlite":
            batch_op.create_foreign_key(
                "fk_handover_versions_reviewed_by_user_id",
                "users",
                ["reviewed_by_user_id"],
                ["id"],
                ondelete="SET NULL",
            )

    with op.batch_alter_table("handover_items") as batch_op:
        batch_op.add_column(sa.Column("proposed_owner_user_id", sa.String(length=36), nullable=True))
        batch_op.add_column(
            sa.Column("ownership_confirmed", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch_op.add_column(sa.Column("ownership_transferred_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("required_next_action", sa.Text(), nullable=False, server_default=""))
        batch_op.add_column(
            sa.Column("supporting_source_ids_json", sa.Text(), nullable=False, server_default="[]")
        )
        if dialect != "sqlite":
            batch_op.create_foreign_key(
                "fk_handover_items_proposed_owner_user_id",
                "users",
                ["proposed_owner_user_id"],
                ["id"],
                ondelete="SET NULL",
            )

    with op.batch_alter_table("handover_access_grants") as batch_op:
        batch_op.add_column(sa.Column("scope_json", sa.Text(), nullable=False, server_default="{}"))
        batch_op.add_column(sa.Column("expiry_notified_at", sa.DateTime(timezone=True), nullable=True))

    with op.batch_alter_table("member_knowledge_cards") as batch_op:
        batch_op.add_column(sa.Column("card_payload_json", sa.Text(), nullable=False, server_default="{}"))
        batch_op.add_column(sa.Column("last_refreshed_at", sa.DateTime(timezone=True), nullable=True))

    with op.batch_alter_table("notifications") as batch_op:
        batch_op.add_column(sa.Column("idempotency_key", sa.String(length=128), nullable=True))

    op.create_index(
        "uq_notifications_org_recipient_idem",
        "notifications",
        ["organization_id", "recipient_user_id", "idempotency_key"],
        unique=True,
        sqlite_where=sa.text("idempotency_key IS NOT NULL"),
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )


def downgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name if bind is not None else "sqlite"

    op.drop_index("uq_notifications_org_recipient_idem", table_name="notifications")

    with op.batch_alter_table("notifications") as batch_op:
        batch_op.drop_column("idempotency_key")

    with op.batch_alter_table("member_knowledge_cards") as batch_op:
        batch_op.drop_column("last_refreshed_at")
        batch_op.drop_column("card_payload_json")

    with op.batch_alter_table("handover_access_grants") as batch_op:
        batch_op.drop_column("expiry_notified_at")
        batch_op.drop_column("scope_json")

    with op.batch_alter_table("handover_items") as batch_op:
        if dialect != "sqlite":
            batch_op.drop_constraint("fk_handover_items_proposed_owner_user_id", type_="foreignkey")
        batch_op.drop_column("supporting_source_ids_json")
        batch_op.drop_column("required_next_action")
        batch_op.drop_column("ownership_transferred_at")
        batch_op.drop_column("ownership_confirmed")
        batch_op.drop_column("proposed_owner_user_id")

    with op.batch_alter_table("handover_versions") as batch_op:
        if dialect != "sqlite":
            batch_op.drop_constraint("fk_handover_versions_reviewed_by_user_id", type_="foreignkey")
        batch_op.drop_column("onboarding_plan_json")
        batch_op.drop_column("submitted_for_review_at")
        batch_op.drop_column("reviewed_by_user_id")
        batch_op.drop_column("review_notes")

    with op.batch_alter_table("handovers") as batch_op:
        if dialect != "sqlite":
            batch_op.drop_constraint("fk_handovers_reviewer_user_id", type_="foreignkey")
            batch_op.drop_constraint("fk_handovers_incoming_user_id", type_="foreignkey")
        batch_op.drop_column("onboarding_adjustments_json")
        batch_op.drop_column("initiator_notes")
        batch_op.drop_column("relevant_responsibilities_json")
        batch_op.drop_column("reviewer_user_id")
        batch_op.drop_column("incoming_user_id")
        batch_op.drop_column("expected_transition_date")
        batch_op.drop_column("handover_reason")
