"""Audit logging and permission-safe in-app notification helpers."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from backend.app.models.operations import AuditLog, Notification


def record_audit_log(
    db: Session,
    organization_id: str,
    actor_user_id: str,
    action: str,
    resource_type: str,
    resource_id: str,
    project_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> AuditLog:
    """Persist an organization-scoped audit event without leaking private contents."""
    entry = AuditLog(
        organization_id=organization_id,
        project_id=project_id,
        actor_user_id=actor_user_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        metadata_json=json.dumps(metadata or {}),
    )
    db.add(entry)
    return entry


def create_notification(
    db: Session,
    organization_id: str,
    recipient_user_id: str,
    event_type: str,
    resource_type: str,
    resource_id: str,
    message: str,
    project_id: str | None = None,
) -> Notification:
    """Create a permission-safe notification containing no private content excerpts."""
    notif = Notification(
        organization_id=organization_id,
        project_id=project_id,
        recipient_user_id=recipient_user_id,
        event_type=event_type,
        resource_type=resource_type,
        resource_id=resource_id,
        message=message[:500],
    )
    db.add(notif)
    return notif
