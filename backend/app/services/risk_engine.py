from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.integrations.github_analysis import compute_knowledge_risk_signals
from backend.app.models.handover import Handover, HandoverItem, HandoverVersion
from backend.app.models.knowledge import CorrectionRequest, KnowledgeFact, ProjectRisk
from backend.app.services.handover_intelligence import _load_permitted_project_corpus

SEVERITY_RANK: dict[str, int] = {
    "critical": 4,
    "high": 3,
    "medium": 2,
    "low": 1,
}

SEVERITY_CRITERIA: dict[str, str] = {
    "critical": "Immediate continuity or security/isolation blocker affecting critical project assets.",
    "high": "High-impact knowledge gap, blocked/high-priority unowned work, or active contradiction.",
    "medium": "Moderate continuity, coverage, or staleness risk requiring scheduled team attention.",
    "low": "Informational or low-urgency freshness/insufficient-data signal.",
}

CATEGORY_ORDER: dict[str, int] = {
    "documentation": 1,
    "ownership": 2,
    "knowledge_coverage": 3,
    "freshness": 4,
    "consistency": 5,
}


@dataclass(frozen=True)
class RiskEngineConfig:
    stale_decision_days: int = 90
    stale_document_days: int = 90
    stale_fact_days: int = 90
    large_change_line_threshold: int = 150
    single_member_concentration_ratio: float = 0.70
    min_commits_for_concentration: int = 3
    min_area_docs_threshold: int = 1
    max_risks_per_category: int = 25


