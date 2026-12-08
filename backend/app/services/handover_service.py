"""Handover Engine, Member Knowledge Cards, and Incoming Onboarding service."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.errors import ConflictError, ForbiddenError, ValidationDomainError
from backend.app.models.collaboration import Task
from backend.app.models.handover import (
    Handover,
    HandoverAccessGrant,
    HandoverAcknowledgement,
    HandoverApproval,
    HandoverItem,
    HandoverVersion,
)
from backend.app.models.knowledge import (
    CodeComponent,
    KnowledgeFact,
    MemberKnowledgeCard,
    OpenQuestion,
    SourceRecordModel,
    TechnicalDecision,
)
from backend.app.models.tenancy import Project, ProjectMember
from backend.app.repositories.tenant import get_scoped_or_404
from backend.app.schemas.api import HandoverDispositionInput
from backend.app.security.rbac import PROJECT_ADMIN_ROLES
from backend.app.services.audit import create_notification, record_audit_log


def build_or_refresh_member_card(
    db: Session,
    organization_id: str,
    project_id: str,
    target_user_id: str,
) -> MemberKnowledgeCard:
    """Assemble an evidence-backed member knowledge card (never productivity scores)."""
    tasks = db.scalars(
        select(Task).where(
            Task.organization_id == organization_id,
            Task.project_id == project_id,
            Task.assignee_user_id == target_user_id,
        )
    ).all()
    components = db.scalars(
        select(CodeComponent).where(
            CodeComponent.organization_id == organization_id,
            CodeComponent.project_id == project_id,
            CodeComponent.owner_user_id == target_user_id,
        )
    ).all()
    decisions = db.scalars(
        select(TechnicalDecision).where(
            TechnicalDecision.organization_id == organization_id,
            TechnicalDecision.project_id == project_id,
            TechnicalDecision.author_user_id == target_user_id,
        )
    ).all()

    responsibilities = [f"Maintains {c.name} ({c.component_type})" for c in components]
    for d in decisions:
        responsibilities.append(f"Authored decision: {d.title}")
    if not responsibilities and not tasks:
        responsibilities.append("No confirmed component ownership or assigned tasks recorded yet.")

    open_work = [
        {"task_id": t.id, "title": t.title, "status": t.status}
        for t in tasks
        if t.status not in {"completed", "cancelled"}
    ]
    owned_comp_names = [c.name for c in components]
    source_ids = [t.id for t in tasks] + [c.id for c in components] + [d.id for d in decisions]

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

    card.responsibilities_json = json.dumps(responsibilities)
    card.owned_components_json = json.dumps(owned_comp_names)
    card.open_work_json = json.dumps(open_work)
    card.supporting_source_ids_json = json.dumps(source_ids)
    db.flush()
    return card


def _compile_handover_snapshot(
    db: Session,
    organization_id: str,
    project_id: str,
    departing_user_id: str,
    notes: str = "",
) -> tuple[dict, list[str], list[Task]]:
    """Collect permitted project evidence into a structured handover snapshot."""
    project = get_scoped_or_404(db, Project, project_id, organization_id, detail="Project not found.")
    tasks = list(
        db.scalars(
            select(Task).where(
                Task.organization_id == organization_id,
                Task.project_id == project_id,
            )
        ).all()
    )
    member_tasks = [t for t in tasks if t.assignee_user_id == departing_user_id]
    decisions = db.scalars(
        select(TechnicalDecision).where(
            TechnicalDecision.organization_id == organization_id,
            TechnicalDecision.project_id == project_id,
        )
    ).all()
    questions = db.scalars(
        select(OpenQuestion).where(
            OpenQuestion.organization_id == organization_id,
            OpenQuestion.project_id == project_id,
            OpenQuestion.status.in_(["open", "in_progress"]),
        )
    ).all()
    components = db.scalars(
        select(CodeComponent).where(
            CodeComponent.organization_id == organization_id,
            CodeComponent.project_id == project_id,
        )
    ).all()
    facts = db.scalars(
        select(KnowledgeFact).where(
            KnowledgeFact.organization_id == organization_id,
            KnowledgeFact.project_id == project_id,
            KnowledgeFact.validation_status != "rejected",
        )
    ).all()
    sources = db.scalars(
        select(SourceRecordModel).where(
            SourceRecordModel.organization_id == organization_id,
            SourceRecordModel.project_id == project_id,
        )
    ).all()

    missing_knowledge: list[str] = []
    if not components:
        missing_knowledge.append("No Code Map components recorded for this project.")
    if not decisions:
        missing_knowledge.append("No Technical Decision records documented yet.")
    if not member_tasks:
        missing_knowledge.append("No tasks currently assigned to the departing member.")
    contradicted = [f for f in facts if f.validation_status == "contradicted"]
    for cf in contradicted:
        missing_knowledge.append(f"Contradicted claim requires resolution: {cf.claim_text}")

    source_ids = [s.id for s in sources]
    snapshot = {
        "project_context": f"{project.name}: {project.description or 'No description provided.'}",
        "responsibilities": [
            f"{c.name} ({c.component_type}) — owner={c.owner_user_id or 'unassigned'}"
            for c in components
            if c.owner_user_id == departing_user_id or c.owner_user_id is None
        ],
        "current_tasks": [
            {
                "task_id": t.id,
                "title": t.title,
                "status": t.status,
                "priority": t.priority,
                "assignee_user_id": t.assignee_user_id,
            }
            for t in (member_tasks or tasks)
        ],
        "decisions": [
            {"id": d.id, "title": d.title, "status": d.status, "chosen_solution": d.chosen_solution}
            for d in decisions
        ],
        "open_questions": [{"id": q.id, "question": q.question, "status": q.status} for q in questions],
        "known_problems": [
            f"Blocked task: {t.title}" for t in tasks if t.status == "blocked"
        ] + [f"Contradiction: {cf.claim_text}" for cf in contradicted],
        "validated_facts": [
            {
                "id": f.id,
                "claim": f.claim_text,
                "origin": f.origin,
                "validation_status": f.validation_status,
            }
            for f in facts
        ],
        "missing_knowledge": missing_knowledge,
        "notes": notes,
    }
    return snapshot, source_ids, (member_tasks or tasks)


def create_handover_with_initial_version(
    db: Session,
    organization_id: str,
    project_id: str,
    departing_user_id: str,
    created_by_user_id: str,
    title: str,
) -> tuple[Handover, HandoverVersion]:
    """Create a Handover and immutable-ready initial HandoverVersion v1."""
    get_scoped_or_404(
        db,
        ProjectMember,
        db.scalar(
            select(ProjectMember.id).where(
                ProjectMember.organization_id == organization_id,
                ProjectMember.project_id == project_id,
                ProjectMember.user_id == departing_user_id,
            )
        )
        or "",
        organization_id,
        project_id,
        "Departing user is not a member of this project.",
    )

    handover = Handover(
        organization_id=organization_id,
        project_id=project_id,
        departing_user_id=departing_user_id,
        created_by_user_id=created_by_user_id,
        title=title,
        current_version_number=1,
        status="draft",
    )
    db.add(handover)
    db.flush()

    snapshot, source_ids, scoped_tasks = _compile_handover_snapshot(
        db, organization_id, project_id, departing_user_id
    )
    version = HandoverVersion(
        organization_id=organization_id,
        project_id=project_id,
        handover_id=handover.id,
        version_number=1,
        content_json=json.dumps(snapshot),
        sources_json=json.dumps(source_ids),
        prompt_version="deterministic-v1",
        model_id="none",
        status="draft",
        is_immutable=False,
        change_summary="Initial generated handover draft.",
    )
    db.add(version)
    db.flush()

    for t in scoped_tasks:
        default_disp = "blocked" if t.status == "blocked" else "continue_as_is"
        item = HandoverItem(
            organization_id=organization_id,
            project_id=project_id,
            handover_version_id=version.id,
            task_id=t.id,
            task_status_snapshot=t.status,
            disposition=default_disp,
            rationale="Initial suggested disposition; human review required.",
            decided_by_user_id=created_by_user_id,
        )
        db.add(item)

    record_audit_log(
        db,
        organization_id,
        created_by_user_id,
        "handover.created",
        "handover",
        handover.id,
        project_id=project_id,
        metadata={"version": 1, "departing_user_id": departing_user_id},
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
) -> HandoverVersion:
    """Create a new version without mutating any previously approved or published version."""
    handover = get_scoped_or_404(
        db, Handover, handover_id, organization_id, project_id, "Handover not found."
    )
    prior_versions = db.scalars(
        select(HandoverVersion).where(
            HandoverVersion.organization_id == organization_id,
            HandoverVersion.project_id == project_id,
            HandoverVersion.handover_id == handover.id,
        )
    ).all()
    for pv in prior_versions:
        if pv.status in {"draft", "awaiting_project_approval"}:
            pv.status = "superseded"

    next_ver = handover.current_version_number + 1
    handover.current_version_number = next_ver
    handover.status = "draft"

    snapshot, source_ids, scoped_tasks = _compile_handover_snapshot(
        db, organization_id, project_id, handover.departing_user_id, notes=notes
    )
    version = HandoverVersion(
        organization_id=organization_id,
        project_id=project_id,
        handover_id=handover.id,
        version_number=next_ver,
        content_json=json.dumps(snapshot),
        sources_json=json.dumps(source_ids),
        prompt_version="deterministic-v1",
        model_id="none",
        status="draft",
        is_immutable=False,
        change_summary=change_summary,
    )
    db.add(version)
    db.flush()

    disp_map = {d.task_id: d for d in dispositions}
    valid_task_ids = {t.id for t in scoped_tasks}
    for task_id in disp_map:
        if task_id not in valid_task_ids:
            # Verify task exists in the same project before accepting disposition.
            get_scoped_or_404(
                db, Task, task_id, organization_id, project_id, f"Task '{task_id}' not found in project."
            )

    for t in scoped_tasks:
        override = disp_map.get(t.id)
        item = HandoverItem(
            organization_id=organization_id,
            project_id=project_id,
            handover_version_id=version.id,
            task_id=t.id,
            task_status_snapshot=t.status,
            disposition=override.disposition.value if override else (
                "blocked" if t.status == "blocked" else "continue_as_is"
            ),
            rationale=override.rationale if override else "Carried forward in new version.",
            decided_by_user_id=actor_user_id,
        )
        db.add(item)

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
        if version.status == "draft":
            version.status = "awaiting_project_approval"
            handover.status = "awaiting_project_approval"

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


def publish_and_grant_handover(
    db: Session,
    organization_id: str,
    project_id: str,
    handover_id: str,
    handover_version_id: str,
    granter_user_id: str,
    grantee_user_id: str,
    expires_in_days: int,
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
    grantee_member = db.scalar(
        select(ProjectMember).where(
            ProjectMember.organization_id == organization_id,
            ProjectMember.project_id == project_id,
            ProjectMember.user_id == grantee_user_id,
        )
    )
    if grantee_member is None:
        raise ValidationDomainError("Grantee must be an authorized member of this project.")

    version.status = "published"
    version.is_immutable = True
    handover.status = "published"

    grant = HandoverAccessGrant(
        organization_id=organization_id,
        project_id=project_id,
        handover_id=handover.id,
        handover_version_id=version.id,
        grantee_user_id=grantee_user_id,
        granted_by_user_id=granter_user_id,
        expires_at=datetime.now(timezone.utc) + timedelta(days=expires_in_days),
    )
    db.add(grant)
    db.flush()

    create_notification(
        db,
        organization_id,
        grantee_user_id,
        "handover_published",
        "handover",
        handover.id,
        f"You have been granted scoped access to handover '{handover.title}' (v{version.version_number}).",
        project_id=project_id,
    )
    record_audit_log(
        db,
        organization_id,
        granter_user_id,
        "handover.access_granted",
        "handover_access_grant",
        grant.id,
        project_id=project_id,
        metadata={"grantee_user_id": grantee_user_id, "version_id": version.id},
    )
    return grant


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
