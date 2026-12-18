"""Add project_risks table with composite tenant FK and PostgreSQL RLS."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261218_0011"
down_revision = "20261218_0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "project_risks",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("risk_key", sa.String(length=200), nullable=False),
        sa.Column("risk_category", sa.String(length=48), nullable=False),
        sa.Column("risk_type", sa.String(length=64), nullable=False),
        sa.Column("severity", sa.String(length=24), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="open"),
        sa.Column("evidence_strength", sa.String(length=32), nullable=False, server_default="explicit"),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("affected_entity_type", sa.String(length=48), nullable=False),
        sa.Column("affected_entity_id", sa.String(length=128), nullable=False),
        sa.Column("affected_entity_label", sa.String(length=300), nullable=False),
        sa.Column("evidence_refs_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("rule_version", sa.String(length=32), nullable=False, server_default="risk-engine-v1"),
        sa.Column("first_detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_evaluated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id"],
            ["organizations.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
            name="fk_project_risks_org_project",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id", "project_id", "risk_key", name="uq_project_risk_key"),
    )
    op.create_index("ix_project_risks_organization_id", "project_risks", ["organization_id"])
    op.create_index("ix_project_risks_project_id", "project_risks", ["project_id"])
    op.create_index("ix_project_risks_risk_category", "project_risks", ["risk_category"])
    op.create_index("ix_project_risks_risk_type", "project_risks", ["risk_type"])
    op.create_index("ix_project_risks_severity", "project_risks", ["severity"])
    op.create_index("ix_project_risks_status", "project_risks", ["status"])

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute('ALTER TABLE "project_risks" ENABLE ROW LEVEL SECURITY;')
        op.execute('ALTER TABLE "project_risks" FORCE ROW LEVEL SECURITY;')
        op.execute(
            """
            CREATE POLICY "project_risks_tenant_isolation"
            ON "project_risks"
            USING (
                organization_id = NULLIF(current_setting('app.current_organization_id', true), '')
            )
            WITH CHECK (
                organization_id = NULLIF(current_setting('app.current_organization_id', true), '')
            );
            """
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute('DROP POLICY IF EXISTS "project_risks_tenant_isolation" ON "project_risks";')
        op.execute('ALTER TABLE "project_risks" NO FORCE ROW LEVEL SECURITY;')
        op.execute('ALTER TABLE "project_risks" DISABLE ROW LEVEL SECURITY;')

    op.drop_index("ix_project_risks_status", table_name="project_risks")
    op.drop_index("ix_project_risks_severity", table_name="project_risks")
    op.drop_index("ix_project_risks_risk_type", table_name="project_risks")
    op.drop_index("ix_project_risks_risk_category", table_name="project_risks")
    op.drop_index("ix_project_risks_project_id", table_name="project_risks")
    op.drop_index("ix_project_risks_organization_id", table_name="project_risks")
    op.drop_table("project_risks")