@dataclass
class RiskCandidate:
    risk_key: str
    category: str
    risk_type: str
    severity: str
    title: str
    description: str
    subject_type: str
    subject_id: str
    evidence_classification: str
    evidence_refs: list[dict[str, str]]
    recommended_action: str


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _parse_json_list(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return [str(x) for x in parsed if x is not None]
    except Exception:
        pass
    return []


def _make_key(risk_type: str, subject_type: str, subject_id: str) -> str:
    raw = f"{risk_type}:{subject_type}:{subject_id}".strip()
    return raw[:160]


def _pick_higher_severity(a: str, b: str) -> str:
    return a if SEVERITY_RANK.get(a, 0) >= SEVERITY_RANK.get(b, 0) else b


def _signal_category(signal_type: str) -> str:
    if signal_type == "unowned_module":
        return "ownership"
    return "documentation"


def _recommended_action_for_signal(risk_type: str) -> str:
    mapping = {
        "undocumented_hotspot": "Document the module architecture and link recent commits to a task or decision.",
        "migration_without_decision": "Record a Technical Decision explaining the schema migration rationale and rollback plan.",
        "security_change_without_decision": "Document security-sensitive changes in a Technical Decision and verify review coverage.",
        "large_unlinked_change": "Link this large commit to an active task or technical decision for traceability.",
        "unowned_module": "Assign a primary owner to this Code Map component.",
        "unassigned_active_task": "Assign a responsible project member to this task.",
        "unowned_critical_component": "Assign an owner to this component in the Code Map.",
        "single_member_concentration": "Pair-review recent changes and capture architectural notes in shared knowledge or a handover.",
        "unclear_handover_ownership": "Specify both departing and incoming members on the handover record.",
        "decision_without_supporting_sources": "Attach or link supporting documents, commits, or source records to this decision.",
        "unresolved_open_question": "Answer and resolve the open question or link it to a Technical Decision.",
        "fact_without_source_evidence": "Verify this fact and link a clean source document or commit.",
        "insufficient_area_documentation": "Upload architecture or onboarding documentation covering the project's Code Map components.",
        "incomplete_handover_coverage": "Populate handover items covering active tasks, decisions, and risks before review.",
        "insufficient_evidence": "Upload project documentation, record decisions, or connect a GitHub repository.",
        "stale_decision": "Review this decision to confirm it still reflects current architecture.",
        "stale_documentation": "Verify whether this document is still accurate or upload a new version.",
        "stale_knowledge_fact": "Re-verify or supersede this knowledge fact.",
        "contradictory_knowledge_facts": "Reconcile conflicting knowledge facts and supersede outdated entries.",
        "pending_correction_request": "Approve or reject the pending correction request in the Knowledge tab.",
        "unverified_ai_claims": "Review and verify or reject this AI-extracted claim.",
        "conflicting_decisions": "Supersede the outdated decision so only one authoritative decision remains accepted.",
    }
    return mapping.get(risk_type, "Review and link supporting project documentation.")


def detect_project_risk_candidates(
    db: Session,
    *,
    organization_id: str,
    project_id: str,
    config: RiskEngineConfig | None = None,
    now: datetime | None = None,
) -> list[RiskCandidate]:
    cfg = config or RiskEngineConfig()
    ref_now = _ensure_utc(now) or datetime.now(UTC)

    corpus = _load_permitted_project_corpus(db, organization_id, project_id)
    tasks = corpus["tasks"]
    decisions = corpus["decisions"]
    questions = corpus["questions"]
    components = corpus["components"]
    clean_docs = corpus["clean_docs"]
    permitted_source_ids: set[str] = corpus["permitted_source_ids"]
    permitted_facts: list[KnowledgeFact] = corpus["permitted_facts"]
    active_repos = corpus["active_repos"]
    commits = corpus["commits"]
    changed_files = corpus["changed_files"]
    contrib_links = corpus["contrib_links"]
    approved_handovers = corpus["approved_handovers"]

    all_handovers = list(
        db.scalars(
            select(Handover)
            .where(
                Handover.organization_id == organization_id,
                Handover.project_id == project_id,
                Handover.status != "cancelled",
            )
            .order_by(Handover.updated_at.desc())
            .limit(30)
        ).all()
    )
    handover_ids = [h.id for h in all_handovers]
    handover_items_by_hid: dict[str, list[HandoverItem]] = {hid: [] for hid in handover_ids}
    if handover_ids:
        versions = list(
            db.scalars(
                select(HandoverVersion).where(
                    HandoverVersion.organization_id == organization_id,
                    HandoverVersion.handover_id.in_(handover_ids),
                )
            ).all()
        )
        ver_to_hid = {v.id: v.handover_id for v in versions}
        if ver_to_hid:
            items = list(
                db.scalars(
                    select(HandoverItem).where(
                        HandoverItem.organization_id == organization_id,
                        HandoverItem.handover_version_id.in_(list(ver_to_hid.keys())),
                    )
                ).all()
            )
            for item in items:
                hid = ver_to_hid.get(item.handover_version_id)
                if hid:
                    handover_items_by_hid.setdefault(hid, []).append(item)

    correction_requests = list(
        db.scalars(
            select(CorrectionRequest)
            .where(
                CorrectionRequest.organization_id == organization_id,
                CorrectionRequest.project_id == project_id,
                CorrectionRequest.status == "pending",
            )
            .order_by(CorrectionRequest.created_at.desc())
            .limit(50)
        ).all()
    )

    all_project_facts = list(
        db.scalars(
            select(KnowledgeFact)
            .where(
                KnowledgeFact.organization_id == organization_id,
                KnowledgeFact.project_id == project_id,
            )
            .order_by(KnowledgeFact.updated_at.desc())
            .limit(200)
        ).all()
    )

    # Empty / no-data guard: never fabricate risks when no substantive artifacts exist
    has_any_data = any(
        [
            clean_docs,
            permitted_facts,
            all_project_facts,
            decisions,
            questions,
            tasks,
            components,
            commits,
            all_handovers,
            approved_handovers,
            correction_requests,
        ]
    )
    if not has_any_data:
        return [
            RiskCandidate(
                risk_key=_make_key("insufficient_evidence", "project", project_id),
                category="knowledge_coverage",
                risk_type="insufficient_evidence",
                severity="low",
                title="Insufficient project evidence for full risk analysis",
                description=(
                    "No documents, tasks, decisions, code components, or repository commits are available yet. "
                    "Connect a repository or upload project documentation to enable deeper risk detection."
                ),
                subject_type="project",
                subject_id=project_id,
                evidence_classification="insufficient",
                evidence_refs=[{"type": "project", "id": project_id, "label": "Empty project corpus"}],
                recommended_action="Upload project documentation, record decisions, or connect a GitHub repository.",
            )
        ]

    candidates: dict[str, RiskCandidate] = {}

    def _add(c: RiskCandidate) -> None:
        existing = candidates.get(c.risk_key)
        if existing is None:
            candidates[c.risk_key] = c
            return
        # Deduplicate deterministically, keeping higher severity and merged evidence refs
        merged_refs = list(existing.evidence_refs)
        seen_ref_keys = {(r.get("type"), r.get("id")) for r in merged_refs}
        for ref in c.evidence_refs:
            rk = (ref.get("type"), ref.get("id"))
            if rk not in seen_ref_keys:
                merged_refs.append(ref)
                seen_ref_keys.add(rk)
        candidates[c.risk_key] = RiskCandidate(
            risk_key=existing.risk_key,
            category=existing.category,
            risk_type=existing.risk_type,
            severity=_pick_higher_severity(existing.severity, c.severity),
            title=existing.title,
            description=existing.description,
            subject_type=existing.subject_type,
            subject_id=existing.subject_id,
            evidence_classification=existing.evidence_classification,
            evidence_refs=merged_refs[:10],
            recommended_action=existing.recommended_action,
        )

    # ------------------------------------------------------------------
    # Category A: Documentation (reusing compute_knowledge_risk_signals)
    # ------------------------------------------------------------------
    unowned_module_refs: set[str] = set()
    github_signals = compute_knowledge_risk_signals(
        repos=active_repos,
        commits=commits,
        changed_files=changed_files,
        links=contrib_links,
        decisions=decisions,
        code_components=components,
    )
    for sig in github_signals:
        sig_type = str(sig.get("signal_type", "undocumented_hotspot"))
        subj_type = str(sig.get("subject_type", "repository"))
        subj_ref = str(sig.get("subject_ref", project_id))
        ev_ids = [str(x) for x in (sig.get("evidence_ids") or [])]
        cat = _signal_category(sig_type)
        if sig_type == "unowned_module":
            unowned_module_refs.add(subj_ref)
        ev_class = "explicit" if sig_type in {"migration_without_decision", "security_change_without_decision", "unowned_module"} else "inferred"
        _add(
            RiskCandidate(
                risk_key=_make_key(sig_type, subj_type, subj_ref),
                category=cat,
                risk_type=sig_type,
                severity=str(sig.get("severity", "medium")),
                title=str(sig.get("title", sig_type)),
                description=str(sig.get("description", "")),
                subject_type=subj_type,
                subject_id=subj_ref,
                evidence_classification=ev_class,
                evidence_refs=[{"type": subj_type, "id": eid, "label": eid} for eid in ev_ids[:8]]
                or [{"type": subj_type, "id": subj_ref, "label": subj_ref}],
                recommended_action=_recommended_action_for_signal(sig_type),
            )
        )

    # Additional large_unlinked_change check when changed_files line deltas exceed threshold
    linked_commit_ids = {
        link.commit_id for link in contrib_links if link.commit_id and link.link_status != "rejected"
    }
    files_by_commit: dict[str, list[Any]] = {}
    for cf in changed_files:
        files_by_commit.setdefault(cf.commit_id, []).append(cf)
    for commit in commits:
        if commit.id in linked_commit_ids:
            continue
        c_files = files_by_commit.get(commit.id, [])
        total_lines = sum(int(getattr(cf, "additions", 0) or 0) + int(getattr(cf, "deletions", 0) or 0) for cf in c_files)
        if total_lines >= cfg.large_change_line_threshold:
            short_sha = (commit.sha or commit.id)[:8]
            _add(
                RiskCandidate(
                    risk_key=_make_key("large_unlinked_change", "commit", commit.id),
                    category="documentation",
                    risk_type="large_unlinked_change",
                    severity="high" if total_lines >= cfg.large_change_line_threshold * 2 else "medium",
                    title=f"Large unlinked commit {short_sha} ({total_lines} lines)",
                    description=(
                        f"Commit {short_sha} modified {total_lines} lines across {len(c_files)} file(s) "
                        "without a confirmed link to a task, decision, or handover item."
                    ),
                    subject_type="commit",
                    subject_id=commit.id,
                    evidence_classification="explicit",
                    evidence_refs=[
                        {"type": "commit", "id": commit.id, "label": f"Commit {short_sha} ({total_lines} lines)"}
                    ],
                    recommended_action="Link this commit to a task or record a Technical Decision explaining the change.",
                )
            )

    # ------------------------------------------------------------------
    # Category B: Ownership
    # ------------------------------------------------------------------
    for task in tasks:
        if task.status in {"todo", "in_progress", "blocked", "review"} and not task.assignee_user_id:
            sev = "high" if (task.priority in {"critical", "high"} or task.status == "blocked") else "medium"
            _add(
                RiskCandidate(
                    risk_key=_make_key("unassigned_active_task", "task", task.id),
                    category="ownership",
                    risk_type="unassigned_active_task",
                    severity=sev,
                    title=f"Unassigned active task: {task.title}",
                    description=f"Task '{task.title}' is '{task.status}' with priority '{task.priority}' and has no assigned owner.",
                    subject_type="task",
                    subject_id=task.id,
                    evidence_classification="explicit",
                    evidence_refs=[{"type": "task", "id": task.id, "label": task.title}],
                    recommended_action="Assign a responsible project member to this task.",
                )
            )

    for comp in components:
        if comp.owner_user_id:
            continue
        # Deduplicate against unowned_module from github_analysis
        if comp.id in unowned_module_refs or comp.name in unowned_module_refs or (comp.repo_path and comp.repo_path in unowned_module_refs):
            continue
        sev = "high" if comp.component_type in {"service", "module", "api", "database"} else "medium"
        _add(
            RiskCandidate(
                risk_key=_make_key("unowned_critical_component", "code_component", comp.id),
                category="ownership",
                risk_type="unowned_critical_component",
                severity=sev,
                title=f"Unowned Code Map component: {comp.name}",
                description=f"Code Map component '{comp.name}' has no assigned owner.",
                subject_type="code_component",
                subject_id=comp.id,
                evidence_classification="explicit",
                evidence_refs=[{"type": "code_component", "id": comp.id, "label": comp.name}],
                recommended_action="Assign an owner to this component in the Code Map.",
            )
        )

    if len(commits) >= cfg.min_commits_for_concentration:
        author_counts: dict[str, int] = {}
        for commit in commits:
            author_key = (getattr(commit, "author_email", None) or commit.author_login or commit.author_name or "").strip().lower()
            if not author_key:
                author_key = "unknown"
            author_counts[author_key] = author_counts.get(author_key, 0) + 1
        if author_counts:
            top_author, top_count = max(author_counts.items(), key=lambda kv: (kv[1], kv[0]))
            ratio = top_count / len(commits)
            if ratio >= cfg.single_member_concentration_ratio:
                pct = round(ratio * 100)
                _add(
                    RiskCandidate(
                        risk_key=_make_key("single_member_concentration", "project", project_id),
                        category="ownership",
                        risk_type="single_member_concentration",
                        severity="high" if ratio >= 0.85 else "medium",
                        title=f"Single-member commit concentration ({pct}%)",
                        description=(
                            f"Author '{top_author}' accounts for {top_count} of {len(commits)} recent commits ({pct}%), "
                            "creating a knowledge-continuity bus-factor risk."
                        ),
                        subject_type="project",
                        subject_id=project_id,
                        evidence_classification="inferred",
                        evidence_refs=[
                            {
                                "type": "commit",
                                "id": c.id,
                                "label": (c.sha or c.id)[:8],
                            }
                            for c in commits[:5]
                        ],
                        recommended_action="Pair-review recent changes and capture architectural notes in shared knowledge or a handover.",
                    )
                )

    for ho in all_handovers:
        if not ho.incoming_user_id or not ho.departing_user_id:
            _add(
                RiskCandidate(
                    risk_key=_make_key("unclear_handover_ownership", "handover", ho.id),
                    category="ownership",
                    risk_type="unclear_handover_ownership",
                    severity="high" if ho.status in {"in_review", "pending_acknowledgement"} else "medium",
                    title=f"Unclear ownership in handover '{ho.title}'",
                    description="Handover record is missing either a departing or incoming owner assignment.",
                    subject_type="handover",
                    subject_id=ho.id,
                    evidence_classification="explicit",
                    evidence_refs=[{"type": "handover", "id": ho.id, "label": ho.title}],
                    recommended_action="Specify both departing and incoming members on the handover record.",
                )
            )

    # ------------------------------------------------------------------
    # Category C: Knowledge Coverage
    # ------------------------------------------------------------------
    for dec in decisions:
        if dec.status not in {"accepted", "proposed"}:
            continue
        dec_sources = _parse_json_list(dec.supporting_source_ids_json)
        valid_dec_sources = [sid for sid in dec_sources if sid in permitted_source_ids]
        if not valid_dec_sources:
            _add(
                RiskCandidate(
                    risk_key=_make_key("decision_without_supporting_sources", "decision", dec.id),
                    category="knowledge_coverage",
                    risk_type="decision_without_supporting_sources",
                    severity="medium",
                    title=f"Decision lacks supporting sources: {dec.title}",
                    description=f"Technical decision '{dec.title}' has no linked supporting source evidence.",
                    subject_type="decision",
                    subject_id=dec.id,
                    evidence_classification="explicit",
                    evidence_refs=[{"type": "decision", "id": dec.id, "label": dec.title}],
                    recommended_action="Attach or link supporting documents, commits, or source records to this decision.",
                )
            )

    for q in questions:
        if q.status in {"open", "unresolved"}:
            sev = "high" if q.priority in {"critical", "high"} else "medium"
            _add(
                RiskCandidate(
                    risk_key=_make_key("unresolved_open_question", "open_question", q.id),
                    category="knowledge_coverage",
                    risk_type="unresolved_open_question",
                    severity=sev,
                    title=f"Unresolved open question: {q.question[:120]}",
                    description=f"Open question '{q.question}' (priority: {q.priority}) remains unresolved.",
                    subject_type="open_question",
                    subject_id=q.id,
                    evidence_classification="explicit",
                    evidence_refs=[{"type": "open_question", "id": q.id, "label": q.question[:120]}],
                    recommended_action="Answer and resolve the open question or link it to a Technical Decision.",
                )
            )

    for fact in permitted_facts:
        if fact.superseded_by_id or fact.review_status in {"superseded", "rejected"}:
            continue
        f_sources = _parse_json_list(fact.source_ids_json)
        valid_f_sources = [sid for sid in f_sources if sid in permitted_source_ids]
        if not valid_f_sources:
            fact_label = fact.claim_text[:100]
            _add(
                RiskCandidate(
                    risk_key=_make_key("fact_without_source_evidence", "knowledge_fact", fact.id),
                    category="knowledge_coverage",
                    risk_type="fact_without_source_evidence",
                    severity="medium",
                    title=f"Knowledge fact lacks source evidence: {fact_label}",
                    description=f"Knowledge fact '{fact_label}' has no valid linked source evidence.",
                    subject_type="knowledge_fact",
                    subject_id=fact.id,
                    evidence_classification="explicit",
                    evidence_refs=[{"type": "knowledge_fact", "id": fact.id, "label": fact_label}],
                    recommended_action="Verify this fact and link a clean source document or commit.",
                )
            )

    if len(components) > 0 and len(clean_docs) < cfg.min_area_docs_threshold:
        _add(
            RiskCandidate(
                risk_key=_make_key("insufficient_area_documentation", "project", project_id),
                category="knowledge_coverage",
                risk_type="insufficient_area_documentation",
                severity="medium",
                title="Insufficient documentation for project components",
                description=(
                    f"Project defines {len(components)} Code Map component(s) but has {len(clean_docs)} clean document(s)."
                ),
                subject_type="project",
                subject_id=project_id,
                evidence_classification="inferred",
                evidence_refs=[{"type": "code_component", "id": c.id, "label": c.name} for c in components[:5]],
                recommended_action="Upload architecture or onboarding documentation covering the project's Code Map components.",
            )
        )

    for ho in all_handovers:
        if ho.status in {"draft", "in_review"} and len(handover_items_by_hid.get(ho.id, [])) == 0:
            _add(
                RiskCandidate(
                    risk_key=_make_key("incomplete_handover_coverage", "handover", ho.id),
                    category="knowledge_coverage",
                    risk_type="incomplete_handover_coverage",
                    severity="medium",
                    title=f"Handover '{ho.title}' has no handover items",
                    description=f"Handover '{ho.title}' is in '{ho.status}' status with zero structured handover items.",
                    subject_type="handover",
                    subject_id=ho.id,
                    evidence_classification="explicit",
                    evidence_refs=[{"type": "handover", "id": ho.id, "label": ho.title}],
                    recommended_action="Populate handover items covering active tasks, decisions, and risks before review.",
                )
            )

    # ------------------------------------------------------------------
    # Category D: Freshness
    # ------------------------------------------------------------------
    decision_cutoff = ref_now - timedelta(days=cfg.stale_decision_days)
    for dec in decisions:
        if dec.status != "accepted":
            continue
        dec_ts = _ensure_utc(dec.updated_at or dec.created_at)
        if dec_ts and dec_ts < decision_cutoff:
            age_days = (ref_now - dec_ts).days
            _add(
                RiskCandidate(
                    risk_key=_make_key("stale_decision", "decision", dec.id),
                    category="freshness",
                    risk_type="stale_decision",
                    severity="medium",
                    title=f"Stale technical decision ({age_days}d): {dec.title}",
                    description=f"Accepted decision '{dec.title}' has not been reviewed or updated in {age_days} days.",
                    subject_type="decision",
                    subject_id=dec.id,
                    evidence_classification="explicit",
                    evidence_refs=[{"type": "decision", "id": dec.id, "label": dec.title}],
                    recommended_action="Review this decision to confirm it still reflects current architecture.",
                )
            )

    doc_cutoff = ref_now - timedelta(days=cfg.stale_document_days)
    for doc in clean_docs:
        doc_ts = _ensure_utc(doc.updated_at or doc.created_at)
        if doc_ts and doc_ts < doc_cutoff:
            age_days = (ref_now - doc_ts).days
            _add(
                RiskCandidate(
                    risk_key=_make_key("stale_documentation", "document", doc.id),
                    category="freshness",
                    risk_type="stale_documentation",
                    severity="low",
                    title=f"Stale documentation ({age_days}d): {doc.title}",
                    description=f"Document '{doc.title}' has not been updated in {age_days} days.",
                    subject_type="document",
                    subject_id=doc.id,
                    evidence_classification="explicit",
                    evidence_refs=[{"type": "document", "id": doc.id, "label": doc.title}],
                    recommended_action="Verify whether this document is still accurate or upload a new version.",
                )
            )

    fact_cutoff = ref_now - timedelta(days=cfg.stale_fact_days)
    for fact in permitted_facts:
        if fact.superseded_by_id or fact.review_status in {"superseded", "rejected"}:
            continue
        fact_ts = _ensure_utc(fact.updated_at or fact.created_at)
        if fact_ts and fact_ts < fact_cutoff:
            age_days = (ref_now - fact_ts).days
            fact_label = fact.claim_text[:100]
            _add(
                RiskCandidate(
                    risk_key=_make_key("stale_knowledge_fact", "knowledge_fact", fact.id),
                    category="freshness",
                    risk_type="stale_knowledge_fact",
                    severity="low",
                    title=f"Stale knowledge fact ({age_days}d): {fact_label}",
                    description=f"Knowledge fact '{fact_label}' has not been re-verified in {age_days} days.",
                    subject_type="knowledge_fact",
                    subject_id=fact.id,
                    evidence_classification="explicit",
                    evidence_refs=[{"type": "knowledge_fact", "id": fact.id, "label": fact_label}],
                    recommended_action="Re-verify or supersede this knowledge fact.",
                )
            )

    # ------------------------------------------------------------------
    # Category E: Consistency
    # ------------------------------------------------------------------
    for fact in all_project_facts:
        contradicts_ids = _parse_json_list(fact.contradicts_fact_ids_json)
        if fact.validation_status in {"conflicting_evidence", "disputed", "invalidated"} or fact.review_status == "flagged" or contradicts_ids:
            fact_label = fact.claim_text[:100]
            _add(
                RiskCandidate(
                    risk_key=_make_key("contradictory_knowledge_facts", "knowledge_fact", fact.id),
                    category="consistency",
                    risk_type="contradictory_knowledge_facts",
                    severity="high" if (fact.validation_status == "conflicting_evidence" or contradicts_ids) else "medium",
                    title=f"Disputed or conflicting knowledge fact: {fact_label}",
                    description=f"Knowledge fact '{fact_label}' has validation '{fact.validation_status}' (review: '{fact.review_status}') and requires resolution.",
                    subject_type="knowledge_fact",
                    subject_id=fact.id,
                    evidence_classification="explicit",
                    evidence_refs=[{"type": "knowledge_fact", "id": fact.id, "label": fact_label}],
                    recommended_action="Review conflicting evidence and resolve or supersede the disputed fact.",
                )
            )

    for corr in correction_requests:
        _add(
            RiskCandidate(
                risk_key=_make_key("pending_correction_request", "correction_request", corr.id),
                category="consistency",
                risk_type="pending_correction_request",
                severity="medium",
                title=f"Pending knowledge correction for fact {corr.fact_id[:8]}",
                description=f"A correction request on fact '{corr.fact_id}' is awaiting review: {corr.suggested_correction[:160]}",
                subject_type="correction_request",
                subject_id=corr.id,
                evidence_classification="explicit",
                evidence_refs=[{"type": "correction_request", "id": corr.id, "label": corr.suggested_correction[:80]}],
                recommended_action="Approve or reject the pending correction request in the Knowledge tab.",
            )
        )

    for fact in permitted_facts:
        if fact.superseded_by_id or fact.review_status in {"superseded", "rejected"}:
            continue
        if fact.origin in {"model_derived_not_source_verified", "ai_derived", "ai_extracted", "ai_inferred"} and fact.review_status in {"unreviewed", "pending"}:
            fact_label = fact.claim_text[:100]
            _add(
                RiskCandidate(
                    risk_key=_make_key("unverified_ai_claims", "knowledge_fact", fact.id),
                    category="consistency",
                    risk_type="unverified_ai_claims",
                    severity="medium",
                    title=f"Unverified AI-extracted claim: {fact_label}",
                    description=f"AI-originated fact '{fact_label}' (origin: {fact.origin}) has not been human-verified.",
                    subject_type="knowledge_fact",
                    subject_id=fact.id,
                    evidence_classification="explicit",
                    evidence_refs=[{"type": "knowledge_fact", "id": fact.id, "label": fact_label}],
                    recommended_action="Review and verify or reject this AI-extracted claim.",
                )
            )

    accepted_decisions = [d for d in decisions if d.status == "accepted"]
    if len(accepted_decisions) >= 2:
        by_norm_title: dict[str, list[Any]] = {}
        for dec in accepted_decisions:
            nt = dec.title.strip().lower()
            if nt:
                by_norm_title.setdefault(nt, []).append(dec)
        for nt, decs in by_norm_title.items():
            if len(decs) >= 2:
                distinct_solutions = {d.chosen_solution.strip().lower() for d in decs if d.chosen_solution}
                if len(distinct_solutions) >= 2:
                    primary_dec = decs[0]
                    _add(
                        RiskCandidate(
                            risk_key=_make_key("conflicting_decisions", "decision", primary_dec.id),
                            category="consistency",
                            risk_type="conflicting_decisions",
                            severity="high",
                            title=f"Conflicting accepted decisions: {primary_dec.title}",
                            description=f"Multiple accepted decisions share '{primary_dec.title}' with differing chosen solutions.",
                            subject_type="decision",
                            subject_id=primary_dec.id,
                            evidence_classification="inferred",
                            evidence_refs=[{"type": "decision", "id": d.id, "label": d.title} for d in decs[:5]],
                            recommended_action="Supersede the outdated decision so only one authoritative decision remains accepted.",
                        )
                    )

    # Sort deterministically and cap per category
    ordered = sorted(
        candidates.values(),
        key=lambda c: (
            -SEVERITY_RANK.get(c.severity, 0),
            CATEGORY_ORDER.get(c.category, 99),
            c.risk_type,
            c.subject_id,
            c.risk_key,
        ),
    )
    per_cat_counts: dict[str, int] = {}
    bounded: list[RiskCandidate] = []
    for cand in ordered:
        cnt = per_cat_counts.get(cand.category, 0)
        if cnt >= cfg.max_risks_per_category:
            continue
        per_cat_counts[cand.category] = cnt + 1
        bounded.append(cand)
    return bounded


def evaluate_project_risks(
    db: Session,
    *,
    organization_id: str,
    project_id: str,
    config: RiskEngineConfig | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    ref_now = _ensure_utc(now) or datetime.now(UTC)
    candidates = detect_project_risk_candidates(
        db,
        organization_id=organization_id,
        project_id=project_id,
        config=config,
        now=ref_now,
    )

    existing_rows = list(
        db.scalars(
            select(ProjectRisk).where(
                ProjectRisk.organization_id == organization_id,
                ProjectRisk.project_id == project_id,
            )
        ).all()
    )
    existing_by_key = {row.risk_key: row for row in existing_rows}
    detected_keys = {c.risk_key for c in candidates}

    created_count = 0
    updated_count = 0
    resolved_count = 0

    for cand in candidates:
        ev_json = json.dumps(cand.evidence_refs)
        existing = existing_by_key.get(cand.risk_key)
        entity_label = cand.title[:300]
        if cand.evidence_refs:
            first_label = cand.evidence_refs[0].get("label")
            if first_label:
                entity_label = str(first_label)[:300]
        if existing is None:
            db.add(
                ProjectRisk(
                    id=str(uuid.uuid4()),
                    organization_id=organization_id,
                    project_id=project_id,
                    risk_key=cand.risk_key[:200],
                    risk_category=cand.category,
                    risk_type=cand.risk_type,
                    severity=cand.severity,
                    status="open",
                    evidence_strength=cand.evidence_classification,
                    title=cand.title[:300],
                    explanation=cand.description,
                    affected_entity_type=cand.subject_type[:48],
                    affected_entity_id=cand.subject_id[:128],
                    affected_entity_label=entity_label,
                    evidence_refs_json=ev_json,
                    rule_version="risk-engine-v1",
                    first_detected_at=ref_now,
                    last_evaluated_at=ref_now,
                    resolved_at=None,
                    created_at=ref_now,
                    updated_at=ref_now,
                )
            )
            created_count += 1
        else:
            existing.risk_category = cand.category
            existing.risk_type = cand.risk_type
            existing.severity = cand.severity
            existing.status = "open"
            existing.evidence_strength = cand.evidence_classification
            existing.title = cand.title[:300]
            existing.explanation = cand.description
            existing.affected_entity_type = cand.subject_type[:48]
            existing.affected_entity_id = cand.subject_id[:128]
            existing.affected_entity_label = entity_label
            existing.evidence_refs_json = ev_json
            existing.rule_version = "risk-engine-v1"
            existing.last_evaluated_at = ref_now
            existing.resolved_at = None
            existing.updated_at = ref_now
            updated_count += 1

    for row in existing_rows:
        if row.status == "open" and row.risk_key not in detected_keys:
            row.status = "resolved"
            row.resolved_at = ref_now
            row.updated_at = ref_now
            resolved_count += 1

    db.flush()

    final_rows = list_project_risks(
        db,
        organization_id=organization_id,
        project_id=project_id,
        status=None,
        limit=200,
        offset=0,
    )
    return {
        "evaluated_at": ref_now,
        "created_count": created_count,
        "updated_count": updated_count,
        "resolved_count": resolved_count,
        "open_count": sum(1 for r in final_rows["items"] if r["status"] == "open"),
        "items": final_rows["items"],
    }


def serialize_project_risk(row: ProjectRisk) -> dict[str, Any]:
    try:
        refs = json.loads(row.evidence_refs_json or "[]")
        if not isinstance(refs, list):
            refs = []
    except Exception:
        refs = []
    return {
        "id": row.id,
        "organization_id": row.organization_id,
        "project_id": row.project_id,
        "risk_key": row.risk_key,
        "category": row.risk_category,
        "risk_type": row.risk_type,
        "severity": row.severity,
        "status": row.status,
        "title": row.title,
        "description": row.explanation,
        "subject_type": row.affected_entity_type,
        "subject_id": row.affected_entity_id,
        "evidence_classification": row.evidence_strength,
        "evidence_refs": refs,
        "rule_version": row.rule_version,
        "affected_entity_label": row.affected_entity_label,
        "severity_criteria": SEVERITY_CRITERIA.get(row.severity, SEVERITY_CRITERIA["medium"]),
        "recommended_action": _recommended_action_for_signal(row.risk_type),
        "first_detected_at": row.first_detected_at,
        "last_detected_at": row.last_evaluated_at,
        "resolved_at": row.resolved_at,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def list_project_risks(
    db: Session,
    *,
    organization_id: str,
    project_id: str,
    category: str | None = None,
    severity: str | None = None,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    stmt = select(ProjectRisk).where(
        ProjectRisk.organization_id == organization_id,
        ProjectRisk.project_id == project_id,
    )
    if category:
        stmt = stmt.where(ProjectRisk.risk_category == category)
    if severity:
        stmt = stmt.where(ProjectRisk.severity == severity)
    if status:
        stmt = stmt.where(ProjectRisk.status == status)

    all_rows = list(db.scalars(stmt).all())
    all_rows.sort(
        key=lambda r: (
            0 if r.status == "open" else 1,
            -SEVERITY_RANK.get(r.severity, 0),
            CATEGORY_ORDER.get(r.risk_category, 99),
            r.risk_type,
            r.risk_key,
        )
    )
    total = len(all_rows)
    sliced = all_rows[offset : offset + limit]
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [serialize_project_risk(r) for r in sliced],
    }
