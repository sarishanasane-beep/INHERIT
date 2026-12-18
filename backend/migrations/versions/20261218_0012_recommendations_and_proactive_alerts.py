"""Add project_recommendations and proactive_alerts tables with composite tenant FKs and PostgreSQL RLS.

Revision ID: 20261218_0012
Revises: 20261218_0011
Create Date: 2026-12-18 22:10:00+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261218_0012"
down_revision = "20261218_0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "project_recommendations",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("recommendation_key", sa.String(length=200), nullable=False),
        sa.Column("category", sa.String(length=48), nullable=False),
        sa.Column("priority", sa.String(length=24), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("suggested_action", sa.Text(), nullable=False),
        sa.Column("supporting_risk_ids_json", sa.Text(), server_default="[]", nullable=False),
        sa.Column("evidence_refs_json", sa.Text(), server_default="[]", nullable=False),
        sa.Column("affected_entities_json", sa.Text(), server_default="[]", nullable=False),
        sa.Column("evidence_strength", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("generation_mode", sa.String(length=32), server_default="deterministic", nullable=False),
        sa.Column("invalidation_condition", sa.String(length=300), nullable=False),
        sa.Column("acted_by_user_id", sa.String(length=36), nullable=True),
        sa.Column("acted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            name="fk_project_recommendations_org_project",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["acted_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "organization_id",
            "project_id",
            "recommendation_key",
            name="uq_project_recommendation_key",
        ),
    )
    op.create_index("ix_project_recommendations_org_proj", "project_recommendations", ["organization_id", "project_id"])
    op.create_index("ix_project_recommendations_status", "project_recommendations", ["status"])
    op.create_index("ix_project_recommendations_priority", "project_recommendations", ["priority"])

    op.create_table(
        "proactive_alerts",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("recipient_user_id", sa.String(length=36), nullable=False),
        sa.Column("risk_id", sa.String(length=36), nullable=True),
        sa.Column("trigger_type", sa.String(length=64), nullable=False),
        sa.Column("severity", sa.String(length=24), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("evidence_refs_json", sa.Text(), server_default="[]", nullable=False),
        sa.Column("idempotency_key", sa.String(length=160), nullable=False),
        sa.Column("resolution_reason", sa.String(length=300), nullable=True),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            name="fk_proactive_alerts_org_project",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["recipient_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["risk_id"], ["project_risks.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "organization_id",
            "recipient_user_id",
            "idempotency_key",
            name="uq_proactive_alert_idem",
        ),
    )
    op.create_index("ix_proactive_alerts_org_proj", "proactive_alerts", ["organization_id", "project_id"])
    op.create_index("ix_proactive_alerts_recipient", "proactive_alerts", ["recipient_user_id"])
    op.create_index("ix_proactive_alerts_status", "proactive_alerts", ["status"])

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for tbl in ("project_recommendations", "proactive_alerts"):
            op.execute(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY;")
            op.execute(f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY;")
            op.execute(
                f"""
                CREATE POLICY {tbl}_tenant_isolation ON {tbl}
                    USING (
                        current_setting('app.current_tenant_id', true) IS NOT NULL
                        AND current_setting('app.current_tenant_id', true) <> ''
                        AND organization_id = current_setting('app.current_tenant_id', true)
                    )
                    WITH CHECK (
                        current_setting('app.current_tenant_id', true) IS NOT NULL
                        AND current_setting('app.current_tenant_id', true) <> ''
                        AND organization_id = current_setting('app.current_tenant_id', true)
                    );
                """
            )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for tbl in ("proactive_alerts", "project_recommendations"):
            op.execute(f"DROP POLICY IF EXISTS {tbl}_tenant_isolation ON {tbl};")
            op.execute(f"ALTER TABLE {tbl} NO FORCE ROW LEVEL SECURITY;")
            op.execute(f"ALTER TABLE {tbl} DISABLE ROW LEVEL SECURITY;")

    op.drop_index("ix_proactive_alerts_status", table_name="proactive_alerts")
    op.drop_index("ix_proactive_alerts_recipient", table_name="proactive_alerts")
    op.drop_index("ix_proactive_alerts_org_proj", table_name="proactive_alerts")
    op.drop_table("proactive_alerts")

    op.drop_index("ix_project_recommendations_priority", table_name="project_recommendations")
    op.drop_index("ix_project_recommendations_status", table_name="project_recommendations")
    op.drop_index("ix_project_recommendations_org_proj", table_name="project_recommendations")
    op.drop_table("project_recommendations")
