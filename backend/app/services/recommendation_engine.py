"""Part 19.4: Evidence-Backed Recommendations Engine."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.knowledge import ProjectRecommendation, ProjectRisk
from backend.app.services.risk_engine import (
    CATEGORY_ORDER,
    SEVERITY_RANK,
    _recommended_action_for_signal,
)


def _rec_title_for_risk(risk: ProjectRisk) -> str:
    prefix_map = {
        "unassigned_active_task": "Assign owner to task",
        "unowned_critical_component": "Assign owner to component",
        "unowned_module": "Assign owner to module",
        "undocumented_hotspot": "Document code hotspot",
        "large_unlinked_change": "Link large commit to task or decision",
        "migration_without_decision": "Record decision for database migration",
        "security_change_without_decision": "Document security-sensitive change",
        "single_member_concentration": "Distribute technical knowledge",
        "unclear_handover_ownership": "Clarify handover ownership",
        "decision_without_supporting_sources": "Attach evidence to decision",
        "unresolved_open_question": "Resolve open project question",
        "fact_without_source_evidence": "Verify knowledge fact source",
        "insufficient_area_documentation": "Document project components",
        "incomplete_handover_coverage": "Complete handover item coverage",
        "stale_decision": "Review stale technical decision",
        "stale_documentation": "Review stale documentation",
        "stale_knowledge_fact": "Re-verify stale knowledge fact",
        "contradictory_knowledge_facts": "Reconcile conflicting knowledge fact",
        "pending_correction_request": "Review pending correction request",
        "unverified_ai_claims": "Verify AI-extracted claim",
        "conflicting_decisions": "Resolve conflicting accepted decisions",
        "insufficient_evidence": "Add initial project documentation or repository",
    }
    prefix = prefix_map.get(risk.risk_type, "Address project risk")
    label = risk.affected_entity_label or risk.title
    return f"{prefix}: {label}"[:280]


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


def serialize_recommendation(row: ProjectRecommendation) -> dict[str, Any]:
    return {
        "id": row.id,
        "organization_id": row.organization_id,
        "project_id": row.project_id,
        "recommendation_key": row.recommendation_key,
        "category": row.category,
        "priority": row.priority,
        "title": row.title,
        "explanation": row.explanation,
        "suggested_action": row.suggested_action,
        "supporting_risk_ids": _parse_json_list(row.supporting_risk_ids_json),
        "evidence_refs": _parse_json_list(row.evidence_refs_json),
        "affected_entities": _parse_json_list(row.affected_entities_json),
        "evidence_strength": row.evidence_strength,
        "status": row.status,
        "generation_mode": row.generation_mode,
        "invalidation_condition": row.invalidation_condition,
        "acted_by_user_id": row.acted_by_user_id,
        "acted_at": row.acted_at,
        "expires_at": row.expires_at,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def generate_project_recommendations(
    db: Session,
    *,
    organization_id: str,
    project_id: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Generate deterministic evidence-backed recommendations from open ProjectRisk rows."""
    ref_now = now or datetime.now(UTC)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=UTC)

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

    existing_recs = list(
        db.scalars(
            select(ProjectRecommendation).where(
                ProjectRecommendation.organization_id == organization_id,
                ProjectRecommendation.project_id == project_id,
            )
        ).all()
    )
    existing_by_key = {rec.recommendation_key: rec for rec in existing_recs}

    created_count = 0
    updated_count = 0
    expired_count = 0

    for risk in open_risks:
        ev_refs = _parse_json_list(risk.evidence_refs_json)
        if not ev_refs:
            continue  # Never generate recommendations without traceable evidence

        rec_key = f"rec:{risk.risk_key}"[:200]
        title = _rec_title_for_risk(risk)
        suggested_action = _recommended_action_for_signal(risk.risk_type)
        affected_entities = [
            {
                "type": risk.affected_entity_type,
                "id": risk.affected_entity_id,
                "label": risk.affected_entity_label,
            }
        ]
        existing = existing_by_key.get(rec_key)
        if existing is None:
            db.add(
                ProjectRecommendation(
                    id=str(uuid.uuid4()),
                    organization_id=organization_id,
                    project_id=project_id,
                    recommendation_key=rec_key,
                    category=risk.risk_category,
                    priority=risk.severity,
                    title=title,
                    explanation=risk.explanation,
                    suggested_action=suggested_action,
                    supporting_risk_ids_json=json.dumps([risk.id]),
                    evidence_refs_json=json.dumps(ev_refs),
                    affected_entities_json=json.dumps(affected_entities),
                    evidence_strength=risk.evidence_strength,
                    status="open",
                    generation_mode="deterministic",
                    invalidation_condition="underlying_risk_resolved",
                    expires_at=ref_now + timedelta(days=30),
                    created_at=ref_now,
                    updated_at=ref_now,
                )
            )
            created_count += 1
        else:
            existing.category = risk.risk_category
            existing.priority = risk.severity
            existing.title = title
            existing.explanation = risk.explanation
            existing.suggested_action = suggested_action
            existing.supporting_risk_ids_json = json.dumps([risk.id])
            existing.evidence_refs_json = json.dumps(ev_refs)
            existing.affected_entities_json = json.dumps(affected_entities)
            existing.evidence_strength = risk.evidence_strength
            if existing.status == "expired":
                existing.status = "open"
            existing.updated_at = ref_now
            updated_count += 1

    # Invalidate / expire recommendations whose underlying risks have all been resolved
    for rec in existing_recs:
        if rec.status not in {"open", "accepted"}:
            continue
        risk_ids = _parse_json_list(rec.supporting_risk_ids_json)
        if not risk_ids:
            continue
        any_still_open = any(
            (rid in risks_by_id and risks_by_id[rid].status == "open") for rid in risk_ids
        )
        if not any_still_open:
            rec.status = "expired"
            rec.updated_at = ref_now
            expired_count += 1

    db.flush()
    listed = list_project_recommendations(
        db,
        organization_id=organization_id,
        project_id=project_id,
        limit=200,
        offset=0,
    )
    return {
        "generated_at": ref_now,
        "created_count": created_count,
        "updated_count": updated_count,
        "expired_count": expired_count,
        "items": listed["items"],
    }


