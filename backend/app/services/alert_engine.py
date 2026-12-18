"""Part 19.5: Proactive Alert & Notification Lifecycle Engine."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.knowledge import ProactiveAlert, ProjectRisk
from backend.app.models.tenancy import ProjectMember
from backend.app.security.rbac import PROJECT_ADMIN_ROLES
from backend.app.services.audit import create_notification
from backend.app.services.risk_engine import SEVERITY_RANK

ELIGIBLE_ALERT_ROLES = PROJECT_ADMIN_ROLES


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _parse_json_list(raw: str | None) -> list[Any]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return parsed
    except Exception:
        pass
    return []


def serialize_proactive_alert(row: ProactiveAlert) -> dict[str, Any]:
    return {
        "id": row.id,
        "organization_id": row.organization_id,
        "project_id": row.project_id,
        "recipient_user_id": row.recipient_user_id,
        "risk_id": row.risk_id,
        "trigger_type": row.trigger_type,
        "severity": row.severity,
        "status": row.status,
        "title": row.title,
        "message": row.message,
        "evidence_refs": _parse_json_list(row.evidence_refs_json),
        "idempotency_key": row.idempotency_key,
        "resolution_reason": row.resolution_reason,
        "acknowledged_at": row.acknowledged_at,
        "resolved_at": row.resolved_at,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def evaluate_proactive_alerts(
    db: Session,
    *,
    organization_id: str,
    project_id: str,
    unresolved_threshold_days: int = 14,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Generate recipient-scoped proactive alerts from ProjectRisk state with idempotency and auto-resolution."""
    ref_now = _ensure_utc(now) or datetime.now(UTC)

    # Strictly exclude incoming_member and viewer from project-wide proactive risk alerts
    members = list(
        db.scalars(
            select(ProjectMember).where(
                ProjectMember.organization_id == organization_id,
                ProjectMember.project_id == project_id,
                ProjectMember.role.in_(ELIGIBLE_ALERT_ROLES),
            )
        ).all()
    )
    recipient_ids = sorted({m.user_id for m in members})

    all_risks = list(
        db.scalars(
            select(ProjectRisk).where(
                ProjectRisk.organization_id == organization_id,
                ProjectRisk.project_id == project_id,
            )
        ).all()
    )
    risks_by_id = {r.id: r for r in all_risks}
    open_risks = [r for r in all_risks if r.status == "open"]

    existing_alerts = list(
        db.scalars(
            select(ProactiveAlert).where(
                ProactiveAlert.organization_id == organization_id,
                ProactiveAlert.project_id == project_id,
            )
        ).all()
    )
    existing_by_key = {(a.recipient_user_id, a.idempotency_key): a for a in existing_alerts}

    created_count = 0
    resolved_count = 0
    expired_count = 0

    threshold_cutoff = ref_now - timedelta(days=unresolved_threshold_days)

    for risk in open_risks:
        trigger_type: str | None = None
        first_dt = _ensure_utc(risk.first_detected_at)
        if risk.severity == "critical":
            trigger_type = "new_critical_risk"
        elif risk.risk_type in {"incomplete_handover_coverage", "unclear_handover_ownership"}:
            trigger_type = "incomplete_handover"
        elif risk.severity == "high":
            trigger_type = "new_high_risk"
        elif first_dt and first_dt < threshold_cutoff:
            trigger_type = "unresolved_threshold"

        if trigger_type is None:
            continue

        for uid in recipient_ids:
            idem_key = f"alert:{trigger_type}:{risk.id}:{uid}"[:160]
            existing = existing_by_key.get((uid, idem_key))
            if existing is not None:
                # Reopen only if it had been resolved earlier and the risk is open again
                if existing.status == "resolved":
                    reappear_key = f"alert:reappeared_risk:{risk.id}:{uid}"[:160]
                    if (uid, reappear_key) not in existing_by_key:
                        alert = ProactiveAlert(
                            id=str(uuid.uuid4()),
                            organization_id=organization_id,
                            project_id=project_id,
                            recipient_user_id=uid,
                            risk_id=risk.id,
                            trigger_type="reappeared_risk",
                            severity=risk.severity,
                            status="new",
                            title=f"Reappeared {risk.severity} risk: {risk.title}"[:300],
                            message=risk.explanation,
                            evidence_refs_json=risk.evidence_refs_json,
                            idempotency_key=reappear_key,
                            created_at=ref_now,
                            updated_at=ref_now,
                        )
                        db.add(alert)
                        existing_by_key[(uid, reappear_key)] = alert
                        create_notification(
                            db,
                            organization_id=organization_id,
                            recipient_user_id=uid,
                            event_type="proactive_risk_alert",
                            resource_type="project_risk",
                            resource_id=risk.id,
                            message=f"[{risk.severity.upper()}] {risk.title}"[:500],
                            project_id=project_id,
                            idempotency_key=reappear_key[:128],
                        )
                        created_count += 1
                continue

            alert = ProactiveAlert(
                id=str(uuid.uuid4()),
                organization_id=organization_id,
                project_id=project_id,
                recipient_user_id=uid,
                risk_id=risk.id,
                trigger_type=trigger_type,
                severity=risk.severity,
                status="new",
                title=f"[{risk.severity.upper()}] {risk.title}"[:300],
                message=risk.explanation,
                evidence_refs_json=risk.evidence_refs_json,
                idempotency_key=idem_key,
                created_at=ref_now,
                updated_at=ref_now,
            )
            db.add(alert)
            existing_by_key[(uid, idem_key)] = alert
            create_notification(
                db,
                organization_id=organization_id,
                recipient_user_id=uid,
                event_type="proactive_risk_alert",
                resource_type="project_risk",
                resource_id=risk.id,
                message=f"[{risk.severity.upper()}] {risk.title}"[:500],
                project_id=project_id,
                idempotency_key=idem_key[:128],
            )
            created_count += 1

    # Auto-resolve alerts whose linked risk is now resolved, and expire old unacknowledged alerts
    expire_cutoff = ref_now - timedelta(days=30)
    for alert in existing_alerts:
        if alert.status in {"new", "acknowledged"} and alert.risk_id:
            linked_risk = risks_by_id.get(alert.risk_id)
            if linked_risk is not None and linked_risk.status == "resolved":
                alert.status = "resolved"
                alert.resolution_reason = "underlying_risk_resolved"
                alert.resolved_at = ref_now
                alert.updated_at = ref_now
                resolved_count += 1
                continue
        created_dt = _ensure_utc(alert.created_at)
        if alert.status == "new" and created_dt and created_dt < expire_cutoff:
            alert.status = "expired"
            alert.resolution_reason = "expired_unacknowledged"
            alert.updated_at = ref_now
            expired_count += 1

    db.flush()
    return {
        "evaluated_at": ref_now,
        "created_count": created_count,
        "resolved_count": resolved_count,
        "expired_count": expired_count,
    }


