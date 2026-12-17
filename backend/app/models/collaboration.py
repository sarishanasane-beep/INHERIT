"""ORM models for project tasks, dependencies, history, and conversations."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.base import (
    Base,
    OrganizationOwnedMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
)


class Task(Base, UUIDPrimaryKeyMixin, TimestampMixin, OrganizationOwnedMixin):
    """Project task record whose status is separate from handover disposition."""

    __tablename__ = "tasks"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
    )

    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="to_do", nullable=False)
    priority: Mapped[str] = mapped_column(String(32), default="medium", nullable=False)
    assignee_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    creator_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    due_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TaskDependency(Base, UUIDPrimaryKeyMixin, TimestampMixin, OrganizationOwnedMixin):
    """Dependency link between two tasks in the same project."""

    __tablename__ = "task_dependencies"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
    )

    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    task_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    depends_on_task_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False
    )


class TaskHistory(Base, UUIDPrimaryKeyMixin, TimestampMixin, OrganizationOwnedMixin):
    """Immutable change log entries for task updates."""

    __tablename__ = "task_history"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
    )

    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    task_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    actor_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    field_name: Mapped[str] = mapped_column(String(64), nullable=False)
    old_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_value: Mapped[str | None] = mapped_column(Text, nullable=True)


class Conversation(Base, UUIDPrimaryKeyMixin, TimestampMixin, OrganizationOwnedMixin):
    """Project conversation or private member-to-AI assistant thread."""

    __tablename__ = "conversations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
    )

    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    visibility: Mapped[str] = mapped_column(
        String(32), default="project_shared", nullable=False
    )  # project_shared | private_ai
    mode: Mapped[str] = mapped_column(
        String(32), default="project_intelligence", server_default="project_intelligence", nullable=False
    )  # general | project_intelligence
    owner_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )


class ConversationParticipant(Base, UUIDPrimaryKeyMixin, TimestampMixin, OrganizationOwnedMixin):
    """Explicit participant record for conversation access scoping."""

    __tablename__ = "conversation_participants"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
    )

    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    conversation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )


class Message(Base, UUIDPrimaryKeyMixin, TimestampMixin, OrganizationOwnedMixin):
    """Message inside a project or private AI assistant conversation."""

    __tablename__ = "messages"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "project_id"],
            ["projects.organization_id", "projects.id"],
            ondelete="CASCADE",
        ),
        Index(
            "uq_messages_user_idempotency",
            "organization_id",
            "project_id",
            "author_user_id",
            "idempotency_key",
            unique=True,
            sqlite_where=text("idempotency_key IS NOT NULL AND author_user_id IS NOT NULL"),
            postgresql_where=text("idempotency_key IS NOT NULL AND author_user_id IS NOT NULL"),
        ),
    )

    project_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    conversation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    author_user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    role: Mapped[str] = mapped_column(String(24), default="user", nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    citations_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    uncertainty_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    shared_to_project: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    assistant_metadata_json: Mapped[str] = mapped_column(
        Text, default="{}", server_default="{}", nullable=False
    )
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
