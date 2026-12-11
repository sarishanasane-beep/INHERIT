"""Add public GitHub contribution intelligence tables, provenance links, and Code Map extensions.

Revision ID: 20261211_0008
Revises: 20261210_0007
Create Date: 2026-12-11
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261211_0008"
down_revision = "20261210_0007"
branch_labels = None
depends_on = None

GITHUB_TENANT_TABLES = (
    "project_repositories",
    "repository_sync_runs",
    "repository_commits",
    "repository_pull_requests",
    "repository_changed_files",
    "contribution_links",
)


def upgrade() -> None:
    bind = op.get_bind()

    op.create_table(
        "project_repositories",
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("integration_connection_id", sa.String(length=36), nullable=True),
        sa.Column("owner", sa.String(length=120), nullable=False),
        sa.Column("repo_name", sa.String(length=160), nullable=False),
        sa.Column("full_name", sa.String(length=285), nullable=False),
        sa.Column("repo_url", sa.String(length=500), nullable=False),
        sa.Column("default_branch", sa.String(length=128), nullable=False),
        sa.Column("visibility", sa.String(length=32), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("connection_status", sa.String(length=32), server_default="configured", nullable=False),
        sa.Column("etag_commits", sa.String(length=160), nullable=True),
        sa.Column("etag_pulls", sa.String(length=160), nullable=True),
        sa.Column("sync_cursor_sha", sa.String(length=40), nullable=True),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(length=500), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("metadata_json", sa.Text(), server_default="{}", nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
            name="fk_project_repositories_org_project",
        ),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["integration_connection_id"],
            ["integration_connections.id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "organization_id",
            "project_id",
            "owner",
            "repo_name",
            name="uq_project_repo_owner_name",
        ),
    )
    op.create_index(op.f("ix_project_repositories_organization_id"), "project_repositories", ["organization_id"])
    op.create_index(op.f("ix_project_repositories_project_id"), "project_repositories", ["project_id"])

    op.create_table(
        "repository_sync_runs",
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("project_repository_id", sa.String(length=36), nullable=False),
        sa.Column("background_job_id", sa.String(length=36), nullable=True),
        sa.Column("triggered_by_user_id", sa.String(length=36), nullable=True),
        sa.Column("trigger_type", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("commits_fetched", sa.Integer(), nullable=False),
        sa.Column("pulls_fetched", sa.Integer(), nullable=False),
        sa.Column("files_processed", sa.Integer(), nullable=False),
        sa.Column("api_requests_made", sa.Integer(), nullable=False),
        sa.Column("bytes_fetched", sa.Integer(), nullable=False),
        sa.Column("error_category", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.String(length=500), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
            name="fk_repo_sync_runs_org_project",
        ),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_repository_id"], ["project_repositories.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["background_job_id"], ["background_jobs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["triggered_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_repository_sync_runs_organization_id"), "repository_sync_runs", ["organization_id"])
    op.create_index(op.f("ix_repository_sync_runs_project_id"), "repository_sync_runs", ["project_id"])
    op.create_index(
        op.f("ix_repository_sync_runs_project_repository_id"),
        "repository_sync_runs",
        ["project_repository_id"],
    )
    op.create_index(op.f("ix_repository_sync_runs_status"), "repository_sync_runs", ["status"])

    op.create_table(
        "repository_commits",
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("project_repository_id", sa.String(length=36), nullable=False),
        sa.Column("sha", sa.String(length=40), nullable=False),
        sa.Column("branch", sa.String(length=128), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("author_name", sa.String(length=160), nullable=False),
        sa.Column("author_login", sa.String(length=120), nullable=True),
        sa.Column("committer_name", sa.String(length=160), nullable=False),
        sa.Column("committed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("html_url", sa.String(length=500), nullable=False),
        sa.Column("additions", sa.Integer(), nullable=False),
        sa.Column("deletions", sa.Integer(), nullable=False),
        sa.Column("changed_files_count", sa.Integer(), nullable=False),
        sa.Column("classification_tags_json", sa.Text(), server_default="[]", nullable=False),
        sa.Column("source_record_id", sa.String(length=36), nullable=True),
        sa.Column("raw_metadata_json", sa.Text(), server_default="{}", nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
            name="fk_repo_commits_org_project",
        ),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_repository_id"], ["project_repositories.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_record_id"], ["source_records.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_repository_id", "sha", name="uq_repo_commit_sha"),
    )
    op.create_index(op.f("ix_repository_commits_committed_at"), "repository_commits", ["committed_at"])
    op.create_index(op.f("ix_repository_commits_organization_id"), "repository_commits", ["organization_id"])
    op.create_index(op.f("ix_repository_commits_project_id"), "repository_commits", ["project_id"])
    op.create_index(
        op.f("ix_repository_commits_project_repository_id"),
        "repository_commits",
        ["project_repository_id"],
    )
    op.create_index(op.f("ix_repository_commits_sha"), "repository_commits", ["sha"])

    op.create_table(
        "repository_pull_requests",
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("project_repository_id", sa.String(length=36), nullable=False),
        sa.Column("pr_number", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("state", sa.String(length=32), nullable=False),
        sa.Column("is_merged", sa.Boolean(), nullable=False),
        sa.Column("author_login", sa.String(length=120), nullable=True),
        sa.Column("base_branch", sa.String(length=128), nullable=False),
        sa.Column("head_branch", sa.String(length=128), nullable=False),
        sa.Column("merge_commit_sha", sa.String(length=40), nullable=True),
        sa.Column("commit_shas_json", sa.Text(), server_default="[]", nullable=False),
        sa.Column("review_summary_json", sa.Text(), server_default="{}", nullable=False),
        sa.Column("html_url", sa.String(length=500), nullable=False),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("merged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("classification_tags_json", sa.Text(), server_default="[]", nullable=False),
        sa.Column("source_record_id", sa.String(length=36), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
            name="fk_repo_prs_org_project",
        ),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_repository_id"], ["project_repositories.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_record_id"], ["source_records.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_repository_id", "pr_number", name="uq_repo_pr_number"),
    )
    op.create_index(op.f("ix_repository_pull_requests_organization_id"), "repository_pull_requests", ["organization_id"])
    op.create_index(op.f("ix_repository_pull_requests_project_id"), "repository_pull_requests", ["project_id"])
    op.create_index(
        op.f("ix_repository_pull_requests_project_repository_id"),
        "repository_pull_requests",
        ["project_repository_id"],
    )

    op.create_table(
        "repository_changed_files",
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("project_repository_id", sa.String(length=36), nullable=False),
        sa.Column("commit_id", sa.String(length=36), nullable=True),
        sa.Column("pull_request_id", sa.String(length=36), nullable=True),
        sa.Column("file_path", sa.String(length=400), nullable=False),
        sa.Column("previous_path", sa.String(length=400), nullable=True),
        sa.Column("directory_path", sa.String(length=300), nullable=False),
        sa.Column("change_status", sa.String(length=32), nullable=False),
        sa.Column("additions", sa.Integer(), nullable=False),
        sa.Column("deletions", sa.Integer(), nullable=False),
        sa.Column("diff_excerpt", sa.Text(), nullable=False),
        sa.Column("diff_truncated", sa.Boolean(), nullable=False),
        sa.Column("categories_json", sa.Text(), server_default="[]", nullable=False),
        sa.Column("source_record_id", sa.String(length=36), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
            name="fk_repo_files_org_project",
        ),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_repository_id"], ["project_repositories.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["commit_id"], ["repository_commits.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["pull_request_id"], ["repository_pull_requests.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_record_id"], ["source_records.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_repository_changed_files_commit_id"), "repository_changed_files", ["commit_id"])
    op.create_index(op.f("ix_repository_changed_files_file_path"), "repository_changed_files", ["file_path"])
    op.create_index(op.f("ix_repository_changed_files_organization_id"), "repository_changed_files", ["organization_id"])
    op.create_index(op.f("ix_repository_changed_files_project_id"), "repository_changed_files", ["project_id"])
    op.create_index(
        op.f("ix_repository_changed_files_project_repository_id"),
        "repository_changed_files",
        ["project_repository_id"],
    )
    op.create_index(op.f("ix_repository_changed_files_pull_request_id"), "repository_changed_files", ["pull_request_id"])
    op.create_index(
        "uq_repo_commit_file_path",
        "repository_changed_files",
        ["project_repository_id", "commit_id", "file_path"],
        unique=True,
        sqlite_where=sa.text("commit_id IS NOT NULL"),
        postgresql_where=sa.text("commit_id IS NOT NULL"),
    )

    op.create_table(
        "contribution_links",
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("project_repository_id", sa.String(length=36), nullable=False),
        sa.Column("contribution_type", sa.String(length=32), nullable=False),
        sa.Column("contribution_id", sa.String(length=36), nullable=False),
        sa.Column("target_type", sa.String(length=32), nullable=False),
        sa.Column("target_id", sa.String(length=36), nullable=False),
        sa.Column("link_status", sa.String(length=32), server_default="suggested", nullable=False),
        sa.Column("origin", sa.String(length=48), server_default="deterministic_rule", nullable=False),
        sa.Column("confidence", sa.Float(), server_default="0.5", nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("evidence_source_ids_json", sa.Text(), server_default="[]", nullable=False),
        sa.Column("reviewed_by_user_id", sa.String(length=36), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review_notes", sa.Text(), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
            name="fk_contribution_links_org_project",
        ),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_repository_id"], ["project_repositories.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["reviewed_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "project_repository_id",
            "contribution_type",
            "contribution_id",
            "target_type",
            "target_id",
            name="uq_contribution_link_edge",
        ),
    )
    op.create_index(op.f("ix_contribution_links_contribution_id"), "contribution_links", ["contribution_id"])
    op.create_index(op.f("ix_contribution_links_organization_id"), "contribution_links", ["organization_id"])
    op.create_index(op.f("ix_contribution_links_project_id"), "contribution_links", ["project_id"])
    op.create_index(
        op.f("ix_contribution_links_project_repository_id"),
        "contribution_links",
        ["project_repository_id"],
    )
    op.create_index(op.f("ix_contribution_links_target_id"), "contribution_links", ["target_id"])

    with op.batch_alter_table("code_components") as batch_op:
        batch_op.add_column(sa.Column("project_repository_id", sa.String(length=36), nullable=True))
        batch_op.add_column(sa.Column("evidence_source_id", sa.String(length=36), nullable=True))
        batch_op.add_column(
            sa.Column("verification_status", sa.String(length=32), server_default="manual", nullable=False)
        )
        batch_op.add_column(sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("metadata_json", sa.Text(), server_default="{}", nullable=False))
        batch_op.create_index(op.f("ix_code_components_project_repository_id"), ["project_repository_id"])
        batch_op.create_foreign_key(
            "fk_code_components_project_repository_id",
            "project_repositories",
            ["project_repository_id"],
            ["id"],
            ondelete="SET NULL",
        )

    with op.batch_alter_table("code_relationships") as batch_op:
        batch_op.add_column(sa.Column("project_repository_id", sa.String(length=36), nullable=True))
        batch_op.add_column(sa.Column("confidence", sa.Float(), server_default="1.0", nullable=False))
        batch_op.add_column(
            sa.Column("verification_status", sa.String(length=32), server_default="manual", nullable=False)
        )
        batch_op.add_column(sa.Column("evidence_detail", sa.String(length=500), nullable=True))
        batch_op.create_index(op.f("ix_code_relationships_project_repository_id"), ["project_repository_id"])
        batch_op.create_foreign_key(
            "fk_code_relationships_project_repository_id",
            "project_repositories",
            ["project_repository_id"],
            ["id"],
            ondelete="SET NULL",
        )

    if bind.dialect.name == "postgresql":
        for table in GITHUB_TENANT_TABLES:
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
    if bind.dialect.name == "postgresql":
        for table in reversed(GITHUB_TENANT_TABLES):
            op.execute(f'DROP POLICY IF EXISTS "{table}_tenant_isolation" ON "{table}";')
            op.execute(f'ALTER TABLE "{table}" NO FORCE ROW LEVEL SECURITY;')
            op.execute(f'ALTER TABLE "{table}" DISABLE ROW LEVEL SECURITY;')

    with op.batch_alter_table("code_relationships") as batch_op:
        batch_op.drop_constraint("fk_code_relationships_project_repository_id", type_="foreignkey")
        batch_op.drop_index(op.f("ix_code_relationships_project_repository_id"))
        batch_op.drop_column("evidence_detail")
        batch_op.drop_column("verification_status")
        batch_op.drop_column("confidence")
        batch_op.drop_column("project_repository_id")

    with op.batch_alter_table("code_components") as batch_op:
        batch_op.drop_constraint("fk_code_components_project_repository_id", type_="foreignkey")
        batch_op.drop_index(op.f("ix_code_components_project_repository_id"))
        batch_op.drop_column("metadata_json")
        batch_op.drop_column("last_synced_at")
        batch_op.drop_column("verification_status")
        batch_op.drop_column("evidence_source_id")
        batch_op.drop_column("project_repository_id")

    for table, indexes in (
        (
            "contribution_links",
            (
                "ix_contribution_links_target_id",
                "ix_contribution_links_project_repository_id",
                "ix_contribution_links_project_id",
                "ix_contribution_links_organization_id",
                "ix_contribution_links_contribution_id",
            ),
        ),
        (
            "repository_changed_files",
            (
                "uq_repo_commit_file_path",
                "ix_repository_changed_files_pull_request_id",
                "ix_repository_changed_files_project_repository_id",
                "ix_repository_changed_files_project_id",
                "ix_repository_changed_files_organization_id",
                "ix_repository_changed_files_file_path",
                "ix_repository_changed_files_commit_id",
            ),
        ),
        (
            "repository_pull_requests",
            (
                "ix_repository_pull_requests_project_repository_id",
                "ix_repository_pull_requests_project_id",
                "ix_repository_pull_requests_organization_id",
            ),
        ),
        (
            "repository_commits",
            (
                "ix_repository_commits_sha",
                "ix_repository_commits_project_repository_id",
                "ix_repository_commits_project_id",
                "ix_repository_commits_organization_id",
                "ix_repository_commits_committed_at",
            ),
        ),
        (
            "repository_sync_runs",
            (
                "ix_repository_sync_runs_status",
                "ix_repository_sync_runs_project_repository_id",
                "ix_repository_sync_runs_project_id",
                "ix_repository_sync_runs_organization_id",
            ),
        ),
        (
            "project_repositories",
            (
                "ix_project_repositories_project_id",
                "ix_project_repositories_organization_id",
            ),
        ),
    ):
        for idx in indexes:
            op.drop_index(idx, table_name=table)
        op.drop_table(table)