def list_proactive_alerts(
    db: Session,
    *,
    organization_id: str,
    project_id: str,
    recipient_user_id: str,
    status: str | None = None,
    severity: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    stmt = select(ProactiveAlert).where(
        ProactiveAlert.organization_id == organization_id,
        ProactiveAlert.project_id == project_id,
        ProactiveAlert.recipient_user_id == recipient_user_id,
    )
    if status:
        stmt = stmt.where(ProactiveAlert.status == status)
    if severity:
        stmt = stmt.where(ProactiveAlert.severity == severity)

    rows = list(db.scalars(stmt).all())
    status_order = {"new": 0, "acknowledged": 1, "resolved": 2, "dismissed": 3, "expired": 4}
    rows.sort(
        key=lambda a: (
            status_order.get(a.status, 9),
            -SEVERITY_RANK.get(a.severity, 0),
            a.idempotency_key,
        )
    )
    total = len(rows)
    sliced = rows[offset : offset + limit]
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "unread_count": sum(1 for a in rows if a.status == "new"),
        "items": [serialize_proactive_alert(a) for a in sliced],
    }


def update_proactive_alert_status(
    db: Session,
    *,
    organization_id: str,
    project_id: str,
    alert_id: str,
    recipient_user_id: str,
    action: str,
    resolution_reason: str | None = None,
) -> ProactiveAlert | None:
    alert = db.scalar(
        select(ProactiveAlert).where(
            ProactiveAlert.id == alert_id,
            ProactiveAlert.organization_id == organization_id,
            ProactiveAlert.project_id == project_id,
            ProactiveAlert.recipient_user_id == recipient_user_id,
        )
    )
    if alert is None:
        return None
    now = datetime.now(UTC)
    if action == "acknowledge":
        alert.status = "acknowledged"
        alert.acknowledged_at = now
    elif action == "dismiss":
        alert.status = "dismissed"
        alert.resolution_reason = resolution_reason or "dismissed_by_recipient"
        alert.resolved_at = now
    elif action == "resolve":
        alert.status = "resolved"
        alert.resolution_reason = resolution_reason or "resolved_by_recipient"
        alert.resolved_at = now
    alert.updated_at = now
    db.flush()
    return alert
