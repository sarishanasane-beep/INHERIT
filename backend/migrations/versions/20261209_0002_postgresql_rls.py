"""PostgreSQL Row-Level Security (RLS) policies for tenant-owned tables.

Revision ID: 20261209_0002
Revises: 20261209_0001
Create Date: 2026-12-09
"""

from __future__ import annotations

from alembic import op

revision = "20261209_0002"
down_revision = "20261209_0001"
branch_labels = None
depends_on = None

TENANT_TABLES = (
    "organization_members",
    "projects",
    "project_members",
    "tasks",
    "task_dependencies",
    "task_history",
    "conversations",
    "conversation_participants",
    "messages",
    "documents",
    "document_versions",
    "source_records",
    "knowledge_facts",
    "correction_requests",
    "technical_decisions",
    "open_questions",
    "code_components",
    "code_relationships",
    "member_knowledge_cards",
    "handovers",
    "handover_versions",
    "handover_items",
    "handover_approvals",
    "handover_access_grants",
    "handover_acknowledgements",
    "notifications",
    "audit_logs",
    "background_jobs",
    "integration_connections",
    "ai_usage_records",
)


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    for table in TENANT_TABLES:
        op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY;')
        op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY;')
        op.execute(
            f"""
            CREATE POLICY "{table}_tenant_isolation"
            ON "{table}"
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
    if bind.dialect.name != "postgresql":
        return

    for table in reversed(TENANT_TABLES):
        op.execute(f'DROP POLICY IF EXISTS "{table}_tenant_isolation" ON "{table}";')
        op.execute(f'ALTER TABLE "{table}" NO FORCE ROW LEVEL SECURITY;')
        op.execute(f'ALTER TABLE "{table}" DISABLE ROW LEVEL SECURITY;')
