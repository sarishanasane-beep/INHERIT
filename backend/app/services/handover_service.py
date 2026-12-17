"""Handover Engine, Member Knowledge Cards, Scoped Access, and Incoming Onboarding service."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.errors import ConflictError, ForbiddenError, ValidationDomainError
from backend.app.models.collaboration import Task, TaskHistory
from backend.app.models.handover import (
    Handover,
    HandoverAccessGrant,
    HandoverAcknowledgement,
    HandoverApproval,
    HandoverItem,
    HandoverVersion,
)
from backend.app.models.knowledge import MemberKnowledgeCard
from backend.app.models.tenancy import ProjectMember
from backend.app.repositories.tenant import get_scoped_or_404
from backend.app.schemas.api import HandoverDispositionInput, HandoverTaskTransferItem
from backend.app.security.rbac import PROJECT_ADMIN_ROLES, PROJECT_STANDARD_ROLES, has_active_handover_grant
from backend.app.services.audit import create_notification, record_audit_log
from backend.app.services.handover_intelligence import (
    assemble_member_knowledge_card_data,
    build_onboarding_plan,
    compile_handover_intelligence_pack,
)

DEFAULT_HANDOVER_SCOPE: dict[str, bool] = {
    "handover_overview": True,
    "tasks": True,
    "decisions": True,
    "documents": True,
    "github": True,
    "assistant_qna": True,
    "exclude_private_conversations": True,
}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _normalize_grant_scope(raw_scope: dict[str, bool] | None) -> dict[str, bool]:
    scope = dict(DEFAULT_HANDOVER_SCOPE)
    if raw_scope:
        for k in ("handover_overview", "tasks", "decisions", "documents", "github", "assistant_qna"):
            if k in raw_scope:
                scope[k] = bool(raw_scope[k])
    # Private conversations must NEVER be exposed through handover scope.
    scope["exclude_private_conversations"] = True
    return scope


def _verify_project_member_user(
    db: Session,
    organization_id: str,
    project_id: str,
    user_id: str,
    label: str,
) -> ProjectMember:
    member = db.scalar(
        select(ProjectMember).where(
            ProjectMember.organization_id == organization_id,
            ProjectMember.project_id == project_id,
            ProjectMember.user_id == user_id,
        )
    )
    if member is None:
        raise ValidationDomainError(f"{label} is not an authorized member of this project.")
    return member


def _notify_project_reviewers(
    db: Session,
    organization_id: str,
    project_id: str,
    handover: Handover,
    *,
    event_type: str,
    message: str,
    idem_prefix: str,
    exclude_user_id: str | None = None,
) -> None:
    recipients: set[str] = set()
    if handover.reviewer_user_id:
        recipients.add(handover.reviewer_user_id)
    admins = db.scalars(
        select(ProjectMember.user_id).where(
            ProjectMember.organization_id == organization_id,
            ProjectMember.project_id == project_id,
            ProjectMember.role.in_(PROJECT_ADMIN_ROLES),
        )
    ).all()
    for uid in admins:
        recipients.add(uid)
    for uid in sorted(recipients):
        if uid == exclude_user_id:
            continue
        create_notification(
            db,
            organization_id,
            uid,
            event_type,
            "handover",
            handover.id,
            message,
            project_id=project_id,
            idempotency_key=f"{idem_prefix}:{uid}",
        )


def build_or_refresh_member_card(
    db: Session,
    organization_id: str,
    project_id: str,
    target_user_id: str,
) -> MemberKnowledgeCard:
    """Assemble and persist an authorized, evidence-backed member knowledge card."""
    card = db.scalar(
        select(MemberKnowledgeCard).where(
            MemberKnowledgeCard.organization_id == organization_id,
            MemberKnowledgeCard.project_id == project_id,
            MemberKnowledgeCard.user_id == target_user_id,
        )
    )
    if card is None:
        card = MemberKnowledgeCard(
            organization_id=organization_id,
            project_id=project_id,
            user_id=target_user_id,
        )
        db.add(card)

    payload = assemble_member_knowledge_card_data(
        db,
        organization_id,
        project_id,
        target_user_id,
        dispute_notes=card.dispute_notes,
    )
    card.responsibilities_json = json.dumps(payload["responsibilities"])
    card.owned_components_json = json.dumps(payload["owned_components"])
    card.open_work_json = json.dumps(payload["open_work"])
    card.supporting_source_ids_json = json.dumps(payload["supporting_source_ids"])
    card.card_payload_json = json.dumps(payload)
    card.last_refreshed_at = _utcnow()
    db.flush()
    return card


def flag_member_card_dispute(
    db: Session,
    organization_id: str,
    project_id: str,
    target_user_id: str,
    actor_user_id: str,
    dispute_notes: str,
) -> MemberKnowledgeCard:
    """Record a human dispute or clarification note on a member knowledge card."""
    card = build_or_refresh_member_card(db, organization_id, project_id, target_user_id)
    cleaned = dispute_notes.strip()
    card.dispute_notes = cleaned
    payload = json.loads(card.card_payload_json or "{}")
    if isinstance(payload, dict):
        payload["dispute_notes"] = cleaned
        card.card_payload_json = json.dumps(payload)
    record_audit_log(
        db,
        organization_id,
        actor_user_id,
        "member_card.dispute_recorded",
        "member_knowledge_card",
        card.id,
        project_id=project_id,
        metadata={"target_user_id": target_user_id},
    )
    db.flush()
    return card


def _create_items_for_version(
    db: Session,
    *,
    organization_id: str,
    project_id: str,
    version: HandoverVersion,
    scoped_tasks: list[Task],
    dispositions: list[HandoverDispositionInput],
    prior_items_by_task: dict[str, HandoverItem] | None,
    actor_user_id: str,
) -> list[HandoverItem]:
    disp_map = {d.task_id: d for d in dispositions}
    valid_task_ids = {t.id for t in scoped_tasks}
    extra_tasks: list[Task] = []
    for task_id in disp_map:
        if task_id not in valid_task_ids:
            extra = get_scoped_or_404(
                db, Task, task_id, organization_id, project_id, f"Task '{task_id}' not found in project."
            )
            extra_tasks.append(extra)
            valid_task_ids.add(task_id)

    created_items: list[HandoverItem] = []
    prior_map = prior_items_by_task or {}
    for t in [*scoped_tasks, *extra_tasks]:
        override = disp_map.get(t.id)
        prior = prior_map.get(t.id)
        proposed_owner = (
            override.proposed_owner_user_id
            if override and override.proposed_owner_user_id is not None
            else (prior.proposed_owner_user_id if prior else None)
        )
        if proposed_owner:
            _verify_project_member_user(
                db, organization_id, project_id, proposed_owner, "Proposed task owner"
            )
        next_action = (
            override.required_next_action.strip()
            if override and override.required_next_action.strip()
            else (prior.required_next_action if prior else "")
        )
        item = HandoverItem(
            organization_id=organization_id,
            project_id=project_id,
            handover_version_id=version.id,
            task_id=t.id,
            task_status_snapshot=t.status,
            disposition=override.disposition.value
            if override
            else (prior.disposition if prior else ("blocked" if t.status == "blocked" else "continue_as_is")),
            rationale=(
                override.rationale.strip()
                if override and override.rationale.strip()
                else (prior.rationale if prior else "Initial suggested disposition; human review required.")
            ),
            decided_by_user_id=actor_user_id,
            proposed_owner_user_id=proposed_owner,
            ownership_confirmed=False,
            required_next_action=next_action,
            supporting_source_ids_json=json.dumps([t.id]),
        )
        db.add(item)
        created_items.append(item)
    db.flush()
    return created_items


def create_handover_with_initial_version(
    db: Session,
    organization_id: str,
    project_id: str,
    departing_user_id: str,
    created_by_user_id: str,
    title: str,
    *,
    handover_reason: str = "leaving_project",
    expected_transition_date: datetime | None = None,
    incoming_user_id: str | None = None,
    reviewer_user_id: str | None = None,
    relevant_responsibilities: list[str] | None = None,
    initiator_notes: str = "",
    defer_generation: bool = False,
) -> tuple[Handover, HandoverVersion]:
    """Create a Handover and initial v1 draft (or queue async draft generation)."""
    _verify_project_member_user(db, organization_id, project_id, departing_user_id, "Departing user")
    if incoming_user_id:
        if incoming_user_id == departing_user_id:
            raise ValidationDomainError("Incoming member cannot be the departing user.")
        _verify_project_member_user(db, organization_id, project_id, incoming_user_id, "Incoming user")
    if reviewer_user_id:
        _verify_project_member_user(db, organization_id, project_id, reviewer_user_id, "Reviewer")

    handover = Handover(
        organization_id=organization_id,
        project_id=project_id,
        departing_user_id=departing_user_id,
        created_by_user_id=created_by_user_id,
        title=title,
        handover_reason=handover_reason,
        expected_transition_date=expected_transition_date,
        incoming_user_id=incoming_user_id,
        reviewer_user_id=reviewer_user_id,
        relevant_responsibilities_json=json.dumps([r.strip() for r in (relevant_responsibilities or []) if r.strip()]),
        initiator_notes=initiator_notes.strip(),
        current_version_number=1,
        status="draft",
    )
    db.add(handover)
    db.flush()

    if defer_generation:
        snapshot = {
            "project_context": "Pending background handover evidence pack generation.",
            "responsibilities": list(relevant_responsibilities or []),
            "current_tasks": [],
            "decisions": [],
            "open_questions": [],
            "known_problems": [],
            "validated_facts": [],
            "missing_knowledge": ["Handover draft generation is queued."],
            "notes": initiator_notes.strip(),
            "sections": {},
            "abstained_areas": ["Queued for worker generation."],
        }
        source_ids: list[str] = []
        scoped_tasks: list[Task] = []
    else:
        snapshot, source_ids, scoped_tasks = compile_handover_intelligence_pack(
            db,
            organization_id,
            project_id,
            departing_user_id,
            handover_reason=handover_reason,
            expected_transition_date=expected_transition_date,
            relevant_responsibilities=relevant_responsibilities,
            notes=initiator_notes.strip(),
        )

    version = HandoverVersion(
        organization_id=organization_id,
        project_id=project_id,
        handover_id=handover.id,
        version_number=1,
        content_json=json.dumps(snapshot),
        sources_json=json.dumps(source_ids),
        prompt_version="deterministic-v2",
        model_id="none",
        status="draft",
        is_immutable=False,
        change_summary="Initial generated handover draft." if not defer_generation else "Queued initial handover draft.",
    )
    db.add(version)
    db.flush()

    items = _create_items_for_version(
        db,
        organization_id=organization_id,
        project_id=project_id,
        version=version,
        scoped_tasks=scoped_tasks,
        dispositions=[],
        prior_items_by_task=None,
        actor_user_id=created_by_user_id,
    )
    if not defer_generation:
        plan = build_onboarding_plan(
            db,
            organization_id,
            project_id,
            handover,
            version,
            items,
            incoming_user_id or departing_user_id,
            "incoming_member" if incoming_user_id else "member",
        )
        version.onboarding_plan_json = json.dumps(plan)

    if departing_user_id != created_by_user_id:
        create_notification(
            db,
            organization_id,
            departing_user_id,
            "handover_initiated",
            "handover",
            handover.id,
            f"A handover ('{handover.title}') has been initiated for your project role transition.",
            project_id=project_id,
            idempotency_key=f"ho_init:{handover.id}:{departing_user_id}",
        )
    if reviewer_user_id and reviewer_user_id != created_by_user_id:
        create_notification(
            db,
            organization_id,
            reviewer_user_id,
            "handover_initiated",
            "handover",
            handover.id,
            f"You were designated reviewer for handover '{handover.title}'.",
            project_id=project_id,
            idempotency_key=f"ho_init_rev:{handover.id}:{reviewer_user_id}",
        )
    if incoming_user_id and incoming_user_id != created_by_user_id:
        create_notification(
            db,
            organization_id,
            incoming_user_id,
            "handover_incoming_assigned",
            "handover",
            handover.id,
            f"You are listed as incoming member for draft handover '{handover.title}'.",
            project_id=project_id,
            idempotency_key=f"ho_inc:{handover.id}:{incoming_user_id}",
        )
    if not defer_generation:
        create_notification(
            db,
            organization_id,
            departing_user_id,
            "handover_draft_generated",
            "handover",
            handover.id,
            f"Evidence-backed draft v1 generated for handover '{handover.title}'.",
            project_id=project_id,
            idempotency_key=f"ho_gen:{version.id}:{departing_user_id}",
        )

    record_audit_log(
        db,
        organization_id,
        created_by_user_id,
        "handover.created",
        "handover",
        handover.id,
        project_id=project_id,
        metadata={
            "version": 1,
            "departing_user_id": departing_user_id,
            "handover_reason": handover_reason,
            "incoming_user_id": incoming_user_id,
            "reviewer_user_id": reviewer_user_id,
        },
    )
    return handover, version


def create_new_handover_version(
    db: Session,
    organization_id: str,
    project_id: str,
    handover_id: str,
    actor_user_id: str,
    change_summary: str,
    notes: str,
    dispositions: list[HandoverDispositionInput],
    *,
    flagged_claims: list[str] | None = None,
    clarifications: list[str] | None = None,
) -> HandoverVersion:
    """Create a new mutable draft version without mutating any previously approved/published snapshot."""
    handover = get_scoped_or_404(
        db, Handover, handover_id, organization_id, project_id, "Handover not found."
    )
    prior_versions = list(
        db.scalars(
            select(HandoverVersion)
            .where(
                HandoverVersion.organization_id == organization_id,
                HandoverVersion.project_id == project_id,
                HandoverVersion.handover_id == handover.id,
            )
            .order_by(HandoverVersion.version_number.desc())
        ).all()
    )

    latest_prior = prior_versions[0] if prior_versions else None
    prior_items_by_task: dict[str, HandoverItem] = {}
    if latest_prior is not None:
        for pit in db.scalars(
            select(HandoverItem).where(HandoverItem.handover_version_id == latest_prior.id)
        ).all():
            prior_items_by_task[pit.task_id] = pit

    was_approved_or_published = any(
        pv.status in {"approved", "approved_without_departing_member", "published"}
        for pv in prior_versions
    )
    for pv in prior_versions:
        if pv.status in {"draft", "generated", "under_review", "changes_requested", "awaiting_project_approval"}:
            pv.status = "superseded"

    next_ver = handover.current_version_number + 1
    handover.current_version_number = next_ver
    handover.status = "draft"

    rel_resps = json.loads(handover.relevant_responsibilities_json or "[]")
    snapshot, source_ids, scoped_tasks = compile_handover_intelligence_pack(
        db,
        organization_id,
        project_id,
        handover.departing_user_id,
        handover_reason=handover.handover_reason,
        expected_transition_date=handover.expected_transition_date,
        relevant_responsibilities=rel_resps if isinstance(rel_resps, list) else [],
        notes=notes,
        flagged_claims=flagged_claims,
        clarifications=clarifications,
        existing_items_by_task_id=prior_items_by_task,
    )
    version = HandoverVersion(
        organization_id=organization_id,
        project_id=project_id,
        handover_id=handover.id,
        version_number=next_ver,
        content_json=json.dumps(snapshot),
        sources_json=json.dumps(source_ids),
        prompt_version="deterministic-v2",
        model_id="none",
        status="draft",
        is_immutable=False,
        change_summary=change_summary,
    )
    db.add(version)
    db.flush()

    created_items = _create_items_for_version(
        db,
        organization_id=organization_id,
        project_id=project_id,
        version=version,
        scoped_tasks=scoped_tasks,
        dispositions=dispositions,
        prior_items_by_task=prior_items_by_task,
        actor_user_id=actor_user_id,
    )
    plan = build_onboarding_plan(
        db,
        organization_id,
        project_id,
        handover,
        version,
        created_items,
        handover.incoming_user_id or handover.departing_user_id,
        "incoming_member" if handover.incoming_user_id else "member",
    )
    version.onboarding_plan_json = json.dumps(plan)

    if was_approved_or_published and handover.incoming_user_id:
        create_notification(
            db,
            organization_id,
            handover.incoming_user_id,
            "handover_superseded",
            "handover",
            handover.id,
            f"A new draft v{next_ver} was created for handover '{handover.title}'; previous approval does not auto-approve v{next_ver}.",
            project_id=project_id,
            idempotency_key=f"ho_superseded:{version.id}:{handover.incoming_user_id}",
        )

    record_audit_log(
        db,
        organization_id,
        actor_user_id,
        "handover.version_created",
        "handover_version",
        version.id,
        project_id=project_id,
        metadata={"handover_id": handover.id, "version_number": next_ver},
    )
    return version


def regenerate_handover_pack(
    db: Session,
    organization_id: str,
    project_id: str,
    handover_id: str,
    actor_user_id: str,
    notes: str = "",
) -> HandoverVersion:
    """Refresh/regenerate evidence pack safely (in place if initial draft, or new version if locked)."""
    handover = get_scoped_or_404(
        db, Handover, handover_id, organization_id, project_id, "Handover not found."
    )
    latest = db.scalar(
        select(HandoverVersion)
        .where(
            HandoverVersion.organization_id == organization_id,
            HandoverVersion.project_id == project_id,
            HandoverVersion.handover_id == handover.id,
            HandoverVersion.version_number == handover.current_version_number,
        )
    )
    if latest is not None and not latest.is_immutable and latest.status in {"draft", "generated"}:
        prior_items = {
            it.task_id: it
            for it in db.scalars(
                select(HandoverItem).where(HandoverItem.handover_version_id == latest.id)
            ).all()
        }
        rel_resps = json.loads(handover.relevant_responsibilities_json or "[]")
        snapshot, source_ids, scoped_tasks = compile_handover_intelligence_pack(
            db,
            organization_id,
            project_id,
            handover.departing_user_id,
            handover_reason=handover.handover_reason,
            expected_transition_date=handover.expected_transition_date,
            relevant_responsibilities=rel_resps if isinstance(rel_resps, list) else [],
            notes=notes or handover.initiator_notes,
            existing_items_by_task_id=prior_items,
        )
        latest.content_json = json.dumps(snapshot)
        latest.sources_json = json.dumps(source_ids)
        latest.status = "generated"
        handover.status = "generated"
        missing_tasks = [t for t in scoped_tasks if t.id not in prior_items]
        extra_items = _create_items_for_version(
            db,
            organization_id=organization_id,
            project_id=project_id,
            version=latest,
            scoped_tasks=missing_tasks,
            dispositions=[],
            prior_items_by_task=prior_items,
            actor_user_id=actor_user_id,
        )
        all_items = [*prior_items.values(), *extra_items]
        plan = build_onboarding_plan(
            db,
            organization_id,
            project_id,
            handover,
            latest,
            all_items,
            handover.incoming_user_id or handover.departing_user_id,
            "incoming_member" if handover.incoming_user_id else "member",
        )
        latest.onboarding_plan_json = json.dumps(plan)
        create_notification(
            db,
            organization_id,
            handover.departing_user_id,
            "handover_draft_generated",
            "handover",
            handover.id,
            f"Handover evidence pack generated for '{handover.title}' (v{latest.version_number}).",
            project_id=project_id,
            idempotency_key=f"ho_gen:{latest.id}:{handover.departing_user_id}",
        )
        db.flush()
        return latest

    return create_new_handover_version(
        db=db,
        organization_id=organization_id,
        project_id=project_id,
        handover_id=handover_id,
        actor_user_id=actor_user_id,
        change_summary="Regenerated evidence-backed handover pack.",
        notes=notes or handover.initiator_notes,
        dispositions=[],
    )


def submit_handover_for_review(
    db: Session,
    organization_id: str,
    project_id: str,
    handover_id: str,
    handover_version_id: str,
    actor_user_id: str,
    review_notes: str = "",
) -> HandoverVersion:
    """Submit a non-immutable handover version for explicit reviewer inspection."""
    handover = get_scoped_or_404(
        db, Handover, handover_id, organization_id, project_id, "Handover not found."
    )
    version = get_scoped_or_404(
        db, HandoverVersion, handover_version_id, organization_id, project_id, "Handover version not found."
    )
    if version.handover_id != handover.id:
        raise ValidationDomainError("Version does not belong to the specified handover.")
    if version.is_immutable or version.status in {"superseded", "revoked"}:
        raise ConflictError(f"Cannot submit a {version.status} version for review.")
    if version.version_number != handover.current_version_number:
        raise ConflictError("Only the current handover version may be submitted for review.")

    version.status = "under_review"
    version.submitted_for_review_at = _utcnow()
    if review_notes:
        version.review_notes = review_notes
    handover.status = "under_review"

    _notify_project_reviewers(
        db,
        organization_id,
        project_id,
        handover,
        event_type="handover_review_requested",
        message=f"Handover '{handover.title}' (v{version.version_number}) is ready for review.",
        idem_prefix=f"ho_rev_req:{version.id}",
        exclude_user_id=actor_user_id,
    )
    record_audit_log(
        db,
        organization_id,
        actor_user_id,
        "handover.review_requested",
        "handover_version",
        version.id,
        project_id=project_id,
        metadata={"version_number": version.version_number},
    )
    return version


def request_handover_changes(
    db: Session,
    organization_id: str,
    project_id: str,
    handover_id: str,
    handover_version_id: str,
    reviewer: ProjectMember,
    review_notes: str,
) -> HandoverVersion:
    """Request revisions on an unapproved handover version with mandatory reviewer explanation."""
    handover = get_scoped_or_404(
        db, Handover, handover_id, organization_id, project_id, "Handover not found."
    )
    version = get_scoped_or_404(
        db, HandoverVersion, handover_version_id, organization_id, project_id, "Handover version not found."
    )
    if version.handover_id != handover.id:
        raise ValidationDomainError("Version does not belong to the specified handover.")
    if reviewer.role not in PROJECT_ADMIN_ROLES and reviewer.user_id != handover.reviewer_user_id:
        raise ForbiddenError("Only the designated reviewer or a project admin may request changes.")
    if version.is_immutable or version.status in {"superseded", "revoked", "approved", "published"}:
        raise ConflictError(f"Cannot request changes on a {version.status} version.")
    if not review_notes or not review_notes.strip():
        raise ValidationDomainError("Review notes explaining requested changes are required.")

    version.status = "changes_requested"
    version.review_notes = review_notes.strip()
    version.reviewed_by_user_id = reviewer.user_id
    handover.status = "changes_requested"

    for uid in {handover.departing_user_id, handover.created_by_user_id}:
        if uid != reviewer.user_id:
            create_notification(
                db,
                organization_id,
                uid,
                "handover_changes_requested",
                "handover",
                handover.id,
                f"Changes were requested on handover '{handover.title}' (v{version.version_number}).",
                project_id=project_id,
                idempotency_key=f"ho_chg:{version.id}:{uid}",
            )
    record_audit_log(
        db,
        organization_id,
        reviewer.user_id,
        "handover.changes_requested",
        "handover_version",
        version.id,
        project_id=project_id,
        metadata={"version_number": version.version_number},
    )
    return version


def approve_handover_version(
    db: Session,
    organization_id: str,
    project_id: str,
    handover_id: str,
    handover_version_id: str,
    approver: ProjectMember,
    approval_type: str,
    reason: str,
) -> HandoverApproval:
    """Approve one exact HandoverVersion and lock it immutable upon final approval."""
    handover = get_scoped_or_404(
        db, Handover, handover_id, organization_id, project_id, "Handover not found."
    )
    version = get_scoped_or_404(
        db,
        HandoverVersion,
        handover_version_id,
        organization_id,
        project_id,
        "Handover version not found.",
    )
    if version.handover_id != handover.id:
        raise ValidationDomainError("Version does not belong to the specified handover.")
    if version.status in {"revoked", "superseded"}:
        raise ConflictError(f"Cannot approve a {version.status} handover version.")
    if version.version_number != handover.current_version_number:
        raise ConflictError("Approvals apply only to the current handover version.")
    if version.is_immutable:
        raise ConflictError("Handover version is already locked after approval.")

    if approval_type == "departing_member":
        if approver.user_id != handover.departing_user_id:
            raise ForbiddenError("Only the departing member may record departing_member approval.")
    elif approval_type == "project_owner":
        if approver.role not in PROJECT_ADMIN_ROLES:
            raise ForbiddenError("Only project owner or authorized admin may approve.")
    elif approval_type == "approved_without_departing_member":
        if approver.role not in PROJECT_ADMIN_ROLES:
            raise ForbiddenError("Only project owner or authorized admin may override unavailable member.")
        if not reason or not reason.strip():
            raise ValidationDomainError(
                "A documented reason is mandatory for approved_without_departing_member."
            )
    else:
        raise ValidationDomainError("Invalid approval_type.")

    existing = db.scalar(
        select(HandoverApproval).where(
            HandoverApproval.handover_version_id == version.id,
            HandoverApproval.approval_type == approval_type,
        )
    )
    if existing is not None:
        raise ConflictError(f"Approval '{approval_type}' already recorded for this version.")

    approval = HandoverApproval(
        organization_id=organization_id,
        project_id=project_id,
        handover_id=handover.id,
        handover_version_id=version.id,
        approver_user_id=approver.user_id,
        approval_type=approval_type,
        reason=reason,
    )
    db.add(approval)
    db.flush()

    if approval_type == "approved_without_departing_member":
        version.status = "approved_without_departing_member"
        version.is_immutable = True
        handover.status = "approved_without_departing_member"
    elif approval_type == "project_owner":
        version.status = "approved"
        version.is_immutable = True
        handover.status = "approved"
    else:
        if version.status in {"draft", "generated", "under_review", "changes_requested"}:
            version.status = "awaiting_project_approval"
            handover.status = "awaiting_project_approval"

    if version.is_immutable:
        for uid in {handover.departing_user_id, handover.created_by_user_id, handover.incoming_user_id}:
            if uid and uid != approver.user_id:
                create_notification(
                    db,
                    organization_id,
                    uid,
                    "handover_approved",
                    "handover",
                    handover.id,
                    f"Handover '{handover.title}' (v{version.version_number}) approved ({version.status}).",
                    project_id=project_id,
                    idempotency_key=f"ho_app:{version.id}:{uid}",
                )

    record_audit_log(
        db,
        organization_id,
        approver.user_id,
        f"handover.{approval_type}",
        "handover_version",
        version.id,
        project_id=project_id,
        metadata={"handover_id": handover.id, "version_number": version.version_number},
    )
    return approval


def transfer_task_ownership_for_handover(
    db: Session,
    organization_id: str,
    project_id: str,
    handover_id: str,
    handover_version_id: str,
    actor_user_id: str,
    transfers: list[HandoverTaskTransferItem],
    confirm_reassignment: bool,
) -> list[dict[str, Any]]:
    """Explicitly confirm and apply task ownership transfer after handover approval."""
    if not confirm_reassignment:
        raise ValidationDomainError("Explicit human confirmation (confirm_reassignment=true) is required.")
    handover = get_scoped_or_404(
        db, Handover, handover_id, organization_id, project_id, "Handover not found."
    )
    version = get_scoped_or_404(
        db, HandoverVersion, handover_version_id, organization_id, project_id, "Handover version not found."
    )
    if version.handover_id != handover.id:
        raise ValidationDomainError("Version does not belong to the specified handover.")
    if version.status not in {"approved", "approved_without_departing_member", "published"}:
        raise ConflictError("Task ownership transfer requires an approved or published handover version.")

    transferred_records: list[dict[str, Any]] = []
    now = _utcnow()
    for tr in transfers:
        _verify_project_member_user(
            db, organization_id, project_id, tr.new_owner_user_id, "Target task owner"
        )
        task = get_scoped_or_404(
            db, Task, tr.task_id, organization_id, project_id, f"Task '{tr.task_id}' not found in project."
        )
        item = db.scalar(
            select(HandoverItem).where(
                HandoverItem.organization_id == organization_id,
                HandoverItem.project_id == project_id,
                HandoverItem.handover_version_id == version.id,
                HandoverItem.task_id == task.id,
            )
        )
        old_owner = task.assignee_user_id
        task.assignee_user_id = tr.new_owner_user_id
        if old_owner != tr.new_owner_user_id:
            db.add(
                TaskHistory(
                    organization_id=organization_id,
                    project_id=project_id,
                    task_id=task.id,
                    actor_user_id=actor_user_id,
                    field_name="assignee_user_id",
                    old_value=old_owner,
                    new_value=tr.new_owner_user_id,
                )
            )
        if item is not None:
            item.proposed_owner_user_id = tr.new_owner_user_id
            item.ownership_confirmed = True
            item.ownership_transferred_at = now

        if tr.new_owner_user_id != actor_user_id:
            create_notification(
                db,
                organization_id,
                tr.new_owner_user_id,
                "handover_incoming_assigned",
                "task",
                task.id,
                f"Task '{task.title}' ownership transferred to you via handover '{handover.title}'.",
                project_id=project_id,
                idempotency_key=f"ho_task_xfer:{version.id}:{task.id}:{tr.new_owner_user_id}",
            )
        record_audit_log(
            db,
            organization_id,
            actor_user_id,
            "handover.task_ownership_transferred",
            "task",
            task.id,
            project_id=project_id,
            metadata={
                "handover_id": handover.id,
                "handover_version_id": version.id,
                "old_owner_user_id": old_owner,
                "new_owner_user_id": tr.new_owner_user_id,
            },
        )
        transferred_records.append(
            {
                "task_id": task.id,
                "old_owner_user_id": old_owner,
                "new_owner_user_id": tr.new_owner_user_id,
                "ownership_confirmed": True,
            }
        )

    db.flush()
    return transferred_records


def publish_and_grant_handover(
    db: Session,
    organization_id: str,
    project_id: str,
    handover_id: str,
    handover_version_id: str,
    granter_user_id: str,
    grantee_user_id: str,
    expires_in_days: int,
    *,
    scope: dict[str, bool] | None = None,
) -> HandoverAccessGrant:
    """Publish an approved immutable handover version and grant scoped incoming-member access."""
    handover = get_scoped_or_404(
        db, Handover, handover_id, organization_id, project_id, "Handover not found."
    )
    version = get_scoped_or_404(
        db,
        HandoverVersion,
        handover_version_id,
        organization_id,
        project_id,
        "Handover version not found.",
    )
    if version.handover_id != handover.id:
        raise ValidationDomainError("Version does not belong to the specified handover.")
    if version.status not in {"approved", "approved_without_departing_member", "published"}:
        raise ConflictError(
            "Only an approved handover version may be published to incoming members."
        )
    grantee_member = _verify_project_member_user(
        db, organization_id, project_id, grantee_user_id, "Grantee"
    )

    version.status = "published"
    version.is_immutable = True
    handover.status = "published"
    if not handover.incoming_user_id:
        handover.incoming_user_id = grantee_user_id

    normalized_scope = _normalize_grant_scope(scope)
    now = _utcnow()
    expires_at = now + timedelta(days=expires_in_days)
    grant = HandoverAccessGrant(
        organization_id=organization_id,
        project_id=project_id,
        handover_id=handover.id,
        handover_version_id=version.id,
        grantee_user_id=grantee_user_id,
        granted_by_user_id=granter_user_id,
        expires_at=expires_at,
        scope_json=json.dumps(normalized_scope),
    )
    db.add(grant)
    db.flush()

    items = list(
        db.scalars(select(HandoverItem).where(HandoverItem.handover_version_id == version.id)).all()
    )
    plan = build_onboarding_plan(
        db,
        organization_id,
        project_id,
        handover,
        version,
        items,
        grantee_user_id,
        grantee_member.role,
    )
    version.onboarding_plan_json = json.dumps(plan)

    create_notification(
        db,
        organization_id,
        grantee_user_id,
        "handover_published",
        "handover",
        handover.id,
        f"You have been granted scoped access to handover '{handover.title}' (v{version.version_number}).",
        project_id=project_id,
        idempotency_key=f"ho_pub:{grant.id}:{grantee_user_id}",
    )
    create_notification(
        db,
        organization_id,
        grantee_user_id,
        "handover_onboarding_available",
        "handover",
        handover.id,
        f"Day 1 & Week 1 onboarding plan is ready for handover '{handover.title}'.",
        project_id=project_id,
        idempotency_key=f"ho_onb:{grant.id}:{grantee_user_id}",
    )
    if expires_in_days <= 2:
        grant.expiry_notified_at = now
        create_notification(
            db,
            organization_id,
            grantee_user_id,
            "handover_access_expiring",
            "handover_access_grant",
            grant.id,
            f"Your scoped handover access for '{handover.title}' expires in {expires_in_days} day(s).",
            project_id=project_id,
            idempotency_key=f"ho_exp:{grant.id}:{grantee_user_id}",
        )

    record_audit_log(
        db,
        organization_id,
        granter_user_id,
        "handover.access_granted",
        "handover_access_grant",
        grant.id,
        project_id=project_id,
        metadata={
            "grantee_user_id": grantee_user_id,
            "version_id": version.id,
            "expires_in_days": expires_in_days,
            "scope": normalized_scope,
        },
    )
    return grant


def check_and_notify_expiring_grants(
    db: Session,
    organization_id: str,
    project_id: str | None = None,
    *,
    within_hours: int = 48,
) -> int:
    """Idempotently notify grantees & admins for active grants expiring soon."""
    now = _utcnow()
    horizon = now + timedelta(hours=within_hours)
    stmt = select(HandoverAccessGrant).where(
        HandoverAccessGrant.organization_id == organization_id,
        HandoverAccessGrant.revoked_at.is_(None),
        HandoverAccessGrant.expiry_notified_at.is_(None),
        HandoverAccessGrant.expires_at.is_not(None),
    )
    if project_id:
        stmt = stmt.where(HandoverAccessGrant.project_id == project_id)
    notified = 0
    for grant in db.scalars(stmt).all():
        exp = grant.expires_at
        if exp is None:
            continue
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if now < exp <= horizon:
            grant.expiry_notified_at = now
            create_notification(
                db,
                organization_id,
                grant.grantee_user_id,
                "handover_access_expiring",
                "handover_access_grant",
                grant.id,
                "Your temporary handover access grant is expiring soon.",
                project_id=grant.project_id,
                idempotency_key=f"ho_exp:{grant.id}:{grant.grantee_user_id}",
            )
            notified += 1
    db.flush()
    return notified


def assert_handover_scoped_access(
    db: Session,
    organization_id: str,
    project_id: str,
    handover_id: str,
    member: ProjectMember,
) -> tuple[Handover, HandoverVersion | None, HandoverAccessGrant | None]:
    """Enforce project-standard roles OR valid, unrevoked, unexpired incoming_member grant."""
    handover = get_scoped_or_404(
        db, Handover, handover_id, organization_id, project_id, "Handover not found."
    )
    published_version = db.scalar(
        select(HandoverVersion)
        .where(
            HandoverVersion.organization_id == organization_id,
            HandoverVersion.project_id == project_id,
            HandoverVersion.handover_id == handover.id,
            HandoverVersion.status == "published",
        )
        .order_by(HandoverVersion.version_number.desc())
    )
    grant: HandoverAccessGrant | None = None
    if published_version is not None:
        grant = has_active_handover_grant(
            db,
            organization_id,
            project_id,
            handover.id,
            published_version.id,
            member.user_id,
        )

    if member.role == "incoming_member":
        if published_version is None or grant is None:
            raise ForbiddenError("Valid, unrevoked handover access grant is required.")
        return handover, published_version, grant

    if member.role not in PROJECT_STANDARD_ROLES:
        raise ForbiddenError("Insufficient project permissions for handover access.")
    return handover, published_version, grant


def acknowledge_handover_version(
    db: Session,
    organization_id: str,
    project_id: str,
    handover_id: str,
    handover_version_id: str,
    user_id: str,
    notes: str,
) -> HandoverAcknowledgement:
    """Record incoming member acknowledgement of reviewing a published handover."""
    ack = HandoverAcknowledgement(
        organization_id=organization_id,
        project_id=project_id,
        handover_id=handover_id,
        handover_version_id=handover_version_id,
        user_id=user_id,
        notes=notes,
    )
    db.add(ack)
    db.flush()
    record_audit_log(
        db,
        organization_id,
        user_id,
        "handover.acknowledged",
        "handover_version",
        handover_version_id,
        project_id=project_id,
    )
    return ack
