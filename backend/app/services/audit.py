"""Audit logging and permission-safe in-app notification helpers."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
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
    *,
    idempotency_key: str | None = None,
) -> Notification:
    """Create a permission-safe, idempotent notification containing no private content excerpts."""
    clean_idem = idempotency_key.strip()[:128] if idempotency_key and idempotency_key.strip() else None
    if clean_idem:
        for obj in db.new:
            if (
                isinstance(obj, Notification)
                and obj.organization_id == organization_id
                and obj.recipient_user_id == recipient_user_id
                and obj.idempotency_key == clean_idem
            ):
                return obj
        existing = db.scalar(
            select(Notification).where(
                Notification.organization_id == organization_id,
                Notification.recipient_user_id == recipient_user_id,
                Notification.idempotency_key == clean_idem,
            )
        )
        if existing is not None:
            return existing

    notif = Notification(
        organization_id=organization_id,
        project_id=project_id,
        recipient_user_id=recipient_user_id,
        event_type=event_type,
        resource_type=resource_type,
        resource_id=resource_id,
        message=message[:500],
        idempotency_key=clean_idem,
    )
    db.add(notif)
    return notif
