"""ORM models for versioned handovers, dispositions, approvals, and incoming grants."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.base import (
    Base,
    OrganizationOwnedMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
)


class Handover(Base, UUIDPrimaryKeyMixin, TimestampMixin, OrganizationOwnedMixin):
    """Parent handover record tracking the current version and overall lifecycle."""

    __tablename__ = "handovers"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
    )

    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    departing_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    created_by_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    handover_reason: Mapped[str] = mapped_column(
        String(64), default="leaving_project", server_default="leaving_project", nullable=False
    )  # leaving_project | role_change | ownership_transfer
    expected_transition_date: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    incoming_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewer_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    relevant_responsibilities_json: Mapped[str] = mapped_column(
        Text, default="[]", server_default="[]", nullable=False
    )
    initiator_notes: Mapped[str] = mapped_column(
        Text, default="", server_default="", nullable=False
    )
    onboarding_adjustments_json: Mapped[str] = mapped_column(
        Text, default="{}", server_default="{}", nullable=False
    )
    current_version_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    status: Mapped[str] = mapped_column(String(48), default="draft", nullable=False)


class HandoverVersion(Base, UUIDPrimaryKeyMixin, TimestampMixin, OrganizationOwnedMixin):
    """Immutable version snapshot of a handover (Spec Section 19.7)."""

    __tablename__ = "handover_versions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("handover_id", "version_number", name="uq_handover_version_num"),
    )

    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    handover_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("handovers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    content_json: Mapped[str] = mapped_column(Text, nullable=False)
    sources_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    prompt_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    model_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(48), default="draft", nullable=False)
    is_immutable: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    change_summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    review_notes: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    reviewed_by_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    submitted_for_review_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    onboarding_plan_json: Mapped[str] = mapped_column(
        Text, default="{}", server_default="{}", nullable=False
    )


class HandoverItem(Base, UUIDPrimaryKeyMixin, TimestampMixin, OrganizationOwnedMixin):
    """Task handover disposition item linked to a specific HandoverVersion."""

    __tablename__ = "handover_items"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("handover_version_id", "task_id", name="uq_handover_item_task"),
    )

    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    handover_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("handover_versions.id", ondelete="CASCADE"), nullable=False
    )
    task_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False
    )
    task_status_snapshot: Mapped[str] = mapped_column(String(32), nullable=False)
    disposition: Mapped[str] = mapped_column(
        String(32), nullable=False
    )  # continue_as_is | needs_rework | blocked | drop
    rationale: Mapped[str] = mapped_column(Text, default="", nullable=False)
    decided_by_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    proposed_owner_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    ownership_confirmed: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False
    )
    ownership_transferred_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    required_next_action: Mapped[str] = mapped_column(
        Text, default="", server_default="", nullable=False
    )
    supporting_source_ids_json: Mapped[str] = mapped_column(
        Text, default="[]", server_default="[]", nullable=False
    )


class HandoverApproval(Base, UUIDPrimaryKeyMixin, TimestampMixin, OrganizationOwnedMixin):
    """Explicit approval record bound to one exact HandoverVersion."""

    __tablename__ = "handover_approvals"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
    )

    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    handover_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("handovers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    handover_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("handover_versions.id", ondelete="CASCADE"), nullable=False
    )
    approver_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    approval_type: Mapped[str] = mapped_column(
        String(48), nullable=False
    )  # departing_member | project_owner | approved_without_departing_member
    reason: Mapped[str] = mapped_column(Text, default="", nullable=False)


class HandoverAccessGrant(Base, UUIDPrimaryKeyMixin, TimestampMixin, OrganizationOwnedMixin):
    """Scoped, expiring access grant for an incoming member on a published handover."""

    __tablename__ = "handover_access_grants"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
    )

    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    handover_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("handovers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    handover_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("handover_versions.id", ondelete="CASCADE"), nullable=False
    )
    grantee_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    granted_by_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    scope_json: Mapped[str] = mapped_column(Text, default="{}", server_default="{}", nullable=False)
    expiry_notified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class HandoverAcknowledgement(Base, UUIDPrimaryKeyMixin, TimestampMixin, OrganizationOwnedMixin):
    """Incoming member acknowledgement of reviewing an approved handover version."""

    __tablename__ = "handover_acknowledgements"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
    )

    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    handover_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("handovers.id", ondelete="CASCADE"), nullable=False
    )
    handover_version_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("handover_versions.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
