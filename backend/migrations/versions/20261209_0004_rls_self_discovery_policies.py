"""Refine PostgreSQL RLS policies for user-scoped self-discovery without weakening isolation.

Revision ID: 20261209_0004
Revises: 20261209_0003
Create Date: 2026-12-09
"""

from __future__ import annotations

from alembic import op

revision = "20261209_0004"
down_revision = "20261209_0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    # Allow reading own organization_members rows only when no org context is set yet
    # (for GET /organizations), while strictly scoping writes and org-context reads.
    op.execute('DROP POLICY IF EXISTS "organization_members_tenant_isolation" ON "organization_members";')
    op.execute(
        """
        CREATE POLICY "organization_members_self_select"
        ON "organization_members"
        FOR SELECT
        USING (
            organization_id = NULLIF(current_setting('app.current_organization_id', true), '')
            OR (
                NULLIF(current_setting('app.current_organization_id', true), '') IS NULL
                AND user_id = NULLIF(current_setting('app.current_user_id', true), '')
            )
        );
        """
    )
    op.execute(
        """
        CREATE POLICY "organization_members_tenant_insert"
        ON "organization_members"
        FOR INSERT
        WITH CHECK (
            organization_id = NULLIF(current_setting('app.current_organization_id', true), '')
        );
        """
    )
    op.execute(
        """
        CREATE POLICY "organization_members_tenant_update"
        ON "organization_members"
        FOR UPDATE
        USING (
            organization_id = NULLIF(current_setting('app.current_organization_id', true), '')
        )
        WITH CHECK (
            organization_id = NULLIF(current_setting('app.current_organization_id', true), '')
        );
        """
    )
    op.execute(
        """
        CREATE POLICY "organization_members_tenant_delete"
        ON "organization_members"
        FOR DELETE
        USING (
            organization_id = NULLIF(current_setting('app.current_organization_id', true), '')
        );
        """
    )

    # Allow reading and marking own notifications as read when no org context is bound,
    # while strictly restricting inserts/deletes and cross-user reads.
    op.execute('DROP POLICY IF EXISTS "notifications_tenant_isolation" ON "notifications";')
    op.execute(
        """
        CREATE POLICY "notifications_self_select"
        ON "notifications"
        FOR SELECT
        USING (
            organization_id = NULLIF(current_setting('app.current_organization_id', true), '')
            OR (
                NULLIF(current_setting('app.current_organization_id', true), '') IS NULL
                AND recipient_user_id = NULLIF(current_setting('app.current_user_id', true), '')
            )
        );
        """
    )
    op.execute(
        """
        CREATE POLICY "notifications_self_update"
        ON "notifications"
        FOR UPDATE
        USING (
            organization_id = NULLIF(current_setting('app.current_organization_id', true), '')
            OR (
                NULLIF(current_setting('app.current_organization_id', true), '') IS NULL
                AND recipient_user_id = NULLIF(current_setting('app.current_user_id', true), '')
            )
        )
        WITH CHECK (
            organization_id = NULLIF(current_setting('app.current_organization_id', true), '')
            OR (
                NULLIF(current_setting('app.current_organization_id', true), '') IS NULL
                AND recipient_user_id = NULLIF(current_setting('app.current_user_id', true), '')
            )
        );
        """
    )
    op.execute(
        """
        CREATE POLICY "notifications_tenant_insert"
        ON "notifications"
        FOR INSERT
        WITH CHECK (
            organization_id = NULLIF(current_setting('app.current_organization_id', true), '')
        );
        """
    )
    op.execute(
        """
        CREATE POLICY "notifications_tenant_delete"
        ON "notifications"
        FOR DELETE
        USING (
            organization_id = NULLIF(current_setting('app.current_organization_id', true), '')
        );
        """
    )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    for policy in (
        "notifications_tenant_delete",
        "notifications_tenant_insert",
        "notifications_self_update",
        "notifications_self_select",
    ):
        op.execute(f'DROP POLICY IF EXISTS "{policy}" ON "notifications";')
    op.execute(
        """
        CREATE POLICY "notifications_tenant_isolation"
        ON "notifications"
        USING (
            organization_id = NULLIF(current_setting('app.current_organization_id', true), '')
        )
        WITH CHECK (
            organization_id = NULLIF(current_setting('app.current_organization_id', true), '')
        );
        """
    )

    for policy in (
        "organization_members_tenant_delete",
        "organization_members_tenant_update",
        "organization_members_tenant_insert",
        "organization_members_self_select",
    ):
        op.execute(f'DROP POLICY IF EXISTS "{policy}" ON "organization_members";')
    op.execute(
        """
        CREATE POLICY "organization_members_tenant_isolation"
        ON "organization_members"
        USING (
            organization_id = NULLIF(current_setting('app.current_organization_id', true), '')
        )
        WITH CHECK (
            organization_id = NULLIF(current_setting('app.current_organization_id', true), '')
        );
        """
    )
