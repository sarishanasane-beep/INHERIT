"""Deterministic evidence-backed Member Cards, 14-section Handover Intelligence, and Onboarding planners."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.ai.retrieval.keyword_search import _is_source_retrieval_allowed, _parse_json_id_list
from backend.app.models.collaboration import Conversation, Task, TaskDependency
from backend.app.models.github import (
    ContributionLink,
    ProjectRepository,
    RepositoryChangedFile,
    RepositoryCommit,
    RepositoryPullRequest,
)
from backend.app.models.handover import Handover, HandoverItem, HandoverVersion
from backend.app.models.knowledge import (
    CodeComponent,
    CodeRelationship,
    Document,
    DocumentVersion,
    KnowledgeFact,
    OpenQuestion,
    SourceRecordModel,
    TechnicalDecision,
)
from backend.app.models.tenancy import Project, ProjectMember, User
from backend.app.repositories.tenant import get_scoped_or_404

_MAX_SECTION_ITEMS = 40
_MAX_EVIDENCE_LINKS = 120


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def _safe_json_loads(raw: str | None, fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, type(fallback)) else fallback
    except ValueError:
        return fallback


def _load_permitted_project_corpus(
    db: Session,
    organization_id: str,
    project_id: str,
) -> dict[str, Any]:
    """Load bounded, permission-safe project corpus excluding deleted/quarantined docs & private AI."""
    project = get_scoped_or_404(db, Project, project_id, organization_id, detail="Project not found.")

    members_rows = db.execute(
        select(ProjectMember, User)
        .join(User, User.id == ProjectMember.user_id)
        .where(
            ProjectMember.organization_id == organization_id,
            ProjectMember.project_id == project_id,
        )
        .limit(100)
    ).all()
    users_by_id = {u.id: u for _, u in members_rows}
    member_roles = {pm.user_id: pm.role for pm, _ in members_rows}

    tasks = list(
        db.scalars(
            select(Task)
            .where(Task.organization_id == organization_id, Task.project_id == project_id)
            .order_by(Task.updated_at.desc())
            .limit(150)
        ).all()
    )
    dependencies = list(
        db.scalars(
            select(TaskDependency)
            .where(
                TaskDependency.organization_id == organization_id,
                TaskDependency.project_id == project_id,
            )
            .limit(300)
        ).all()
    )
    decisions = list(
        db.scalars(
            select(TechnicalDecision)
            .where(
                TechnicalDecision.organization_id == organization_id,
                TechnicalDecision.project_id == project_id,
            )
            .order_by(TechnicalDecision.updated_at.desc())
            .limit(100)
        ).all()
    )
    questions = list(
        db.scalars(
            select(OpenQuestion)
            .where(
                OpenQuestion.organization_id == organization_id,
                OpenQuestion.project_id == project_id,
            )
            .order_by(OpenQuestion.created_at.desc())
            .limit(100)
        ).all()
    )
    components = list(
        db.scalars(
            select(CodeComponent)
            .where(
                CodeComponent.organization_id == organization_id,
                CodeComponent.project_id == project_id,
            )
            .order_by(CodeComponent.name.asc())
            .limit(150)
        ).all()
    )
    relationships = list(
        db.scalars(
            select(CodeRelationship)
            .where(
                CodeRelationship.organization_id == organization_id,
                CodeRelationship.project_id == project_id,
            )
            .limit(200)
        ).all()
    )

    # Strict quarantine/checksum/deletion checks on documents and sources
    docs = list(
        db.scalars(
            select(Document)
            .where(Document.organization_id == organization_id, Document.project_id == project_id)
            .order_by(Document.updated_at.desc())
            .limit(100)
        ).all()
    )
    docs_by_id = {d.id: d for d in docs}
    doc_versions = list(
        db.scalars(
            select(DocumentVersion)
            .where(
                DocumentVersion.organization_id == organization_id,
                DocumentVersion.project_id == project_id,
            )
            .limit(200)
        ).all()
    )
    latest_doc_ver = {(dv.document_id, dv.version_number): dv for dv in doc_versions}

    all_sources = list(
        db.scalars(
            select(SourceRecordModel)
            .where(
                SourceRecordModel.organization_id == organization_id,
                SourceRecordModel.project_id == project_id,
            )
            .order_by(SourceRecordModel.created_at.desc())
            .limit(200)
        ).all()
    )

    active_repos = list(
        db.scalars(
            select(ProjectRepository)
            .where(
                ProjectRepository.organization_id == organization_id,
                ProjectRepository.project_id == project_id,
                ProjectRepository.archived_at.is_(None),
            )
            .limit(20)
        ).all()
    )
    active_repo_ids = {r.id for r in active_repos if r.connection_status != "disconnected"}

    all_repos = list(
        db.scalars(
            select(ProjectRepository)
            .where(
                ProjectRepository.organization_id == organization_id,
                ProjectRepository.project_id == project_id,
            )
            .limit(50)
        ).all()
    )
    archived_or_disconnected_repo_ids = {
        r.id for r in all_repos if r.archived_at is not None or r.connection_status == "disconnected"
    }

    commits: list[RepositoryCommit] = []
    pulls: list[RepositoryPullRequest] = []
    changed_files: list[RepositoryChangedFile] = []
    contrib_links: list[ContributionLink] = []
    if active_repo_ids:
        commits = list(
            db.scalars(
                select(RepositoryCommit)
                .where(
                    RepositoryCommit.organization_id == organization_id,
                    RepositoryCommit.project_id == project_id,
                    RepositoryCommit.project_repository_id.in_(active_repo_ids),
                )
                .order_by(RepositoryCommit.committed_at.desc())
                .limit(60)
            ).all()
        )
        pulls = list(
            db.scalars(
                select(RepositoryPullRequest)
                .where(
                    RepositoryPullRequest.organization_id == organization_id,
                    RepositoryPullRequest.project_id == project_id,
                    RepositoryPullRequest.project_repository_id.in_(active_repo_ids),
                )
                .order_by(RepositoryPullRequest.pr_number.desc())
                .limit(40)
            ).all()
        )
        changed_files = list(
            db.scalars(
                select(RepositoryChangedFile)
                .where(
                    RepositoryChangedFile.organization_id == organization_id,
                    RepositoryChangedFile.project_id == project_id,
                    RepositoryChangedFile.project_repository_id.in_(active_repo_ids),
                )
                .limit(120)
            ).all()
        )
        contrib_links = list(
            db.scalars(
                select(ContributionLink)
                .where(
                    ContributionLink.organization_id == organization_id,
                    ContributionLink.project_id == project_id,
                    ContributionLink.project_repository_id.in_(active_repo_ids),
                    ContributionLink.link_status.in_(["confirmed", "suggested"]),
                )
                .limit(100)
            ).all()
        )

    # Filter sources strictly using keyword_search safety helper + active GitHub repo guard
    active_github_src_ids = {
        c.source_record_id for c in commits if c.source_record_id
    } | {p.source_record_id for p in pulls if p.source_record_id} | {
        f.source_record_id for f in changed_files if f.source_record_id
    }

    inactive_github_src_ids: set[str] = set()
    if archived_or_disconnected_repo_ids:
        inactive_commits = db.scalars(
            select(RepositoryCommit.source_record_id).where(
                RepositoryCommit.organization_id == organization_id,
                RepositoryCommit.project_id == project_id,
                RepositoryCommit.project_repository_id.in_(archived_or_disconnected_repo_ids),
                RepositoryCommit.source_record_id.is_not(None),
            )
        ).all()
        inactive_prs = db.scalars(
            select(RepositoryPullRequest.source_record_id).where(
                RepositoryPullRequest.organization_id == organization_id,
                RepositoryPullRequest.project_id == project_id,
                RepositoryPullRequest.project_repository_id.in_(archived_or_disconnected_repo_ids),
                RepositoryPullRequest.source_record_id.is_not(None),
            )
        ).all()
        inactive_files = db.scalars(
            select(RepositoryChangedFile.source_record_id).where(
                RepositoryChangedFile.organization_id == organization_id,
                RepositoryChangedFile.project_id == project_id,
                RepositoryChangedFile.project_repository_id.in_(archived_or_disconnected_repo_ids),
                RepositoryChangedFile.source_record_id.is_not(None),
            )
        ).all()
        inactive_github_src_ids = {
            sid for sid in [*inactive_commits, *inactive_prs, *inactive_files] if sid
        } - active_github_src_ids

    permitted_sources: list[SourceRecordModel] = []
    permitted_source_ids: set[str] = set()
    for src in all_sources:
        if src.id in inactive_github_src_ids:
            continue
        doc = docs_by_id.get(src.external_ref) if src.external_ref else None
        ver = latest_doc_ver.get((doc.id, doc.current_version)) if doc else None
        if _is_source_retrieval_allowed(src, doc, ver):
            permitted_sources.append(src)
            permitted_source_ids.add(src.id)

    clean_docs: list[Document] = []
    for doc in docs:
        ver = latest_doc_ver.get((doc.id, doc.current_version))
        if (
            doc.processing_status != "source_document_deleted"
            and doc.scan_status == "clean"
            and doc.scan_checksum
            and doc.scan_checksum == doc.checksum
            and ver is not None
            and ver.scan_status == "clean"
            and ver.scan_checksum == ver.checksum == doc.checksum
        ):
            clean_docs.append(doc)

    # Filter KnowledgeFacts: reject facts that are rejected or backed exclusively by blocked sources
    all_facts = list(
        db.scalars(
            select(KnowledgeFact)
            .where(
                KnowledgeFact.organization_id == organization_id,
                KnowledgeFact.project_id == project_id,
                KnowledgeFact.validation_status != "rejected",
            )
            .order_by(KnowledgeFact.created_at.desc())
            .limit(120)
        ).all()
    )
    permitted_facts: list[KnowledgeFact] = []
    for f in all_facts:
        f_srcs = _parse_json_id_list(f.source_ids_json)
        if f_srcs and not any(sid in permitted_source_ids for sid in f_srcs):
            continue
        permitted_facts.append(f)

    # Strictly ONLY shared project conversations (NEVER private_ai!)
    shared_conversations = list(
        db.scalars(
            select(Conversation)
            .where(
                Conversation.organization_id == organization_id,
                Conversation.project_id == project_id,
                Conversation.visibility == "project_shared",
            )
            .order_by(Conversation.created_at.desc())
            .limit(40)
        ).all()
    )

    approved_handovers = list(
        db.scalars(
            select(Handover)
            .where(
                Handover.organization_id == organization_id,
                Handover.project_id == project_id,
                Handover.status.in_(["approved", "approved_without_departing_member", "published"]),
            )
            .order_by(Handover.updated_at.desc())
            .limit(20)
        ).all()
    )

    return {
        "project": project,
        "users_by_id": users_by_id,
        "member_roles": member_roles,
        "tasks": tasks,
        "dependencies": dependencies,
        "decisions": decisions,
        "questions": questions,
        "components": components,
        "relationships": relationships,
        "clean_docs": clean_docs,
        "permitted_sources": permitted_sources,
        "permitted_source_ids": permitted_source_ids,
        "permitted_facts": permitted_facts,
        "shared_conversations": shared_conversations,
        "active_repos": [r for r in active_repos if r.connection_status != "disconnected"],
        "commits": commits,
        "pulls": pulls,
        "changed_files": changed_files,
        "contrib_links": contrib_links,
        "approved_handovers": approved_handovers,
    }


def _member_matches_github_author(user: User | None, author_login: str | None, author_name: str | None) -> bool:
    if user is None:
        return False
    email_local = (user.email.split("@", 1)[0] if "@" in user.email else user.email).lower().strip()
    display_l = (user.display_name or "").lower().strip()
    ext_l = (user.external_subject or "").lower().strip()
    candidates = {c for c in (email_local, display_l, ext_l) if c}
    for field in (author_login, author_name):
        if not field:
            continue
        fl = field.lower().strip()
        if fl in candidates or (email_local and email_local in fl) or (display_l and display_l == fl):
            return True
    return False


def assemble_member_knowledge_card_data(
    db: Session,
    organization_id: str,
    project_id: str,
    target_user_id: str,
    *,
    dispute_notes: str | None = None,
) -> dict[str, Any]:
    """Assemble an authorized, evidence-backed member continuity card with deterministic coverage."""
    corpus = _load_permitted_project_corpus(db, organization_id, project_id)
    target_user: User | None = corpus["users_by_id"].get(target_user_id)
    if target_user is None:
        target_user = db.get(User, target_user_id)

    now = _utcnow()
    tasks: list[Task] = corpus["tasks"]
    deps: list[TaskDependency] = corpus["dependencies"]
    decisions: list[TechnicalDecision] = corpus["decisions"]
    questions: list[OpenQuestion] = corpus["questions"]
    components: list[CodeComponent] = corpus["components"]
    relationships: list[CodeRelationship] = corpus["relationships"]
    facts: list[KnowledgeFact] = corpus["permitted_facts"]
    clean_docs: list[Document] = corpus["clean_docs"]
    shared_convos: list[Conversation] = corpus["shared_conversations"]
    commits: list[RepositoryCommit] = corpus["commits"]
    pulls: list[RepositoryPullRequest] = corpus["pulls"]
    approved_handovers: list[Handover] = corpus["approved_handovers"]
    permitted_source_ids: set[str] = corpus["permitted_source_ids"]

    assigned_tasks = [t for t in tasks if t.assignee_user_id == target_user_id]
    created_tasks = [t for t in tasks if t.creator_user_id == target_user_id and t.assignee_user_id != target_user_id]
    completed_tasks = [t for t in assigned_tasks if t.status == "completed"]
    open_tasks = [t for t in assigned_tasks if t.status not in {"completed", "cancelled"}]
    blocked_tasks = [t for t in assigned_tasks if t.status == "blocked"]
    overdue_tasks = [
        t
        for t in open_tasks
        if (due := _as_utc(t.due_date)) is not None and due < now
    ]
    assigned_task_ids = {t.id for t in assigned_tasks}
    tasks_by_id = {t.id: t for t in tasks}

    member_dependencies = []
    for d in deps:
        if d.task_id in assigned_task_ids or d.depends_on_task_id in assigned_task_ids:
            upstream = tasks_by_id.get(d.depends_on_task_id)
            downstream = tasks_by_id.get(d.task_id)
            if upstream and downstream:
                member_dependencies.append(
                    {
                        "task_id": downstream.id,
                        "task_title": downstream.title,
                        "depends_on_task_id": upstream.id,
                        "depends_on_title": upstream.title,
                        "depends_on_status": upstream.status,
                    }
                )

    owned_components = [c for c in components if c.owner_user_id == target_user_id]
    owned_comp_ids = {c.id for c in owned_components}
    comp_by_id = {c.id: c for c in components}
    member_code_rels = [
        {
            "relationship_type": r.relationship_type,
            "source_name": comp_by_id[r.source_component_id].name if r.source_component_id in comp_by_id else r.source_component_id,
            "target_name": comp_by_id[r.target_component_id].name if r.target_component_id in comp_by_id else r.target_component_id,
            "verification_status": r.verification_status,
        }
        for r in relationships
        if r.source_component_id in owned_comp_ids or r.target_component_id in owned_comp_ids
    ][:20]

    authored_decisions = [d for d in decisions if d.author_user_id == target_user_id]
    member_questions = [q for q in questions if q.assigned_user_id == target_user_id]
    member_docs = [d for d in clean_docs if d.uploaded_by_user_id == target_user_id]
    member_shared_convos = [c for c in shared_convos if c.owner_user_id == target_user_id]

    member_commits = [
        c for c in commits if _member_matches_github_author(target_user, c.author_login, c.author_name)
    ]
    member_pulls = [
        p for p in pulls if _member_matches_github_author(target_user, p.author_login, p.author_login)
    ]
    member_handovers = [
        h for h in approved_handovers if h.departing_user_id == target_user_id
    ]

    # Claims strictly distinguishing verified source facts, AI interpretations, inferred responsibility, unknown
    substantive_claims: list[dict[str, Any]] = []
    for c in owned_components[:15]:
        substantive_claims.append(
            {
                "statement": f"Explicitly recorded owner of component {c.name} ({c.component_type}).",
                "claim_classification": "verified_source_fact",
                "origin": "observed_in_record",
                "source_ids": [c.evidence_source_id] if c.evidence_source_id and c.evidence_source_id in permitted_source_ids else [c.id],
                "subject_id": c.id,
            }
        )
    for d in authored_decisions[:15]:
        d_srcs = [sid for sid in _parse_json_id_list(d.supporting_source_ids_json) if sid in permitted_source_ids]
        substantive_claims.append(
            {
                "statement": f"Authored decision '{d.title}' (status: {d.status}).",
                "claim_classification": "verified_source_fact",
                "origin": "observed_in_record",
                "source_ids": d_srcs or [d.id],
                "subject_id": d.id,
            }
        )
    for gh_c in member_commits[:10]:
        substantive_claims.append(
            {
                "statement": (
                    f"Authored commit {gh_c.sha[:7]} ('{gh_c.title}'); "
                    "NOTE: commit authorship indicates code activity, not confirmed ongoing ownership."
                ),
                "claim_classification": "inferred_responsibility",
                "origin": "deterministic_rule",
                "source_ids": [gh_c.source_record_id] if gh_c.source_record_id and gh_c.source_record_id in permitted_source_ids else [gh_c.id],
                "subject_id": gh_c.id,
            }
        )
    for f in facts[:15]:
        f_srcs = [sid for sid in _parse_json_id_list(f.source_ids_json) if sid in permitted_source_ids]
        if not (
            target_user
            and (
                (target_user.display_name and target_user.display_name.lower() in f.claim_text.lower())
                or any(d.title.lower() in f.claim_text.lower() for d in authored_decisions[:5])
                or any(c.name.lower() in f.claim_text.lower() for c in owned_components[:5])
            )
        ):
            continue
        is_ai = f.origin == "ai_generated_interpretation" or f.record_kind == "derived"
        substantive_claims.append(
            {
                "statement": f.claim_text,
                "claim_classification": (
                    "ai_generated_interpretation"
                    if is_ai
                    else (
                        "verified_source_fact"
                        if f.validation_status in {"verified_against_source", "human_reviewed"}
                        else "unknown"
                    )
                ),
                "origin": f.origin,
                "validation_status": f.validation_status,
                "source_ids": f_srcs,
                "subject_id": f.id,
            }
        )

    responsibilities = [f"Maintains {c.name} ({c.component_type})" for c in owned_components]
    for d in authored_decisions:
        responsibilities.append(f"Authored decision: {d.title} [{d.status}]")
    for t in open_tasks[:10]:
        responsibilities.append(f"Assigned {t.status} task: {t.title}")
    if member_commits and not owned_components:
        responsibilities.append(
            f"Inferred contribution area from {len(member_commits)} recent commit(s); explicit component owner unconfirmed."
        )
    if not responsibilities:
        responsibilities.append("Unknown / no confirmed component ownership, decisions, or assigned tasks recorded.")

    # Deterministic knowledge coverage (NO competence/productivity score!)
    strong_evidence_areas: list[str] = []
    limited_evidence_areas: list[str] = []
    decisions_lacking_rationale: list[dict[str, str]] = []
    responsibilities_without_backup: list[str] = []
    knowledge_requiring_transfer: list[str] = []

    for c in owned_components:
        if c.evidence_source_id and c.evidence_source_id in permitted_source_ids:
            strong_evidence_areas.append(f"Component '{c.name}' has linked source provenance.")
        else:
            limited_evidence_areas.append(f"Component '{c.name}' has no linked supporting source document or commit.")
        other_co_owner = any(
            other.id != c.id and other.name == c.name and other.owner_user_id not in {None, target_user_id}
            for other in components
        )
        if not other_co_owner:
            responsibilities_without_backup.append(f"Component ownership: {c.name} ({c.repo_path or 'no path'})")
            knowledge_requiring_transfer.append(f"Transfer operational context for component '{c.name}'.")

    for d in authored_decisions:
        d_srcs = [sid for sid in _parse_json_id_list(d.supporting_source_ids_json) if sid in permitted_source_ids]
        if d.status == "accepted" and len(d.rationale.strip()) >= 20 and d_srcs:
            strong_evidence_areas.append(f"Decision '{d.title}' has documented rationale and supporting source(s).")
        if len(d.rationale.strip()) < 20 or d.status in {"proposed", "under_review"}:
            decisions_lacking_rationale.append(
                {
                    "id": d.id,
                    "title": d.title,
                    "status": d.status,
                    "reason": "Short or incomplete rationale / awaiting decision approval.",
                }
            )
            knowledge_requiring_transfer.append(f"Clarify decision rationale for '{d.title}' [{d.status}].")

    for t in open_tasks:
        responsibilities_without_backup.append(f"Assigned task [{t.status}]: {t.title}")
        knowledge_requiring_transfer.append(f"Confirm next step and incoming owner for task '{t.title}'.")
    if member_questions:
        for q in member_questions:
            if q.status in {"open", "in_progress"}:
                knowledge_requiring_transfer.append(f"Resolve open question: {q.question}")
    if member_docs and not strong_evidence_areas:
        strong_evidence_areas.append(f"Uploaded {len(member_docs)} clean project document(s).")
    if not strong_evidence_areas:
        limited_evidence_areas.append("Limited direct evidence currently linked to this project member.")

    source_ids: list[str] = []
    for sid in (
        [t.id for t in assigned_tasks]
        + [c.id for c in owned_components]
        + [c.evidence_source_id for c in owned_components if c.evidence_source_id and c.evidence_source_id in permitted_source_ids]
        + [d.id for d in authored_decisions]
        + [q.id for q in member_questions]
        + [doc.id for doc in member_docs]
        + [convo.id for convo in member_shared_convos]
        + [gh.source_record_id or gh.id for gh in member_commits]
        + [pr.source_record_id or pr.id for pr in member_pulls]
        + [h.id for h in member_handovers]
    ):
        if sid and sid not in source_ids and len(source_ids) < _MAX_EVIDENCE_LINKS:
            source_ids.append(sid)

    payload = {
        "user_id": target_user_id,
        "display_name": target_user.display_name if target_user else target_user_id,
        "project_role": corpus["member_roles"].get(target_user_id, "member"),
        "responsibilities": responsibilities,
        "owned_components": [c.name for c in owned_components],
        "owned_component_details": [
            {
                "id": c.id,
                "name": c.name,
                "component_type": c.component_type,
                "repo_path": c.repo_path,
                "verification_status": c.verification_status,
            }
            for c in owned_components
        ],
        "open_work": [
            {
                "task_id": t.id,
                "title": t.title,
                "status": t.status,
                "priority": t.priority,
                "due_date": t.due_date.isoformat() if t.due_date else None,
                "is_overdue": t in overdue_tasks,
            }
            for t in open_tasks
        ],
        "completed_work": [
            {"task_id": t.id, "title": t.title, "status": t.status}
            for t in completed_tasks[:25]
        ],
        "created_tasks": [
            {"task_id": t.id, "title": t.title, "status": t.status}
            for t in created_tasks[:25]
        ],
        "dependencies": member_dependencies[:30],
        "decisions": [
            {
                "id": d.id,
                "title": d.title,
                "status": d.status,
                "rationale_present": len(d.rationale.strip()) >= 20,
                "supporting_source_ids": [
                    sid for sid in _parse_json_id_list(d.supporting_source_ids_json) if sid in permitted_source_ids
                ],
            }
            for d in authored_decisions
        ],
        "open_questions": [
            {
                "id": q.id,
                "question": q.question,
                "status": q.status,
                "priority": q.priority,
            }
            for q in member_questions
        ],
        "documents": [
            {"id": d.id, "title": d.title, "document_type": d.document_type}
            for d in member_docs
        ],
        "shared_conversations": [
            {"id": c.id, "title": c.title, "visibility": c.visibility}
            for c in member_shared_convos
        ],
        "github_contributions": {
            "commits": [
                {
                    "id": c.id,
                    "sha": c.sha,
                    "title": c.title,
                    "author_login": c.author_login,
                    "ownership_note": "Commit author attribution only; does not prove current component ownership.",
                }
                for c in member_commits[:20]
            ],
            "pull_requests": [
                {
                    "id": p.id,
                    "pr_number": p.pr_number,
                    "title": p.title,
                    "state": p.state,
                }
                for p in member_pulls[:20]
            ],
            "code_relationships": member_code_rels,
        },
        "approved_handovers": [
            {"id": h.id, "title": h.title, "status": h.status, "version": h.current_version_number}
            for h in member_handovers
        ],
        "substantive_claims": substantive_claims,
        "knowledge_coverage": {
            "strong_evidence_areas": strong_evidence_areas,
            "limited_evidence_areas": limited_evidence_areas,
            "responsibilities_without_backup": responsibilities_without_backup[:25],
            "unresolved_work_count": len(open_tasks) + len([q for q in member_questions if q.status in {"open", "in_progress"}]),
            "blocked_work_count": len(blocked_tasks),
            "overdue_work_count": len(overdue_tasks),
            "decisions_lacking_rationale": decisions_lacking_rationale,
            "knowledge_requiring_transfer": knowledge_requiring_transfer[:25],
            "methodology": (
                "Deterministic artifact coverage summary counting linked tasks, clean documents, "
                "shared conversations (excluding private_ai), decisions, and Code Map ownership. "
                "Does NOT measure developer competence or productivity."
            ),
        },
        "supporting_source_ids": source_ids,
        "privacy_guarantee": "Private AI conversations, private notes, quarantined documents, and cross-project/org data are strictly excluded.",
        "dispute_notes": dispute_notes,
        "note": "Evidence-backed responsibility summary; not a performance evaluation.",
    }
    return payload


def compile_handover_intelligence_pack(
    db: Session,
    organization_id: str,
    project_id: str,
    departing_user_id: str,
    *,
    handover_reason: str = "leaving_project",
    expected_transition_date: datetime | None = None,
    relevant_responsibilities: list[str] | None = None,
    notes: str = "",
    flagged_claims: list[str] | None = None,
    clarifications: list[str] | None = None,
    existing_items_by_task_id: dict[str, HandoverItem] | None = None,
) -> tuple[dict[str, Any], list[str], list[Task]]:
    """Assemble an evidence-grounded 14-section handover intelligence snapshot."""
    corpus = _load_permitted_project_corpus(db, organization_id, project_id)
    project: Project = corpus["project"]
    tasks: list[Task] = corpus["tasks"]
    deps: list[TaskDependency] = corpus["dependencies"]
    decisions: list[TechnicalDecision] = corpus["decisions"]
    questions: list[OpenQuestion] = corpus["questions"]
    components: list[CodeComponent] = corpus["components"]
    relationships: list[CodeRelationship] = corpus["relationships"]
    facts: list[KnowledgeFact] = corpus["permitted_facts"]
    clean_docs: list[Document] = corpus["clean_docs"]
    sources: list[SourceRecordModel] = corpus["permitted_sources"]
    permitted_source_ids: set[str] = corpus["permitted_source_ids"]
    active_repos: list[ProjectRepository] = corpus["active_repos"]
    commits: list[RepositoryCommit] = corpus["commits"]
    pulls: list[RepositoryPullRequest] = corpus["pulls"]
    changed_files: list[RepositoryChangedFile] = corpus["changed_files"]
    contrib_links: list[ContributionLink] = corpus["contrib_links"]
    users_by_id: dict[str, User] = corpus["users_by_id"]

    now = _utcnow()
    departing_user = users_by_id.get(departing_user_id) or db.get(User, departing_user_id)
    member_tasks = [t for t in tasks if t.assignee_user_id == departing_user_id]
    scoped_tasks = (member_tasks or tasks)[:_MAX_SECTION_ITEMS]
    tasks_by_id = {t.id: t for t in tasks}
    deps_for_task: dict[str, list[TaskDependency]] = {}
    for d in deps:
        deps_for_task.setdefault(d.task_id, []).append(d)

    completed_work: list[dict[str, Any]] = []
    work_in_progress: list[dict[str, Any]] = []
    blocked_work: list[dict[str, Any]] = []
    unclear_ownership_tasks: list[dict[str, Any]] = []
    next_actions: list[dict[str, Any]] = []

    prior_map = existing_items_by_task_id or {}

    for t in scoped_tasks:
        t_deps = deps_for_task.get(t.id, [])
        unresolved_dep_ids = [
            d.depends_on_task_id
            for d in t_deps
            if d.depends_on_task_id in tasks_by_id
            and tasks_by_id[d.depends_on_task_id].status not in {"completed", "cancelled"}
        ]
        due = _as_utc(t.due_date)
        is_overdue = bool(due is not None and due < now and t.status not in {"completed", "cancelled"})
        awaiting_review = t.status in {"in_review", "review", "awaiting_review"}
        prior_item = prior_map.get(t.id)
        required_next = (
            prior_item.required_next_action
            if prior_item and prior_item.required_next_action.strip()
            else ""
        )
        proposed_owner = prior_item.proposed_owner_user_id if prior_item else None
        task_entry = {
            "task_id": t.id,
            "title": t.title,
            "status": t.status,
            "priority": t.priority,
            "assignee_user_id": t.assignee_user_id,
            "due_date": due.isoformat() if due else None,
            "is_overdue": is_overdue,
            "awaiting_review": awaiting_review,
            "unresolved_dependency_ids": unresolved_dep_ids,
            "proposed_owner_user_id": proposed_owner,
            "required_next_action": required_next,
            "source_ids": [t.id],
        }
        if t.status == "completed":
            completed_work.append(task_entry)
        elif t.status == "blocked" or unresolved_dep_ids:
            blocked_work.append(task_entry)
        elif t.status != "cancelled":
            work_in_progress.append(task_entry)

        if t.assignee_user_id is None and t.status not in {"completed", "cancelled"}:
            unclear_ownership_tasks.append(task_entry)

        if t.status not in {"completed", "cancelled"} and required_next:
            next_actions.append(
                {
                    "action": required_next,
                    "task_id": t.id,
                    "source_ids": [t.id],
                    "origin": "human_reviewed_or_documented",
                }
            )
        elif t.status == "blocked":
            next_actions.append(
                {
                    "action": f"Resolve blocker on task '{t.title}' before reassigning or resuming.",
                    "task_id": t.id,
                    "source_ids": [t.id],
                    "origin": "deterministic_rule",
                }
            )

    if not next_actions and (work_in_progress or blocked_work):
        for t_entry in (blocked_work + work_in_progress)[:5]:
            next_actions.append(
                {
                    "action": f"Clarify explicit next step for active task '{t_entry['title']}' (none documented yet).",
                    "task_id": t_entry["task_id"],
                    "source_ids": [t_entry["task_id"]],
                    "origin": "insufficient_evidence_prompt",
                }
            )

    # Section 2: Responsibilities (explicitly separating verified component owners vs GitHub-inferred)
    responsibilities_structured: list[dict[str, Any]] = []
    for resp_text in relevant_responsibilities or []:
        if resp_text.strip():
            responsibilities_structured.append(
                {
                    "area": resp_text.strip(),
                    "claim_classification": "human_supplied",
                    "owner_user_id": departing_user_id,
                    "has_successor": False,
                    "source_ids": [],
                }
            )
    for c in components:
        if c.owner_user_id == departing_user_id or c.owner_user_id is None:
            src_list = [c.evidence_source_id] if c.evidence_source_id and c.evidence_source_id in permitted_source_ids else [c.id]
            responsibilities_structured.append(
                {
                    "area": f"{c.name} ({c.component_type})",
                    "repo_path": c.repo_path,
                    "claim_classification": "verified_source_fact" if c.owner_user_id == departing_user_id else "unknown",
                    "owner_user_id": c.owner_user_id,
                    "has_successor": False,
                    "source_ids": src_list,
                }
            )

    member_commits = [
        c for c in commits if _member_matches_github_author(departing_user, c.author_login, c.author_name)
    ]
    member_prs = [
        p for p in pulls if _member_matches_github_author(departing_user, p.author_login, p.author_login)
    ]

    # Section 7: Decisions & Rationale (preserving status strictly; never promote proposed/superseded)
    decisions_section = []
    for d in decisions[:_MAX_SECTION_ITEMS]:
        d_srcs = [sid for sid in _parse_json_id_list(d.supporting_source_ids_json) if sid in permitted_source_ids]
        decisions_section.append(
            {
                "id": d.id,
                "title": d.title,
                "status": d.status,
                "chosen_solution": d.chosen_solution,
                "rationale": d.rationale,
                "rationale_sufficient": len(d.rationale.strip()) >= 20,
                "author_user_id": d.author_user_id,
                "source_ids": d_srcs or [d.id],
                "is_approved_decision": d.status == "accepted",
            }
        )

    # Section 8: Open Questions
    active_questions = [q for q in questions if q.status in {"open", "in_progress"}][:_MAX_SECTION_ITEMS]
    questions_section = [
        {
            "id": q.id,
            "question": q.question,
            "description": q.description,
            "status": q.status,
            "priority": q.priority,
            "assigned_user_id": q.assigned_user_id,
            "source_ids": [q.id],
        }
        for q in active_questions
    ]

    # Section 9: Technical Architecture, GitHub & Code Map
    comp_id_to_name = {c.id: c.name for c in components}
    github_code_section = {
        "repositories": [
            {
                "id": r.id,
                "full_name": r.full_name,
                "default_branch": r.default_branch,
                "connection_status": r.connection_status,
            }
            for r in active_repos
        ],
        "departing_member_commits": [
            {
                "id": c.id,
                "sha": c.sha[:12],
                "title": c.title,
                "author_login": c.author_login,
                "ownership_disclaimer": "Inferred repository activity only; author is not automatically current component owner.",
                "source_id": c.source_record_id,
            }
            for c in member_commits[:15]
        ],
        "relevant_pull_requests": [
            {
                "id": p.id,
                "pr_number": p.pr_number,
                "title": p.title,
                "state": p.state,
                "author_login": p.author_login,
                "source_id": p.source_record_id,
            }
            for p in (member_prs or pulls)[:15]
        ],
        "changed_files": [
            {
                "id": f.id,
                "file_path": f.file_path,
                "change_status": f.change_status,
                "categories": _safe_json_loads(f.categories_json, []),
                "source_id": f.source_record_id,
            }
            for f in changed_files[:20]
        ],
        "code_components": [
            {
                "id": c.id,
                "name": c.name,
                "component_type": c.component_type,
                "repo_path": c.repo_path,
                "owner_user_id": c.owner_user_id,
                "verification_status": c.verification_status,
                "ownership_origin": "verified_source_fact" if c.owner_user_id else "unassigned",
            }
            for c in components[:30]
        ],
        "code_relationships": [
            {
                "source": comp_id_to_name.get(r.source_component_id, r.source_component_id),
                "target": comp_id_to_name.get(r.target_component_id, r.target_component_id),
                "relationship_type": r.relationship_type,
                "verification_status": r.verification_status,
            }
            for r in relationships[:30]
        ],
        "contribution_links": [
            {
                "id": lnk.id,
                "contribution_type": lnk.contribution_type,
                "target_type": lnk.target_type,
                "target_id": lnk.target_id,
                "link_status": lnk.link_status,
            }
            for lnk in contrib_links[:25]
        ],
    }

    # Section 10: Documents & Resources (strictly clean, non-deleted docs & permitted sources)
    docs_and_resources = [
        {
            "document_id": d.id,
            "resource_kind": "document",
            "title": d.title,
            "document_type": d.document_type,
            "parse_status": d.parse_status,
            "scan_status": d.scan_status,
        }
        for d in clean_docs[:25]
    ]
    clean_doc_ids = {d.id for d in clean_docs}
    for s in sources[:25]:
        if s.source_type.startswith("github_"):
            continue
        if s.external_ref and s.external_ref in clean_doc_ids:
            continue
        docs_and_resources.append(
            {
                "document_id": s.external_ref or s.id,
                "source_id": s.id,
                "resource_kind": "source_record",
                "title": s.title,
                "document_type": s.source_type,
                "parse_status": s.processing_status,
                "scan_status": "clean",
            }
        )

    # Section 11 & 12 & 14: Dependencies/Risks, Knowledge Gaps, Human Clarification Items
    contradicted_facts = [f for f in facts if f.validation_status == "contradicted"]
    derived_unresolved_facts = [
        f
        for f in facts
        if f.origin == "ai_generated_interpretation" or f.validation_status == "unresolved"
    ]

    dependencies_and_risks: list[dict[str, Any]] = []
    for bw in blocked_work:
        dependencies_and_risks.append(
            {
                "risk_type": "blocked_or_dependent_task",
                "summary": f"Task '{bw['title']}' is {bw['status']} with {len(bw['unresolved_dependency_ids'])} unresolved dependency(ies).",
                "source_ids": bw["source_ids"] + bw["unresolved_dependency_ids"],
            }
        )
    for cf in contradicted_facts:
        dependencies_and_risks.append(
            {
                "risk_type": "contradiction",
                "summary": f"Contradicted claim requires human resolution: {cf.claim_text}",
                "source_ids": [sid for sid in _parse_json_id_list(cf.source_ids_json) if sid in permitted_source_ids] or [cf.id],
            }
        )

    knowledge_gaps: list[dict[str, Any]] = []
    missing_knowledge: list[str] = []
    if not components:
        msg = "No Code Map components recorded for this project."
        missing_knowledge.append(msg)
        knowledge_gaps.append({"gap_type": "missing_code_map", "explanation": msg, "source_ids": []})
    if not decisions:
        msg = "No Technical Decision records documented yet."
        missing_knowledge.append(msg)
        knowledge_gaps.append({"gap_type": "missing_decisions", "explanation": msg, "source_ids": []})
    if not member_tasks:
        msg = "No tasks currently assigned to the departing member."
        missing_knowledge.append(msg)
        knowledge_gaps.append({"gap_type": "no_assigned_tasks", "explanation": msg, "source_ids": []})

    for t_entry in work_in_progress + blocked_work:
        if not t_entry["required_next_action"]:
            msg = f"Task '{t_entry['title']}' has no documented handover next step."
            missing_knowledge.append(msg)
            knowledge_gaps.append(
                {
                    "gap_type": "task_missing_next_step",
                    "explanation": msg,
                    "source_ids": [t_entry["task_id"]],
                }
            )
        if not t_entry["proposed_owner_user_id"]:
            knowledge_gaps.append(
                {
                    "gap_type": "responsibility_without_successor",
                    "explanation": f"Task '{t_entry['title']}' does not yet have a proposed incoming owner.",
                    "source_ids": [t_entry["task_id"]],
                }
            )

    for d_entry in decisions_section:
        if not d_entry["rationale_sufficient"] or d_entry["status"] in {"proposed", "under_review"}:
            msg = f"Decision '{d_entry['title']}' ({d_entry['status']}) lacks complete approved rationale."
            missing_knowledge.append(msg)
            knowledge_gaps.append(
                {
                    "gap_type": "decision_lacking_rationale",
                    "explanation": msg,
                    "source_ids": d_entry["source_ids"],
                }
            )

    for q_entry in questions_section:
        knowledge_gaps.append(
            {
                "gap_type": "unresolved_question",
                "explanation": f"Open question: {q_entry['question']}",
                "source_ids": q_entry["source_ids"],
            }
        )

    for comp in components[:20]:
        has_doc_link = any(lnk.target_type == "code_component" and lnk.target_id == comp.id for lnk in contrib_links)
        if not comp.evidence_source_id and not has_doc_link:
            knowledge_gaps.append(
                {
                    "gap_type": "weak_code_documentation",
                    "explanation": f"Code component '{comp.name}' has no linked evidence source or doc coverage.",
                    "source_ids": [comp.id],
                }
            )

    for cf in contradicted_facts:
        msg = f"Contradicted claim requires resolution: {cf.claim_text}"
        missing_knowledge.append(msg)
        knowledge_gaps.append(
            {
                "gap_type": "contradicted_claim",
                "explanation": msg,
                "source_ids": [sid for sid in _parse_json_id_list(cf.source_ids_json) if sid in permitted_source_ids] or [cf.id],
            }
        )

    for uf in derived_unresolved_facts[:10]:
        f_srcs = [sid for sid in _parse_json_id_list(uf.source_ids_json) if sid in permitted_source_ids]
        if not f_srcs:
            knowledge_gaps.append(
                {
                    "gap_type": "unsupported_claim",
                    "explanation": f"Unverified / unsourced claim omitted from verified statements: {uf.claim_text[:180]}",
                    "source_ids": [],
                }
            )

    clarification_items: list[dict[str, Any]] = [
        {
            "item": f"Resolve contradicted claim: {cf.claim_text}",
            "origin": cf.origin,
            "validation_status": cf.validation_status,
            "source_ids": [sid for sid in _parse_json_id_list(cf.source_ids_json) if sid in permitted_source_ids],
        }
        for cf in contradicted_facts
    ]
    for fc in flagged_claims or []:
        if fc.strip():
            clarification_items.append(
                {"item": f"Flagged for review: {fc.strip()}", "origin": "human_review_flag", "validation_status": "unresolved", "source_ids": []}
            )
    for cl in clarifications or []:
        if cl.strip():
            clarification_items.append(
                {"item": f"Reviewer/Member clarification: {cl.strip()}", "origin": "human_clarification", "validation_status": "human_reviewed", "source_ids": []}
            )

    # Section 13: Recommended Incoming Priorities
    priorities: list[dict[str, Any]] = []
    for bw in blocked_work[:5]:
        priorities.append(
            {
                "priority_rank": len(priorities) + 1,
                "focus": f"Unblock '{bw['title']}'",
                "rationale": "Task is blocked or waiting on upstream dependencies.",
                "source_ids": bw["source_ids"],
            }
        )
    for wt in work_in_progress[:5]:
        priorities.append(
            {
                "priority_rank": len(priorities) + 1,
                "focus": f"Review active task '{wt['title']}' ({wt['status']})",
                "rationale": "In-progress work assigned to the departing member; requires explicit owner confirmation before reassignment.",
                "source_ids": wt["source_ids"],
            }
        )
    for d_entry in decisions_section[:3]:
        priorities.append(
            {
                "priority_rank": len(priorities) + 1,
                "focus": f"Inspect decision '{d_entry['title']}' [{d_entry['status']}]",
                "rationale": "Understanding architectural constraints avoids accidental regressions.",
                "source_ids": d_entry["source_ids"],
            }
        )
    if not priorities:
        priorities.append(
            {
                "priority_rank": 1,
                "focus": "Insufficient evidence: gather project tasks or documentation before execution.",
                "rationale": "No active tasks or decisions were recorded in permitted project sources.",
                "source_ids": [],
            }
        )

    source_ids = [s.id for s in sources[:_MAX_EVIDENCE_LINKS]]
    abstained_areas: list[str] = []
    if not sources and not docs_and_resources and not commits:
        abstained_areas.append(
            "Insufficient evidence: no clean documents, synced commits, or knowledge sources found for this project."
        )

    sections = {
        "1_project_context": {
            "project_name": project.name,
            "description": project.description or "No description provided.",
            "goals": project.goals or "No project goals documented.",
            "tech_stack": project.tech_stack or "Not specified.",
            "handover_reason": handover_reason,
            "expected_transition_date": expected_transition_date.isoformat() if expected_transition_date else None,
        },
        "2_departing_member_responsibilities": responsibilities_structured,
        "3_work_completed": completed_work,
        "4_work_in_progress": work_in_progress,
        "5_blocked_work": blocked_work,
        "6_next_actions": next_actions,
        "7_decisions_and_rationale": decisions_section,
        "8_open_questions": questions_section,
        "9_technical_architecture_and_code_areas": github_code_section,
        "10_relevant_documents_and_resources": docs_and_resources,
        "11_dependencies_and_risks": dependencies_and_risks,
        "12_knowledge_gaps": knowledge_gaps[:_MAX_SECTION_ITEMS],
        "13_recommended_incoming_priorities": priorities,
        "14_items_requiring_human_clarification": clarification_items,
    }

    snapshot = {
        # Legacy flat keys retained for backward compatibility across existing tests & UI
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
                "is_overdue": (_as_utc(t.due_date) is not None and _as_utc(t.due_date) < now and t.status not in {"completed", "cancelled"}),
            }
            for t in scoped_tasks
        ],
        "decisions": [
            {"id": d.id, "title": d.title, "status": d.status, "chosen_solution": d.chosen_solution}
            for d in decisions[:_MAX_SECTION_ITEMS]
        ],
        "open_questions": [{"id": q.id, "question": q.question, "status": q.status} for q in active_questions],
        "known_problems": [
            f"Blocked task: {t['title']}" for t in blocked_work
        ] + [f"Contradiction: {cf.claim_text}" for cf in contradicted_facts],
        "validated_facts": [
            {
                "id": f.id,
                "claim": f.claim_text,
                "origin": f.origin,
                "validation_status": f.validation_status,
                "source_ids": [sid for sid in _parse_json_id_list(f.source_ids_json) if sid in permitted_source_ids],
            }
            for f in facts[:_MAX_SECTION_ITEMS]
        ],
        "missing_knowledge": missing_knowledge,
        "notes": notes,
        # Prompt 16 structured 14-section snapshot & provenance guards
        "sections": sections,
        "abstained_areas": abstained_areas,
        "provenance_summary": {
            "permitted_source_count": len(sources),
            "clean_document_count": len(clean_docs),
            "active_repository_count": len(active_repos),
            "contradicted_fact_count": len(contradicted_facts),
            "private_ai_excluded": True,
            "generation_disclaimer": (
                "Assembled deterministically from permitted project records. "
                "Human review and explicit approval are required before treating as authoritative."
            ),
        },
    }
    return snapshot, source_ids, scoped_tasks


def build_onboarding_plan(
    db: Session,
    organization_id: str,
    project_id: str,
    handover: Handover,
    version: HandoverVersion,
    items: list[HandoverItem],
    viewer_user_id: str,
    viewer_role: str,
) -> dict[str, Any]:
    """Generate role-personalized, source-linked Day 1 and Week 1 onboarding plans without inventing deadlines."""
    corpus = _load_permitted_project_corpus(db, organization_id, project_id)
    content = _safe_json_loads(version.content_json, {})
    sections = content.get("sections", {}) if isinstance(content.get("sections"), dict) else {}
    adjustments = _safe_json_loads(handover.onboarding_adjustments_json, {})
    tasks_by_id = {t.id: t for t in corpus["tasks"]}
    users_by_id: dict[str, User] = corpus["users_by_id"]

    assigned_to_viewer = [
        it
        for it in items
        if it.proposed_owner_user_id == viewer_user_id
        or (tasks_by_id.get(it.task_id) and tasks_by_id[it.task_id].assignee_user_id == viewer_user_id)
    ]

    docs = sections.get("10_relevant_documents_and_resources") or []
    decisions = sections.get("7_decisions_and_rationale") or []
    questions = sections.get("8_open_questions") or []
    code_section = sections.get("9_technical_architecture_and_code_areas") or {}
    blocked = sections.get("5_blocked_work") or []
    wip = sections.get("4_work_in_progress") or []
    gaps = sections.get("12_knowledge_gaps") or []

    coordination_contacts = [
        {
            "user_id": pm_uid,
            "display_name": users_by_id[pm_uid].display_name if pm_uid in users_by_id else pm_uid,
            "role": role,
        }
        for pm_uid, role in corpus["member_roles"].items()
        if pm_uid != handover.departing_user_id and role in {"project_owner", "project_admin", "member"}
    ][:8]

    day_1_plan = {
        "personalized_for_role": viewer_role,
        "project_overview": sections.get("1_project_context") or {
            "project_name": corpus["project"].name,
            "description": content.get("project_context", ""),
        },
        "key_responsibilities": sections.get("2_departing_member_responsibilities") or content.get("responsibilities", []),
        "important_documentation": [
            {
                "document_id": d["document_id"],
                "title": d["title"],
                "why_it_matters": "Clean, verified project document referenced in handover scope.",
                "source_ids": [d["document_id"]],
            }
            for d in docs[:8]
        ],
        "important_decisions": [
            {
                "id": d["id"],
                "title": d["title"],
                "status": d["status"],
                "why_it_matters": f"Technical decision ({d['status']}); avoids reversing established constraints unexpectedly.",
                "source_ids": d.get("source_ids", [d["id"]]),
            }
            for d in decisions[:8]
        ],
        "relevant_repositories": code_section.get("repositories", []),
        "critical_code_areas": (code_section.get("code_components") or [])[:10],
        "active_tasks": (wip or content.get("current_tasks", []))[:10],
        "immediate_blockers": blocked[:8],
        "coordination_contacts": coordination_contacts,
        "important_unanswered_questions": questions[:8],
        "adjusted_focus": adjustments.get("day_1_focus", []),
    }

    tasks_to_understand = []
    tasks_to_continue = []
    for it in items:
        t = tasks_by_id.get(it.task_id)
        title = t.title if t else f"Task {it.task_id}"
        entry = {
            "task_id": it.task_id,
            "title": title,
            "task_status": it.task_status_snapshot,
            "disposition": it.disposition,
            "proposed_for_you": it.proposed_owner_user_id == viewer_user_id,
            "ownership_confirmed": it.ownership_confirmed,
            "why_it_matters": (
                it.rationale or "Assigned handover disposition from departing member."
            )
            + (" (Pending explicit confirmation; do not assume task acceptance.)" if not it.ownership_confirmed else ""),
            "required_next_action": it.required_next_action or "Confirm scope and next action with project lead.",
            "source_ids": [it.task_id],
        }
        if it.disposition in {"continue_as_is", "needs_rework"} and (it.proposed_owner_user_id == viewer_user_id or not assigned_to_viewer):
            tasks_to_continue.append(entry)
        else:
            tasks_to_understand.append(entry)

    week_1_plan = {
        "tasks_to_understand": tasks_to_understand[:15],
        "tasks_to_continue": tasks_to_continue[:15],
        "dependencies_to_resolve": [
            {
                "task_id": b["task_id"],
                "title": b["title"],
                "unresolved_dependency_ids": b.get("unresolved_dependency_ids", []),
                "why_it_matters": "Blocked work prevents downstream continuity milestones.",
                "source_ids": b.get("source_ids", [b["task_id"]]),
            }
            for b in blocked[:10]
        ],
        "architecture_areas_to_inspect": [
            {
                "component_id": c["id"],
                "name": c["name"],
                "repo_path": c.get("repo_path", ""),
                "why_it_matters": f"Key Code Map component ({c.get('component_type', 'component')}) in handover scope.",
                "source_ids": [c["id"]],
            }
            for c in (code_section.get("code_components") or [])[:10]
        ],
        "decisions_to_review": day_1_plan["important_decisions"],
        "open_questions_to_investigate": questions[:10],
        "knowledge_gaps_to_clarify": gaps[:10],
        "suggested_checkpoints": adjustments.get("checkpoints")
        or [
            "Confirm handover scope and ask clarifying questions before modifying core modules.",
            "Verify proposed task dispositions and confirm ownership transfer with the project lead.",
            "Document answers to open questions and submit onboarding acknowledgement.",
        ],
        "adjusted_focus": adjustments.get("week_1_focus", []),
        "adjustment_notes": adjustments.get("notes", ""),
        "deadline_policy": "No synthetic deadlines or automatic commitments are manufactured; confirm schedule with project lead.",
    }

    return {
        "day_1_plan": day_1_plan,
        "week_1_plan": week_1_plan,
        "personalized_for_user_id": viewer_user_id,
        "personalized_for_role": viewer_role,
    }
