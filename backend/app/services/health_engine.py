"""Part 19.3: Explainable Project Health Intelligence."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.handover import Handover, HandoverItem, HandoverVersion
from backend.app.models.knowledge import CorrectionRequest, KnowledgeFact, ProjectRisk
from backend.app.services.dependency_engine import compute_project_dependencies
from backend.app.services.handover_intelligence import _load_permitted_project_corpus
from backend.app.services.risk_engine import SEVERITY_RANK

HEALTH_STATE_CRITERIA: dict[str, str] = {
    "healthy": "Substantive project data is present and no open critical, high, or medium continuity risks are active.",
    "attention_required": "Moderate continuity gaps exist (medium/high risks, unowned tasks, stale decisions, or unverified claims).",
    "at_risk": "At least one critical open risk or two or more high-severity risks threaten project continuity.",
    "insufficient_data": "Insufficient project artifacts exist to evaluate this dimension; missing data is not treated as failure.",
}


def _worst_state(states: list[str]) -> str:
    non_insufficient = [s for s in states if s != "insufficient_data"]
    if not non_insufficient:
        return "insufficient_data"
    if "at_risk" in non_insufficient:
        return "at_risk"
    if "attention_required" in non_insufficient:
        return "attention_required"
    return "healthy"


def _state_from_risks(has_data: bool, risks: list[ProjectRisk], extra_attention: bool = False) -> str:
    if not has_data:
        return "insufficient_data"
    crit = sum(1 for r in risks if r.severity == "critical")
    high = sum(1 for r in risks if r.severity == "high")
    med = sum(1 for r in risks if r.severity == "medium")
    if crit >= 1 or high >= 2:
        return "at_risk"
    if high >= 1 or med >= 1 or extra_attention:
        return "attention_required"
    return "healthy"


def assess_project_health(
    db: Session,
    *,
    organization_id: str,
    project_id: str,
) -> dict[str, Any]:
    """Produce an explainable 8-dimension project health assessment without arbitrary scores."""
    now = datetime.now(UTC)
    corpus = _load_permitted_project_corpus(db, organization_id, project_id)
    tasks = corpus["tasks"]
    decisions = corpus["decisions"]
    questions = corpus["questions"]
    components = corpus["components"]
    clean_docs = corpus["clean_docs"]
    permitted_facts = corpus["permitted_facts"]
    active_repos = corpus["active_repos"]
    commits = corpus["commits"]

    open_risks = list(
        db.scalars(
            select(ProjectRisk).where(
                ProjectRisk.organization_id == organization_id,
                ProjectRisk.project_id == project_id,
                ProjectRisk.status == "open",
            )
        ).all()
    )
    open_risks.sort(key=lambda r: (-SEVERITY_RANK.get(r.severity, 0), r.risk_key))

    handovers = list(
        db.scalars(
            select(Handover).where(
                Handover.organization_id == organization_id,
                Handover.project_id == project_id,
                Handover.status != "cancelled",
            )
        ).all()
    )
    pending_corrections = list(
        db.scalars(
            select(CorrectionRequest).where(
                CorrectionRequest.organization_id == organization_id,
                CorrectionRequest.project_id == project_id,
                CorrectionRequest.status == "pending",
            )
        ).all()
    )
    all_facts = list(
        db.scalars(
            select(KnowledgeFact).where(
                KnowledgeFact.organization_id == organization_id,
                KnowledgeFact.project_id == project_id,
            )
        ).all()
    )

    deps = compute_project_dependencies(
        db,
        organization_id=organization_id,
        project_id=project_id,
        limit=50,
        offset=0,
    )
    concentrations = deps["concentrations"]

    def _risks_by_types(types: set[str]) -> list[ProjectRisk]:
        return [r for r in open_risks if r.risk_type in types]

    active_tasks = [t for t in tasks if t.status in {"todo", "in_progress", "blocked", "review"}]
    unassigned_active = [t for t in active_tasks if not t.assignee_user_id]
    open_questions = [q for q in questions if q.status in {"open", "unresolved"}]
    high_risks = [r for r in open_risks if r.severity in {"critical", "high"}]
    stale_dec_risks = _risks_by_types({"stale_decision"})
    undoc_comp_risks = _risks_by_types({"undocumented_hotspot", "insufficient_area_documentation", "unowned_module"})
    unverified_facts = [
        f
        for f in permitted_facts
        if not f.superseded_by_id and f.review_status in {"unreviewed", "pending"}
    ]
    incomplete_handovers = [h for h in handovers if h.status in {"draft", "in_review"} or not h.incoming_user_id]
    conc_tech = [c for c in concentrations if c["concentration_type"] == "technical_area_single_contributor"]

    # 8 Dimensions
    dimensions: list[dict[str, Any]] = []

    # 1. Knowledge Coverage
    kc_risks = [r for r in open_risks if r.risk_category == "knowledge_coverage" and r.risk_type != "insufficient_evidence"]
    kc_has_data = bool(decisions or questions or permitted_facts or clean_docs or components)
    kc_state = _state_from_risks(kc_has_data, kc_risks, extra_attention=bool(open_questions))
    dimensions.append(
        {
            "dimension": "knowledge_coverage",
            "label": "Knowledge Coverage",
            "status": kc_state,
            "summary": (
                "No knowledge artifacts recorded yet."
                if not kc_has_data
                else f"{len(decisions)} decision(s), {len(permitted_facts)} fact(s), {len(open_questions)} open question(s)."
            ),
            "indicators": [
                {"name": "open_questions", "value": len(open_questions)},
                {"name": "coverage_risks", "value": len(kc_risks)},
            ]
            if kc_has_data
            else [],
            "supporting_risk_ids": [r.id for r in kc_risks[:6]],
            "data_coverage_note": "Evaluated from decisions, facts, questions, and clean documents."
            if kc_has_data
            else "Upload docs or record decisions to evaluate coverage.",
        }
    )

    # 2. Documentation Quality
    doc_risks = [r for r in open_risks if r.risk_category == "documentation"]
    doc_has_data = bool(clean_docs or commits or components)
    doc_state = _state_from_risks(doc_has_data, doc_risks)
    dimensions.append(
        {
            "dimension": "documentation_quality",
            "label": "Documentation Quality",
            "status": doc_state,
            "summary": (
                "No documents or code activity available yet."
                if not doc_has_data
                else f"{len(clean_docs)} clean document(s); {len(doc_risks)} documentation risk(s) detected."
            ),
            "indicators": [
                {"name": "clean_documents", "value": len(clean_docs)},
                {"name": "undocumented_components", "value": len(undoc_comp_risks)},
            ]
            if doc_has_data
            else [],
            "supporting_risk_ids": [r.id for r in doc_risks[:6]],
            "data_coverage_note": "Evaluated from clean documents and GitHub change signals."
            if doc_has_data
            else "Upload documents or connect a repository.",
        }
    )

    # 3. Ownership Clarity
    own_risks = [r for r in open_risks if r.risk_category == "ownership"]
    own_has_data = bool(tasks or components or handovers or commits)
    own_state = _state_from_risks(own_has_data, own_risks, extra_attention=bool(unassigned_active))
    dimensions.append(
        {
            "dimension": "ownership_clarity",
            "label": "Ownership Clarity",
            "status": own_state,
            "summary": (
                "No tasks, components, or handovers recorded yet."
                if not own_has_data
                else f"{len(unassigned_active)} unassigned active task(s); {len(own_risks)} ownership risk(s)."
            ),
            "indicators": [
                {"name": "unassigned_active_tasks", "value": len(unassigned_active)},
                {"name": "ownership_risks", "value": len(own_risks)},
            ]
            if own_has_data
            else [],
            "supporting_risk_ids": [r.id for r in own_risks[:6]],
            "data_coverage_note": "Evaluated from task assignees, Code Map owners, and commit concentration."
            if own_has_data
            else "Create tasks or Code Map components to evaluate ownership.",
        }
    )

    # 4. Unresolved Work
    blocked_tasks = [t for t in active_tasks if t.status == "blocked"]
    uw_has_data = bool(tasks or questions)
    uw_risks = _risks_by_types({"unassigned_active_task", "unresolved_open_question"})
    uw_state = (
        "insufficient_data"
        if not uw_has_data
        else (
            "at_risk"
            if len(blocked_tasks) >= 2
            else ("attention_required" if (blocked_tasks or open_questions or unassigned_active) else "healthy")
        )
    )
    dimensions.append(
        {
            "dimension": "unresolved_work",
            "label": "Unresolved Work",
            "status": uw_state,
            "summary": (
                "No tasks or open questions recorded yet."
                if not uw_has_data
                else f"{len(active_tasks)} active task(s) ({len(blocked_tasks)} blocked), {len(open_questions)} open question(s)."
            ),
            "indicators": [
                {"name": "active_tasks", "value": len(active_tasks)},
                {"name": "blocked_tasks", "value": len(blocked_tasks)},
            ]
            if uw_has_data
            else [],
            "supporting_risk_ids": [r.id for r in uw_risks[:6]],
            "data_coverage_note": "Evaluated from active/blocked tasks and open questions."
            if uw_has_data
            else "Add project tasks or questions to track unresolved work.",
        }
    )

    # 5. Decision Freshness
    fresh_risks = [r for r in open_risks if r.risk_category == "freshness"]
    fresh_has_data = bool(decisions or clean_docs or permitted_facts)
    fresh_state = _state_from_risks(fresh_has_data, fresh_risks)
    dimensions.append(
        {
            "dimension": "decision_freshness",
            "label": "Decision & Knowledge Freshness",
            "status": fresh_state,
            "summary": (
                "No decisions, docs, or facts to evaluate freshness."
                if not fresh_has_data
                else f"{len(stale_dec_risks)} stale decision(s); {len(fresh_risks)} total freshness risk(s)."
            ),
            "indicators": [
                {"name": "stale_decisions", "value": len(stale_dec_risks)},
                {"name": "freshness_risks", "value": len(fresh_risks)},
            ]
            if fresh_has_data
            else [],
            "supporting_risk_ids": [r.id for r in fresh_risks[:6]],
            "data_coverage_note": "Evaluated using configured staleness thresholds (90 days default)."
            if fresh_has_data
            else "Record decisions or documents to monitor freshness.",
        }
    )

    # 6. Knowledge Consistency
    cons_risks = [r for r in open_risks if r.risk_category == "consistency"]
    cons_has_data = bool(all_facts or decisions or pending_corrections)
    cons_state = _state_from_risks(
        cons_has_data,
        cons_risks,
        extra_attention=bool(pending_corrections or unverified_facts),
    )
    dimensions.append(
        {
            "dimension": "knowledge_consistency",
            "label": "Knowledge Consistency",
            "status": cons_state,
            "summary": (
                "No facts, decisions, or corrections recorded yet."
                if not cons_has_data
                else f"{len(pending_corrections)} pending correction(s), {len(unverified_facts)} unverified fact(s), {len(cons_risks)} consistency risk(s)."
            ),
            "indicators": [
                {"name": "pending_corrections", "value": len(pending_corrections)},
                {"name": "unverified_knowledge_facts", "value": len(unverified_facts)},
            ]
            if cons_has_data
            else [],
            "supporting_risk_ids": [r.id for r in cons_risks[:6]],
            "data_coverage_note": "Evaluated from fact validation status, corrections, and decision conflicts."
            if cons_has_data
            else "Extract or record knowledge facts to evaluate consistency.",
        }
    )

    # 7. Handover Readiness
    ho_risks = _risks_by_types({"unclear_handover_ownership", "incomplete_handover_coverage"})
    ho_has_data = bool(handovers)
    ho_state = _state_from_risks(ho_has_data, ho_risks, extra_attention=bool(incomplete_handovers))
    dimensions.append(
        {
            "dimension": "handover_readiness",
            "label": "Handover Readiness",
            "status": ho_state,
            "summary": (
                "No handover records initiated yet."
                if not ho_has_data
                else f"{len(handovers)} handover(s), {len(incomplete_handovers)} incomplete or pending."
            ),
            "indicators": [
                {"name": "incomplete_handovers", "value": len(incomplete_handovers)},
            ]
            if ho_has_data
            else [],
            "supporting_risk_ids": [r.id for r in ho_risks[:6]],
            "data_coverage_note": "Evaluated from handover lifecycle status and item coverage."
            if ho_has_data
            else "Create a handover when transitioning team responsibilities.",
        }
    )

    # 8. Technical Continuity
    tc_risks = _risks_by_types(
        {
            "single_member_concentration",
            "unowned_critical_component",
            "unowned_module",
            "undocumented_hotspot",
            "migration_without_decision",
            "security_change_without_decision",
        }
    )
    tc_has_data = bool(components or commits or active_repos)
    tc_state = _state_from_risks(tc_has_data, tc_risks, extra_attention=bool(conc_tech))
    dimensions.append(
        {
            "dimension": "technical_continuity",
            "label": "Technical Continuity",
            "status": tc_state,
            "summary": (
                "No Code Map components or repository activity recorded yet."
                if not tc_has_data
                else f"{len(components)} component(s), {len(conc_tech)} single-contributor concentration signal(s)."
            ),
            "indicators": [
                {"name": "concentrated_technical_contributions", "value": len(conc_tech)},
                {"name": "technical_continuity_risks", "value": len(tc_risks)},
            ]
            if tc_has_data
            else [],
            "supporting_risk_ids": [r.id for r in tc_risks[:6]],
            "data_coverage_note": "Evaluated from Code Map ownership and GitHub contribution distribution."
            if tc_has_data
            else "Connect a GitHub repository or define Code Map components.",
        }
    )

    overall_status = _worst_state([d["status"] for d in dimensions])

    measured_indicators: list[dict[str, Any]] = []
    if tasks:
        measured_indicators.append({"key": "unassigned_active_tasks", "label": "Active tasks without owners", "value": len(unassigned_active)})
    if questions:
        measured_indicators.append({"key": "open_questions", "label": "Open questions", "value": len(open_questions)})
    if open_risks:
        measured_indicators.append({"key": "high_severity_unresolved_risks", "label": "High/critical unresolved risks", "value": len(high_risks)})
    if decisions:
        measured_indicators.append({"key": "stale_decisions", "label": "Stale decisions", "value": len(stale_dec_risks)})
    if components:
        measured_indicators.append({"key": "undocumented_components", "label": "Undocumented components", "value": len(undoc_comp_risks)})
    if permitted_facts:
        measured_indicators.append({"key": "unverified_knowledge_facts", "label": "Unverified knowledge facts", "value": len(unverified_facts)})
    if handovers:
        measured_indicators.append({"key": "incomplete_handovers", "label": "Incomplete handovers", "value": len(incomplete_handovers)})
    if commits and components:
        measured_indicators.append({"key": "concentrated_technical_contributions", "label": "Concentrated technical areas", "value": len(conc_tech)})

    limitations: list[str] = []
    if not clean_docs:
        limitations.append("No clean project documents have been uploaded.")
    if not active_repos:
        limitations.append("No active GitHub repository is connected.")
    if not components:
        limitations.append("No Code Map components are defined.")
    if not handovers:
        limitations.append("No handover records exist yet.")

    last_eval_dt = max(
        (r.last_evaluated_at for r in open_risks if r.last_evaluated_at is not None),
        default=now,
    )
    if last_eval_dt.tzinfo is None:
        last_eval_dt = last_eval_dt.replace(tzinfo=UTC)

    if overall_status == "insufficient_data":
        next_action = "Upload project documentation, record key decisions, or connect a GitHub repository to establish baseline intelligence."
    elif high_risks:
        next_action = f"Address top {high_risks[0].severity} risk: {high_risks[0].title}"
    elif open_risks:
        next_action = f"Review open continuity risk: {open_risks[0].title}"
    elif unassigned_active:
        next_action = f"Assign owners to {len(unassigned_active)} active task(s)."
    else:
        next_action = "Project health is healthy; run periodic risk evaluations as new changes land."

    return {
        "overall_status": overall_status,
        "state_criteria": HEALTH_STATE_CRITERIA,
        "dimensions": dimensions,
        "measured_indicators": measured_indicators,
        "supporting_risk_refs": [
            {"id": r.id, "risk_key": r.risk_key, "severity": r.severity, "category": r.risk_category, "title": r.title}
            for r in open_risks[:12]
        ],
        "evidence_refs": [
            {"type": "document", "id": d.id, "label": d.title} for d in clean_docs[:4]
        ] + [
            {"type": "decision", "id": dec.id, "label": dec.title} for dec in decisions[:4]
        ],
        "last_evaluated_at": last_eval_dt.isoformat(),
        "data_coverage_limitations": limitations,
        "recommended_next_action": next_action,
    }
