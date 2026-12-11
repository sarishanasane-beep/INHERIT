"""ORM models for public GitHub repository intelligence, commits, PRs, changed files, and knowledge links."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.base import (
    Base,
    OrganizationOwnedMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
)


class ProjectRepository(Base, UUIDPrimaryKeyMixin, TimestampMixin, OrganizationOwnedMixin):
    """Connected public GitHub repository metadata and synchronization cursor per project."""

    __tablename__ = "project_repositories"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
            name="fk_project_repositories_org_project",
        ),
        UniqueConstraint(
            "organization_id",
            "project_id",
            "owner",
            "repo_name",
            name="uq_project_repo_owner_name",
        ),
    )

    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    integration_connection_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("integration_connections.id", ondelete="SET NULL"), nullable=True
    )
    owner: Mapped[str] = mapped_column(String(120), nullable=False)
    repo_name: Mapped[str] = mapped_column(String(160), nullable=False)
    full_name: Mapped[str] = mapped_column(String(285), nullable=False)
    repo_url: Mapped[str] = mapped_column(String(500), nullable=False)
    default_branch: Mapped[str] = mapped_column(String(128), default="main", nullable=False)
    visibility: Mapped[str] = mapped_column(String(32), default="public", nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    connection_status: Mapped[str] = mapped_column(
        String(32), default="configured", server_default="configured", nullable=False
    )  # configured | syncing | synced | partial | error | unavailable | disconnected
    etag_commits: Mapped[str | None] = mapped_column(String(160), nullable=True)
    etag_pulls: Mapped[str | None] = mapped_column(String(160), nullable=True)
    sync_cursor_sha: Mapped[str | None] = mapped_column(String(40), nullable=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    metadata_json: Mapped[str] = mapped_column(Text, default="{}", server_default="{}", nullable=False)


class RepositorySyncRun(Base, UUIDPrimaryKeyMixin, TimestampMixin, OrganizationOwnedMixin):
    """Auditable execution summary for each GitHub repository synchronization run."""

    __tablename__ = "repository_sync_runs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
            name="fk_repo_sync_runs_org_project",
        ),
    )

    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    project_repository_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("project_repositories.id", ondelete="CASCADE"), nullable=False, index=True
    )
    background_job_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("background_jobs.id", ondelete="SET NULL"), nullable=True
    )
    triggered_by_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    trigger_type: Mapped[str] = mapped_column(String(32), default="manual", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="queued", nullable=False, index=True)
    commits_fetched: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    pulls_fetched: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    files_processed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    api_requests_made: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    bytes_fetched: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class RepositoryCommit(Base, UUIDPrimaryKeyMixin, TimestampMixin, OrganizationOwnedMixin):
    """Normalized public GitHub commit fact with deterministic classification metadata."""

    __tablename__ = "repository_commits"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
            name="fk_repo_commits_org_project",
        ),
        UniqueConstraint("project_repository_id", "sha", name="uq_repo_commit_sha"),
    )

    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    project_repository_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("project_repositories.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sha: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    branch: Mapped[str] = mapped_column(String(128), default="main", nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    message: Mapped[str] = mapped_column(Text, default="", nullable=False)
    author_name: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    author_login: Mapped[str | None] = mapped_column(String(120), nullable=True)
    committer_name: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    committed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    html_url: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    additions: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    deletions: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    changed_files_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    classification_tags_json: Mapped[str] = mapped_column(
        Text, default="[]", server_default="[]", nullable=False
    )
    source_record_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("source_records.id", ondelete="SET NULL"), nullable=True
    )
    raw_metadata_json: Mapped[str] = mapped_column(Text, default="{}", server_default="{}", nullable=False)


class RepositoryPullRequest(Base, UUIDPrimaryKeyMixin, TimestampMixin, OrganizationOwnedMixin):
    """Normalized public GitHub pull request fact and merge/commit links."""

    __tablename__ = "repository_pull_requests"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
            name="fk_repo_prs_org_project",
        ),
        UniqueConstraint("project_repository_id", "pr_number", name="uq_repo_pr_number"),
    )

    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    project_repository_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("project_repositories.id", ondelete="CASCADE"), nullable=False, index=True
    )
    pr_number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    state: Mapped[str] = mapped_column(String(32), default="open", nullable=False)  # open | closed | merged
    is_merged: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    author_login: Mapped[str | None] = mapped_column(String(120), nullable=True)
    base_branch: Mapped[str] = mapped_column(String(128), default="main", nullable=False)
    head_branch: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    merge_commit_sha: Mapped[str | None] = mapped_column(String(40), nullable=True)
    commit_shas_json: Mapped[str] = mapped_column(Text, default="[]", server_default="[]", nullable=False)
    review_summary_json: Mapped[str] = mapped_column(
        Text, default="{}", server_default="{}", nullable=False
    )
    html_url: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    merged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    classification_tags_json: Mapped[str] = mapped_column(
        Text, default="[]", server_default="[]", nullable=False
    )
    source_record_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("source_records.id", ondelete="SET NULL"), nullable=True
    )


class RepositoryChangedFile(Base, UUIDPrimaryKeyMixin, TimestampMixin, OrganizationOwnedMixin):
    """Normalized changed file entry for a commit or pull request with bounded diff excerpt."""

    __tablename__ = "repository_changed_files"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
            name="fk_repo_files_org_project",
        ),
        Index(
            "uq_repo_commit_file_path",
            "project_repository_id",
            "commit_id",
            "file_path",
            unique=True,
            sqlite_where=text("commit_id IS NOT NULL"),
            postgresql_where=text("commit_id IS NOT NULL"),
        ),
    )

    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    project_repository_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("project_repositories.id", ondelete="CASCADE"), nullable=False, index=True
    )
    commit_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("repository_commits.id", ondelete="CASCADE"), nullable=True, index=True
    )
    pull_request_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("repository_pull_requests.id", ondelete="CASCADE"), nullable=True, index=True
    )
    file_path: Mapped[str] = mapped_column(String(400), nullable=False, index=True)
    previous_path: Mapped[str | None] = mapped_column(String(400), nullable=True)
    directory_path: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    change_status: Mapped[str] = mapped_column(String(32), default="modified", nullable=False)
    additions: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    deletions: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    diff_excerpt: Mapped[str] = mapped_column(Text, default="", nullable=False)
    diff_truncated: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    categories_json: Mapped[str] = mapped_column(Text, default="[]", server_default="[]", nullable=False)
    source_record_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("source_records.id", ondelete="SET NULL"), nullable=True
    )


class ContributionLink(Base, UUIDPrimaryKeyMixin, TimestampMixin, OrganizationOwnedMixin):
    """Provenance-tracked link between a GitHub contribution entity and INHERIT project knowledge."""

    __tablename__ = "contribution_links"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
            name="fk_contribution_links_org_project",
        ),
        UniqueConstraint(
            "project_repository_id",
            "contribution_type",
            "contribution_id",
            "target_type",
            "target_id",
            name="uq_contribution_link_edge",
        ),
    )

    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    project_repository_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("project_repositories.id", ondelete="CASCADE"), nullable=False, index=True
    )
    contribution_type: Mapped[str] = mapped_column(
        String(32), nullable=False
    )  # commit | pull_request | changed_file
    contribution_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    target_type: Mapped[str] = mapped_column(
        String(32), nullable=False
    )  # task | decision | open_question | knowledge_fact | handover_version | conversation | code_component
    target_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    link_status: Mapped[str] = mapped_column(
        String(32), default="suggested", server_default="suggested", nullable=False
    )  # suggested | confirmed | rejected | superseded
    origin: Mapped[str] = mapped_column(
        String(48), default="deterministic_rule", server_default="deterministic_rule", nullable=False
    )  # deterministic_rule | ai_generated_interpretation | human_confirmed
    confidence: Mapped[float] = mapped_column(Float, default=0.5, server_default="0.5", nullable=False)
    rationale: Mapped[str] = mapped_column(Text, default="", nullable=False)
    evidence_source_ids_json: Mapped[str] = mapped_column(
        Text, default="[]", server_default="[]", nullable=False
    )
    reviewed_by_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    review_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