def list_project_recommendations(
    db: Session,
    *,
    organization_id: str,
    project_id: str,
    status: str | None = None,
    priority: str | None = None,
    category: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    stmt = select(ProjectRecommendation).where(
        ProjectRecommendation.organization_id == organization_id,
        ProjectRecommendation.project_id == project_id,
    )
    if status:
        stmt = stmt.where(ProjectRecommendation.status == status)
    if priority:
        stmt = stmt.where(ProjectRecommendation.priority == priority)
    if category:
        stmt = stmt.where(ProjectRecommendation.category == category)

    rows = list(db.scalars(stmt).all())
    status_order = {"open": 0, "accepted": 1, "completed": 2, "dismissed": 3, "expired": 4, "superseded": 5}
    rows.sort(
        key=lambda r: (
            status_order.get(r.status, 9),
            -SEVERITY_RANK.get(r.priority, 0),
            CATEGORY_ORDER.get(r.category, 99),
            r.recommendation_key,
        )
    )
    total = len(rows)
    sliced = rows[offset : offset + limit]
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [serialize_recommendation(r) for r in sliced],
    }


def update_recommendation_status(
    db: Session,
    *,
    organization_id: str,
    project_id: str,
    recommendation_id: str,
    action: str,
    actor_user_id: str,
) -> ProjectRecommendation | None:
    rec = db.scalar(
        select(ProjectRecommendation).where(
            ProjectRecommendation.id == recommendation_id,
            ProjectRecommendation.organization_id == organization_id,
            ProjectRecommendation.project_id == project_id,
        )
    )
    if rec is None:
        return None
    action_to_status = {
        "accept": "accepted",
        "dismiss": "dismissed",
        "complete": "completed",
        "reopen": "open",
    }
    new_status = action_to_status[action]
    now = datetime.now(UTC)
    rec.status = new_status
    rec.acted_by_user_id = actor_user_id
    rec.acted_at = now
    rec.updated_at = now
    db.flush()
    return rec
