"""Part 19.2: Deterministic Knowledge Dependency & Concentration Engine."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.handover import Handover
from backend.app.models.knowledge import ProjectRisk
from backend.app.services.handover_intelligence import (
    _load_permitted_project_corpus,
    _member_matches_github_author,
)


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC).isoformat()
    return dt.astimezone(UTC).isoformat()


def _dep_id(source_type: str, source_id: str, rel: str, target_type: str, target_id: str) -> str:
    raw = f"{source_type}:{source_id}:{rel}:{target_type}:{target_id}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def compute_project_dependencies(
    db: Session,
    *,
    organization_id: str,
    project_id: str,
    classification: str | None = None,
    member_id: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    """Derive explicit, inferred, and unknown knowledge dependencies and concentration signals."""
    corpus = _load_permitted_project_corpus(db, organization_id, project_id)
    users_by_id = corpus["users_by_id"]
    member_roles = corpus["member_roles"]
    tasks = corpus["tasks"]
    decisions = corpus["decisions"]
    components = corpus["components"]
    relationships = corpus["relationships"]
    clean_docs = corpus["clean_docs"]
    commits = corpus["commits"]
    changed_files = corpus["changed_files"]
    contrib_links = corpus["contrib_links"]
    active_repos = corpus["active_repos"]

    handovers = list(
        db.scalars(
            select(Handover)
            .where(
                Handover.organization_id == organization_id,
                Handover.project_id == project_id,
                Handover.status != "cancelled",
            )
            .order_by(Handover.updated_at.desc())
            .limit(40)
        ).all()
    )

    open_risks = list(
        db.scalars(
            select(ProjectRisk).where(
                ProjectRisk.organization_id == organization_id,
                ProjectRisk.project_id == project_id,
                ProjectRisk.status == "open",
            )
        ).all()
    )
    risks_by_entity: dict[str, list[dict[str, str]]] = {}
    for r in open_risks:
        risks_by_entity.setdefault(r.affected_entity_id, []).append(
            {"id": r.id, "risk_key": r.risk_key, "severity": r.severity, "title": r.title}
        )

    def _user_label(uid: str) -> str:
        u = users_by_id.get(uid)
        if u is None:
            return uid
        return u.display_name or u.email

    deps: dict[str, dict[str, Any]] = {}

    def _add_dep(
        *,
        source_type: str,
        source_id: str,
        source_label: str,
        target_type: str,
        target_id: str,
        target_label: str,
        relationship_type: str,
        dep_classification: str,
        confidence: float,
        evidence: dict[str, str],
        observed_at: datetime | None,
    ) -> None:
        did = _dep_id(source_type, source_id, relationship_type, target_type, target_id)
        risk_refs = []
        seen_r: set[str] = set()
        for ref in [*risks_by_entity.get(source_id, []), *risks_by_entity.get(target_id, [])]:
            if ref["id"] not in seen_r:
                risk_refs.append(ref)
                seen_r.add(ref["id"])
        obs_iso = _iso(observed_at)
        existing = deps.get(did)
        if existing is None:
            deps[did] = {
                "id": did,
                "source_type": source_type,
                "source_id": source_id,
                "source_label": source_label,
                "target_type": target_type,
                "target_id": target_id,
                "target_label": target_label,
                "relationship_type": relationship_type,
                "classification": dep_classification,
                "confidence": confidence,
                "evidence_strength": "insufficient" if dep_classification == "unknown" else dep_classification,
                "supporting_evidence": [evidence],
                "last_observed_at": obs_iso,
                "risk_refs": risk_refs[:6],
            }
        else:
            if evidence not in existing["supporting_evidence"] and len(existing["supporting_evidence"]) < 10:
                existing["supporting_evidence"].append(evidence)
            if obs_iso and (not existing["last_observed_at"] or obs_iso > existing["last_observed_at"]):
                existing["last_observed_at"] = obs_iso

    # 1. Explicit: Tasks -> Assignee (or Unknown)
    for t in tasks:
        if t.assignee_user_id:
            _add_dep(
                source_type="member",
                source_id=t.assignee_user_id,
                source_label=_user_label(t.assignee_user_id),
                target_type="task",
                target_id=t.id,
                target_label=t.title,
                relationship_type="assigned_owner",
                dep_classification="explicit",
                confidence=1.0,
                evidence={"type": "task", "id": t.id, "label": f"Task '{t.title}' ({t.status})"},
                observed_at=t.updated_at or t.created_at,
            )
        elif t.status in {"todo", "in_progress", "blocked", "review"}:
            _add_dep(
                source_type="unknown",
                source_id="unassigned",
                source_label="Unassigned / Unknown",
                target_type="task",
                target_id=t.id,
                target_label=t.title,
                relationship_type="unknown_owner",
                dep_classification="unknown",
                confidence=0.0,
                evidence={"type": "task", "id": t.id, "label": f"Unassigned active task '{t.title}'"},
                observed_at=t.updated_at or t.created_at,
            )

    # 2. Explicit: Decisions -> Author
    for d in decisions:
        if d.author_user_id:
            _add_dep(
                source_type="member",
                source_id=d.author_user_id,
                source_label=_user_label(d.author_user_id),
                target_type="decision",
                target_id=d.id,
                target_label=d.title,
                relationship_type="decision_author",
                dep_classification="explicit",
                confidence=1.0,
                evidence={"type": "decision", "id": d.id, "label": f"Decision '{d.title}' ({d.status})"},
                observed_at=d.updated_at or d.created_at,
            )

    # 3. Explicit: CodeComponent -> Owner (or Unknown) & CodeRelationship
    comp_by_id = {c.id: c for c in components}
    for c in components:
        if c.owner_user_id:
            _add_dep(
                source_type="member",
                source_id=c.owner_user_id,
                source_label=_user_label(c.owner_user_id),
                target_type="code_component",
                target_id=c.id,
                target_label=c.name,
                relationship_type="component_owner",
                dep_classification="explicit",
                confidence=1.0,
                evidence={"type": "code_component", "id": c.id, "label": f"Component '{c.name}'"},
                observed_at=c.updated_at or c.created_at,
            )
        else:
            _add_dep(
                source_type="unknown",
                source_id="unassigned",
                source_label="Unassigned / Unknown",
                target_type="code_component",
                target_id=c.id,
                target_label=c.name,
                relationship_type="unknown_owner",
                dep_classification="unknown",
                confidence=0.0,
                evidence={"type": "code_component", "id": c.id, "label": f"Unowned component '{c.name}'"},
                observed_at=c.updated_at or c.created_at,
            )

    for rel in relationships:
        src_c = comp_by_id.get(rel.source_component_id)
        tgt_c = comp_by_id.get(rel.target_component_id)
        if src_c and tgt_c:
            _add_dep(
                source_type="code_component",
                source_id=src_c.id,
                source_label=src_c.name,
                target_type="code_component",
                target_id=tgt_c.id,
                target_label=tgt_c.name,
                relationship_type=rel.relationship_type,
                dep_classification="explicit" if rel.verification_status in {"manual", "confirmed"} else "inferred",
                confidence=float(rel.confidence or 1.0),
                evidence={"type": "code_relationship", "id": rel.id, "label": f"{src_c.name} -> {tgt_c.name}"},
                observed_at=rel.updated_at or rel.created_at,
            )

    # 4. Explicit: Handovers -> Departing / Incoming
    for ho in handovers:
        if ho.departing_user_id:
            _add_dep(
                source_type="member",
                source_id=ho.departing_user_id,
                source_label=_user_label(ho.departing_user_id),
                target_type="handover",
                target_id=ho.id,
                target_label=ho.title,
                relationship_type="handover_departing",
                dep_classification="explicit",
                confidence=1.0,
                evidence={"type": "handover", "id": ho.id, "label": f"Handover '{ho.title}' ({ho.status})"},
                observed_at=ho.updated_at or ho.created_at,
            )
        if ho.incoming_user_id:
            _add_dep(
                source_type="member",
                source_id=ho.incoming_user_id,
                source_label=_user_label(ho.incoming_user_id),
                target_type="handover",
                target_id=ho.id,
                target_label=ho.title,
                relationship_type="handover_incoming",
                dep_classification="explicit",
                confidence=1.0,
                evidence={"type": "handover", "id": ho.id, "label": f"Handover '{ho.title}' ({ho.status})"},
                observed_at=ho.updated_at or ho.created_at,
            )

    # 5. Explicit: Clean Documents -> Uploader
    for doc in clean_docs:
        if doc.uploaded_by_user_id:
            _add_dep(
                source_type="member",
                source_id=doc.uploaded_by_user_id,
                source_label=_user_label(doc.uploaded_by_user_id),
                target_type="document",
                target_id=doc.id,
                target_label=doc.title,
                relationship_type="document_author",
                dep_classification="explicit",
                confidence=1.0,
                evidence={"type": "document", "id": doc.id, "label": f"Document '{doc.title}'"},
                observed_at=doc.updated_at or doc.created_at,
            )

    # 6. Inferred (or Unknown): GitHub commits -> Members & CodeComponents
    files_by_commit: dict[str, list[Any]] = {}
    for cf in changed_files:
        files_by_commit.setdefault(cf.commit_id, []).append(cf)
    repos_by_id = {r.id: r for r in active_repos}

    component_contributors: dict[str, set[str]] = {c.id: set() for c in components}
    for commit in commits:
        matched_uid: str | None = None
        for uid, u in users_by_id.items():
            if _member_matches_github_author(u, commit.author_login, commit.author_name):
                matched_uid = uid
                break

        src_type = "member" if matched_uid else "unknown"
        src_id = matched_uid if matched_uid else f"github:{(commit.author_login or commit.author_name or 'unknown').lower()}"
        src_label = (
            _user_label(matched_uid)
            if matched_uid
            else f"Unmatched author ({commit.author_login or commit.author_name or 'unknown'})"
        )
        dep_cls = "inferred" if matched_uid else "unknown"
        conf = 0.75 if matched_uid else 0.0

        c_files = files_by_commit.get(commit.id, [])
        matched_comps = []
        for comp in components:
            if comp.repo_path and any(
                (cf.file_path or "").startswith(comp.repo_path) for cf in c_files
            ):
                matched_comps.append(comp)

        if matched_comps:
            for comp in matched_comps:
                component_contributors.setdefault(comp.id, set()).add(src_id)
                _add_dep(
                    source_type=src_type,
                    source_id=src_id,
                    source_label=src_label,
                    target_type="code_component",
                    target_id=comp.id,
                    target_label=comp.name,
                    relationship_type="github_contributor" if matched_uid else "unmatched_contributor",
                    dep_classification=dep_cls,
                    confidence=conf,
                    evidence={
                        "type": "commit",
                        "id": commit.id,
                        "label": f"Commit {commit.sha[:8]}: {commit.title[:60]}",
                    },
                    observed_at=commit.committed_at or commit.created_at,
                )
        elif commit.project_repository_id in repos_by_id:
            repo = repos_by_id[commit.project_repository_id]
            _add_dep(
                source_type=src_type,
                source_id=src_id,
                source_label=src_label,
                target_type="repository",
                target_id=repo.id,
                target_label=repo.full_name,
                relationship_type="github_contributor" if matched_uid else "unmatched_contributor",
                dep_classification=dep_cls,
                confidence=conf,
                evidence={
                    "type": "commit",
                    "id": commit.id,
                    "label": f"Commit {commit.sha[:8]}: {commit.title[:60]}",
                },
                observed_at=commit.committed_at or commit.created_at,
            )

    # 7. ContributionLinks
    for link in contrib_links:
        if link.link_status == "rejected":
            continue
        is_confirmed = link.link_status == "confirmed"
        _add_dep(
            source_type=link.contribution_type,
            source_id=link.contribution_id,
            source_label=f"{link.contribution_type}:{link.contribution_id[:8]}",
            target_type=link.target_type,
            target_id=link.target_id,
            target_label=f"{link.target_type}:{link.target_id[:8]}",
            relationship_type="confirmed_link" if is_confirmed else "suggested_link",
            dep_classification="explicit" if is_confirmed else "inferred",
            confidence=1.0 if is_confirmed else 0.7,
            evidence={"type": "contribution_link", "id": link.id, "label": link.rationale[:80] or link.link_status},
            observed_at=link.updated_at or link.created_at,
        )

    # ------------------------------------------------------------------
    # Knowledge Concentration Analysis (strictly evidence-backed + caveats)
    # ------------------------------------------------------------------
    concentrations: list[dict[str, Any]] = []

    # A. Technical components with single identifiable contributor
    for comp in components:
        contribs = component_contributors.get(comp.id, set())
        known_contribs = [cid for cid in contribs if not cid.startswith("github:")]
        if len(contribs) == 1 and len(known_contribs) == 1:
            sole_uid = known_contribs[0]
            concentrations.append(
                {
                    "concentration_type": "technical_area_single_contributor",
                    "area_type": "code_component",
                    "area_id": comp.id,
                    "area_label": comp.name,
                    "member_user_id": sole_uid,
                    "member_label": _user_label(sole_uid),
                    "classification": "inferred",
                    "basis": f"Only '{_user_label(sole_uid)}' has matched commits touching '{comp.repo_path or comp.name}'.",
                    "caveat": "Imported commit history may be partial; inferred authorship does not prove exclusive ownership.",
                }
            )

    # B. Active task concentration
    active_assigned = [t for t in tasks if t.status in {"todo", "in_progress", "blocked", "review"} and t.assignee_user_id]
    if len(active_assigned) >= 2:
        counts: dict[str, int] = {}
        for t in active_assigned:
            if t.assignee_user_id:
                counts[t.assignee_user_id] = counts.get(t.assignee_user_id, 0) + 1
        top_uid, top_cnt = max(counts.items(), key=lambda kv: (kv[1], kv[0]))
        ratio = top_cnt / len(active_assigned)
        if ratio >= 0.7:
            concentrations.append(
                {
                    "concentration_type": "task_concentration",
                    "area_type": "project",
                    "area_id": project_id,
                    "area_label": "Active Tasks",
                    "member_user_id": top_uid,
                    "member_label": _user_label(top_uid),
                    "classification": "explicit",
                    "basis": f"{top_cnt} of {len(active_assigned)} assigned active tasks ({round(ratio * 100)}%) are assigned to '{_user_label(top_uid)}'.",
                    "caveat": "Reflects explicitly assigned active tasks in INHERIT.",
                }
            )

    # C. Decision authorship concentration
    authored_decisions = [d for d in decisions if d.status in {"accepted", "proposed"} and d.author_user_id]
    if len(authored_decisions) >= 2:
        d_counts: dict[str, int] = {}
        for d in authored_decisions:
            if d.author_user_id:
                d_counts[d.author_user_id] = d_counts.get(d.author_user_id, 0) + 1
        top_uid, top_cnt = max(d_counts.items(), key=lambda kv: (kv[1], kv[0]))
        ratio = top_cnt / len(authored_decisions)
        if ratio >= 0.75:
            concentrations.append(
                {
                    "concentration_type": "decision_concentration",
                    "area_type": "project",
                    "area_id": project_id,
                    "area_label": "Technical Decisions",
                    "member_user_id": top_uid,
                    "member_label": _user_label(top_uid),
                    "classification": "explicit",
                    "basis": f"{top_cnt} of {len(authored_decisions)} recorded decisions ({round(ratio * 100)}%) were authored by '{_user_label(top_uid)}'.",
                    "caveat": "Reflects recorded decision authorship in INHERIT.",
                }
            )

    # D. Members with active tasks or owned components lacking any handover record
    handover_departing_ids = {h.departing_user_id for h in handovers if h.departing_user_id}
    responsible_uids = {t.assignee_user_id for t in active_assigned if t.assignee_user_id} | {
        c.owner_user_id for c in components if c.owner_user_id
    }
    for uid in sorted(responsible_uids):
        if uid not in handover_departing_ids and member_roles.get(uid) != "incoming_member":
            concentrations.append(
                {
                    "concentration_type": "no_handover_coverage",
                    "area_type": "member",
                    "area_id": uid,
                    "area_label": _user_label(uid),
                    "member_user_id": uid,
                    "member_label": _user_label(uid),
                    "classification": "explicit",
                    "basis": f"Member '{_user_label(uid)}' owns active tasks or components with no handover record.",
                    "caveat": "Expected for active contributors unless transitioning off the project.",
                }
            )

    all_items = list(deps.values())
    if classification:
        all_items = [d for d in all_items if d["classification"] == classification]
    if member_id:
        all_items = [
            d
            for d in all_items
            if (d["source_type"] == "member" and d["source_id"] == member_id)
            or (d["target_type"] == "member" and d["target_id"] == member_id)
        ]

    cls_order = {"explicit": 0, "inferred": 1, "unknown": 2}
    all_items.sort(
        key=lambda d: (
            cls_order.get(d["classification"], 9),
            d["relationship_type"],
            d["source_label"],
            d["target_label"],
            d["id"],
        )
    )

    total = len(all_items)
    sliced = all_items[offset : offset + limit]
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "summary": {
            "explicit_count": sum(1 for d in all_items if d["classification"] == "explicit"),
            "inferred_count": sum(1 for d in all_items if d["classification"] == "inferred"),
            "unknown_count": sum(1 for d in all_items if d["classification"] == "unknown"),
            "concentration_count": len(concentrations),
        },
        "items": sliced,
        "concentrations": concentrations,
    }
