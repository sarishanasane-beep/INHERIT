"""Permission-filtered keyword retrieval across permitted project knowledge, chunks, tasks, and handovers."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import String, and_, cast, select
from sqlalchemy.orm import Session

from backend.app.models.collaboration import Conversation, Message, Task, TaskDependency
from backend.app.models.github import (
    ContributionLink,
    ProjectRepository,
    RepositoryChangedFile,
    RepositoryCommit,
    RepositoryPullRequest,
)
from backend.app.models.handover import (
    Handover,
    HandoverAccessGrant,
    HandoverItem,
    HandoverVersion,
)
from backend.app.models.knowledge import (
    CodeComponent,
    Document,
    DocumentVersion,
    KnowledgeFact,
    OpenQuestion,
    SourceChunk,
    SourceRecordModel,
    TechnicalDecision,
)
from backend.app.models.tenancy import Project

_TOKEN_RE = re.compile(r"[a-z0-9_]{2,}")
_STOPWORDS = {
    "what",
    "is",
    "the",
    "are",
    "how",
    "why",
    "who",
    "when",
    "where",
    "which",
    "does",
    "do",
    "did",
    "can",
    "could",
    "would",
    "should",
    "this",
    "that",
    "with",
    "from",
    "into",
    "for",
    "and",
    "or",
    "not",
    "in",
    "on",
    "at",
    "to",
    "of",
    "by",
    "as",
    "an",
    "it",
    "be",
    "has",
    "have",
    "was",
    "were",
    "about",
    "there",
    "tell",
    "me",
}
_BLOCKED_SOURCE_PROCESSING_STATES = {
    "source_document_deleted",
    "queued",
    "parse_failed",
    "no_meaningful_text",
    "quarantined_pending_scan",
    "quarantined_infected",
    "quarantined_scan_failed",
}


class RetrievalHit(BaseModel):
    """Single permission-checked search hit with explicit source and chunk provenance."""

    model_config = ConfigDict(extra="forbid")

    record_type: str
    record_id: str
    title: str
    snippet: str
    score: int
    origin: str | None = None
    validation_status: str | None = None
    review_status: str | None = None
    superseded: bool = False
    source_id: str | None = None
    chunk_id: str | None = None
    document_id: str | None = None
    document_version: str | None = None
    location_label: str | None = None
    checksum_or_version: str | None = None
    contradicts_fact_ids: list[str] = Field(default_factory=list)
    full_excerpt: str | None = None


DEFAULT_MAX_CHUNKS_PER_SOURCE = 4
_SECTION_NUM_QUERY_RE = re.compile(r"\bsection\s+(\d+(?:\.\d+)?)\b", re.IGNORECASE)


def _tokenize(text: str) -> list[str]:
    return [tok for tok in _TOKEN_RE.findall(text.lower()) if tok not in _STOPWORDS]


def _score_text(query_tokens: list[str], text: str) -> int:
    if not query_tokens:
        return 0
    doc_tokens = set(_TOKEN_RE.findall(text.lower()))
    return sum(1 for tok in query_tokens if tok in doc_tokens)


def _score_chunk(
    query_tokens: list[str],
    raw_query: str,
    title: str,
    section_title: str | None,
    content: str,
) -> int:
    """Rank chunks using token overlap, heading matches, section numbers, and phrase matches."""
    if not query_tokens:
        return 0
    combined = f"{title} {section_title or ''} {content}"
    lowered = combined.lower()
    score = _score_text(query_tokens, combined)
    if score == 0:
        return 0

    # Boost matches appearing inside explicit section title metadata
    if section_title:
        heading_hits = _score_text(query_tokens, section_title)
        score += heading_hits * 2

    # Boost explicit section-number requests (e.g. "Section 25", "Section 30", "Section 46")
    requested_sections = _SECTION_NUM_QUERY_RE.findall(raw_query or "")
    for sec_num in requested_sections:
        esc = re.escape(sec_num)
        if re.search(rf"(?:^|\n|\s){esc}\.\s+[A-Z]", content):
            score += 8
        elif re.search(rf"\bsection\s+{esc}\b", lowered):
            score += 5
        elif section_title and re.search(rf"\b{esc}\b", section_title):
            score += 6

    # Boost consecutive multi-word phrases from query tokens (e.g. "feasibility spike", "architectural approach")
    if len(query_tokens) >= 2:
        for i in range(len(query_tokens) - 1):
            phrase = f"{query_tokens[i]} {query_tokens[i + 1]}"
            if phrase in lowered:
                score += 4

    return score


def _is_near_duplicate_chunk(candidate_text: str, selected_texts: list[str]) -> bool:
    """Avoid filling the evidence pack with near-identical chunk text."""
    cand_tokens = set(_TOKEN_RE.findall(candidate_text.lower()))
    if not cand_tokens:
        return False
    for prev in selected_texts:
        prev_tokens = set(_TOKEN_RE.findall(prev.lower()))
        if not prev_tokens:
            continue
        union_size = len(cand_tokens | prev_tokens)
        if union_size > 0 and (len(cand_tokens & prev_tokens) / union_size) >= 0.90:
            return True
    return False


def _format_chunk_location(chunk: SourceChunk) -> str | None:
    if chunk.page_number is not None:
        return f"Page {chunk.page_number}"
    if chunk.section_title:
        return f"Section: {chunk.section_title}"
    if chunk.row_range:
        return f"CSV {chunk.row_range}"
    return None


def _is_source_retrieval_allowed(
    src: SourceRecordModel,
    doc: Document | None,
    ver: DocumentVersion | None,
) -> bool:
    """Allow non-document knowledge while blocking deleted, superseded, unclean, or tampered documents."""
    if src.processing_status in _BLOCKED_SOURCE_PROCESSING_STATES:
        return False
    if doc is None:
        # Document-typed sources carrying an external_ref whose Document is missing/deleted fail closed.
        if src.source_type in {"architecture_doc", "overview"} and src.external_ref is not None:
            return False
        return True
    if (
        doc.scan_status != "clean"
        or not doc.scan_checksum
        or doc.scan_checksum != doc.checksum
    ):
        return False
    if (
        ver is None
        or ver.version_number != doc.current_version
        or ver.scan_status != "clean"
        or not ver.scan_checksum
        or ver.scan_checksum != ver.checksum
        or ver.checksum != doc.checksum
    ):
        return False
    return True


def _parse_json_id_list(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
    except ValueError:
        return []
    if not isinstance(parsed, list):
        return []
    return [str(item) for item in parsed if isinstance(item, str)]


def _classify_source_exclusion_reason(
    src: SourceRecordModel,
    doc: Document | None,
    ver: DocumentVersion | None,
) -> str:
    if src.processing_status == "source_document_deleted" or (
        doc is None and src.source_type in {"architecture_doc", "overview"} and src.external_ref is not None
    ):
        return "deleted"
    if src.processing_status in {"quarantined_pending_scan", "quarantined_infected", "quarantined_scan_failed"}:
        return "quarantined"
    if doc is not None:
        if doc.scan_status in {"infected", "scan_failed", "pending_scan", "scanning"}:
            return "quarantined"
        if not doc.scan_checksum or doc.scan_checksum != doc.checksum:
            return "tampered"
        if ver is None or ver.version_number != doc.current_version:
            return "superseded"
        if ver.scan_status != "clean" or not ver.scan_checksum or ver.scan_checksum != ver.checksum or ver.checksum != doc.checksum:
            return "tampered"
    return "quarantined"


def collect_project_evidence_candidates(
    db: Session,
    organization_id: str,
    project_id: str,
    query: str,
    current_user_id: str,
    *,
    tokens_override: list[str] | None = None,
    boosted_record_types: set[str] | None = None,
    include_superseded: bool = False,
    include_private_user_ai: bool = False,
    limit: int = 30,
    max_chunks_per_source: int = DEFAULT_MAX_CHUNKS_PER_SOURCE,
    raw_query: str | None = None,
) -> tuple[list[RetrievalHit], list[dict[str, str]]]:
    """Retrieve permitted project evidence candidates plus sanitized exclusion diagnostics."""
    tokens = tokens_override if tokens_override is not None else _tokenize(query)
    boosted = boosted_record_types or set()
    hits: list[RetrievalHit] = []
    excluded_notes: list[dict[str, str]] = []

    def _apply_boost(rec_type: str, base_score: int) -> int:
        return base_score + (2 if rec_type in boosted else 0)

    # 1. Sources & Chunks (strict scan/checksum/parse gating)
    source_rows = db.execute(
        select(SourceRecordModel, Document, DocumentVersion)
        .outerjoin(
            Document,
            and_(
                Document.organization_id == SourceRecordModel.organization_id,
                Document.project_id == SourceRecordModel.project_id,
                Document.id == SourceRecordModel.external_ref,
            ),
        )
        .outerjoin(
            DocumentVersion,
            and_(
                DocumentVersion.organization_id == Document.organization_id,
                DocumentVersion.project_id == Document.project_id,
                DocumentVersion.document_id == Document.id,
                cast(DocumentVersion.version_number, String) == SourceRecordModel.version,
            ),
        )
        .where(
            SourceRecordModel.organization_id == organization_id,
            SourceRecordModel.project_id == project_id,
        )
    ).all()

    chunks_by_source: dict[str, list[SourceChunk]] = {}
    all_chunks = db.scalars(
        select(SourceChunk)
        .where(
            SourceChunk.organization_id == organization_id,
            SourceChunk.project_id == project_id,
        )
        .order_by(SourceChunk.chunk_index.asc())
    ).all()
    for ch in all_chunks:
        chunks_by_source.setdefault(ch.source_id, []).append(ch)

    source_docs: dict[str, tuple[Document | None, DocumentVersion | None, SourceRecordModel]] = {}
    blocked_source_ids: set[str] = set()
    seen_source_ids: set[str] = set()
    for src, doc, ver in source_rows:
        if src.id in seen_source_ids:
            continue
        seen_source_ids.add(src.id)
        source_docs[src.id] = (doc, ver, src)
        if not _is_source_retrieval_allowed(src, doc, ver):
            blocked_source_ids.add(src.id)
            excluded_notes.append(
                {
                    "record_type": "source",
                    "record_id": src.id,
                    "reason": _classify_source_exclusion_reason(src, doc, ver),
                }
            )
            continue

        # GitHub commit/PR/file sources are indexed with dedicated contribution provenance in section 9.
        if src.source_type in {"github_commit", "github_pull_request", "github_changed_file"}:
            continue

        doc_id = doc.id if doc is not None else None
        doc_ver = str(ver.version_number) if ver is not None else src.version
        checksum_ref = src.content_checksum or (ver.checksum if ver is not None else src.version)

        src_chunks = [
            ch
            for ch in chunks_by_source.get(src.id, [])
            if not src.chunker_version or ch.chunker_version == src.chunker_version
        ]
        if src_chunks:
            scored_chunks: list[tuple[int, int, SourceChunk]] = []
            for ch in src_chunks:
                ch_score = _score_chunk(
                    tokens,
                    raw_query or query,
                    src.title,
                    ch.section_title,
                    ch.content or "",
                )
                if ch_score > 0:
                    scored_chunks.append((ch_score, ch.chunk_index, ch))
            scored_chunks.sort(key=lambda item: (-item[0], item[1]))

            selected_chunks: list[tuple[int, SourceChunk]] = []
            selected_indices: set[int] = set()
            selected_texts: list[str] = []
            cap = max(1, max_chunks_per_source)
            for ch_score, ch_idx, ch in scored_chunks:
                if len(selected_chunks) >= cap:
                    break
                if _is_near_duplicate_chunk(ch.content or "", selected_texts):
                    continue
                selected_chunks.append((ch_score, ch))
                selected_indices.add(ch_idx)
                selected_texts.append(ch.content or "")

            # For explicit section queries, include the immediate continuation chunk if space permits
            if selected_chunks and _SECTION_NUM_QUERY_RE.search(raw_query or query) and len(selected_chunks) < cap:
                top_score, top_chunk = selected_chunks[0]
                next_idx = top_chunk.chunk_index + 1
                if next_idx not in selected_indices:
                    chunk_by_idx = {ch.chunk_index: ch for ch in src_chunks}
                    nxt = chunk_by_idx.get(next_idx)
                    if nxt is not None and not _is_near_duplicate_chunk(nxt.content or "", selected_texts):
                        selected_chunks.append((max(1, top_score - 1), nxt))
                        selected_indices.add(next_idx)

            for ch_score, ch in selected_chunks:
                hits.append(
                    RetrievalHit(
                        record_type="source",
                        record_id=src.id,
                        title=src.title,
                        snippet=ch.content[:320],
                        full_excerpt=ch.content[:1400],
                        score=_apply_boost("source", ch_score),
                        origin=src.origin,
                        validation_status="verified_against_source" if doc is None or doc.scan_status == "clean" else None,
                        source_id=src.id,
                        chunk_id=ch.id,
                        document_id=doc_id,
                        document_version=doc_ver,
                        location_label=_format_chunk_location(ch),
                        checksum_or_version=ch.content_checksum or checksum_ref,
                    )
                )
        else:
            score = _score_text(tokens, f"{src.title} {src.content}")
            if score > 0:
                hits.append(
                    RetrievalHit(
                        record_type="source",
                        record_id=src.id,
                        title=src.title,
                        snippet=src.content[:320],
                        full_excerpt=src.content[:1200],
                        score=_apply_boost("source", score),
                        origin=src.origin,
                        source_id=src.id,
                        document_id=doc_id,
                        document_version=doc_ver,
                        checksum_or_version=checksum_ref,
                    )
                )

    # 2. Knowledge Facts (keep contradicted; block deleted/quarantined backing sources & rejected facts)
    chunk_by_id = {ch.id: ch for ch in all_chunks}
    facts = db.scalars(
        select(KnowledgeFact).where(
            KnowledgeFact.organization_id == organization_id,
            KnowledgeFact.project_id == project_id,
        )
    ).all()
    for fact in facts:
        if fact.validation_status == "rejected":
            excluded_notes.append({"record_type": "knowledge_fact", "record_id": fact.id, "reason": "rejected"})
            continue
        if fact.validation_status == "superseded" and not include_superseded:
            excluded_notes.append({"record_type": "knowledge_fact", "record_id": fact.id, "reason": "superseded"})
            continue
        referenced_sources = set(_parse_json_id_list(fact.source_ids_json))
        if referenced_sources & blocked_source_ids:
            excluded_notes.append({"record_type": "knowledge_fact", "record_id": fact.id, "reason": "quarantined"})
            continue
        # External_ref deleted sources missing even from blocked list
        score = _score_text(tokens, f"{fact.claim_text} {fact.supporting_text}")
        if score > 0:
            primary_src_id = next(iter(sorted(referenced_sources)), None)
            linked_doc_ver = source_docs.get(primary_src_id) if primary_src_id else None
            doc_obj = linked_doc_ver[0] if linked_doc_ver else None
            ver_obj = linked_doc_ver[1] if linked_doc_ver else None
            ch_obj = chunk_by_id.get(fact.chunk_id) if fact.chunk_id else None
            excerpt = fact.supporting_text or (ch_obj.content if ch_obj else fact.claim_text)
            hits.append(
                RetrievalHit(
                    record_type="knowledge_fact",
                    record_id=fact.id,
                    title=f"{fact.claim_type}: {fact.claim_text[:80]}",
                    snippet=fact.claim_text[:320],
                    full_excerpt=f"{fact.claim_text} (Evidence quote: \"{excerpt[:600]}\")",
                    score=_apply_boost("knowledge_fact", score + 1),
                    origin=fact.origin,
                    validation_status=fact.validation_status,
                    review_status=fact.review_status,
                    superseded=(fact.validation_status == "superseded"),
                    source_id=primary_src_id,
                    chunk_id=fact.chunk_id,
                    document_id=doc_obj.id if doc_obj is not None else None,
                    document_version=str(ver_obj.version_number) if ver_obj is not None else None,
                    location_label=fact.location_label or (_format_chunk_location(ch_obj) if ch_obj else None),
                    checksum_or_version=(ver_obj.checksum if ver_obj is not None else None),
                    contradicts_fact_ids=_parse_json_id_list(fact.contradicts_fact_ids_json),
                )
            )

    # 3. Technical Decisions (filter rejected & optionally surface superseded history)
    decisions = db.scalars(
        select(TechnicalDecision).where(
            TechnicalDecision.organization_id == organization_id,
            TechnicalDecision.project_id == project_id,
        )
    ).all()
    for dec in decisions:
        if dec.status == "rejected":
            excluded_notes.append({"record_type": "decision", "record_id": dec.id, "reason": "rejected"})
            continue
        if dec.status == "superseded" and not include_superseded:
            excluded_notes.append({"record_type": "decision", "record_id": dec.id, "reason": "superseded"})
            continue
        dec_source_ids = set(_parse_json_id_list(dec.supporting_source_ids_json))
        if dec_source_ids and (dec_source_ids & blocked_source_ids):
            excluded_notes.append({"record_type": "decision", "record_id": dec.id, "reason": "quarantined"})
            continue
        score = _score_text(
            tokens,
            f"{dec.title} {dec.context} {dec.problem} {dec.chosen_solution} {dec.rationale} {dec.status}",
        )
        if score > 0:
            full_text = (
                f"Decision '{dec.title}' [{dec.status}]: Chosen={dec.chosen_solution}. "
                f"Rationale={dec.rationale}. Alternatives={dec.alternatives_json}."
            )
            hits.append(
                RetrievalHit(
                    record_type="decision",
                    record_id=dec.id,
                    title=f"{dec.title} [{dec.status}]",
                    snippet=f"{dec.chosen_solution} — {dec.rationale}"[:320],
                    full_excerpt=full_text[:1000],
                    score=_apply_boost("decision", score),
                    origin="stated_by_member",
                    validation_status="superseded" if dec.status == "superseded" else "verified_against_source",
                    superseded=(dec.status == "superseded"),
                    source_id=next(iter(sorted(dec_source_ids)), None),
                    checksum_or_version=f"decision:{dec.status}",
                )
            )

    # 4. Tasks & TaskDependencies
    tasks = db.scalars(
        select(Task).where(
            Task.organization_id == organization_id,
            Task.project_id == project_id,
        )
    ).all()
    task_titles_by_id = {t.id: t.title for t in tasks}
    deps = db.scalars(
        select(TaskDependency).where(
            TaskDependency.organization_id == organization_id,
            TaskDependency.project_id == project_id,
        )
    ).all()
    deps_by_task: dict[str, list[str]] = {}
    for dep in deps:
        dep_title = task_titles_by_id.get(dep.depends_on_task_id, dep.depends_on_task_id)
        deps_by_task.setdefault(dep.task_id, []).append(dep_title)

    for task in tasks:
        dep_list = deps_by_task.get(task.id, [])
        dep_text = f" Depends on: {', '.join(dep_list)}." if dep_list else ""
        score = _score_text(tokens, f"{task.title} {task.description} {task.status} {task.priority}{dep_text}")
        if score > 0:
            full_text = f"Task '{task.title}' (status={task.status}, priority={task.priority}): {task.description or 'No description.'}{dep_text}"
            hits.append(
                RetrievalHit(
                    record_type="task",
                    record_id=task.id,
                    title=f"{task.title} [{task.status}]",
                    snippet=(task.description or task.status)[:320],
                    full_excerpt=full_text[:900],
                    score=_apply_boost("task", score),
                    origin="observed_in_record",
                    checksum_or_version=f"task:{task.status}",
                )
            )

    # 5. Open Questions
    questions = db.scalars(
        select(OpenQuestion).where(
            OpenQuestion.organization_id == organization_id,
            OpenQuestion.project_id == project_id,
        )
    ).all()
    for q in questions:
        score = _score_text(tokens, f"{q.question} {q.description} {q.status} {q.resolution_summary or ''}")
        if score > 0:
            full_text = (
                f"Open question [{q.status}, priority={q.priority}]: {q.question}. "
                f"Details: {q.description or 'N/A'}. Resolution: {q.resolution_summary or 'Unresolved'}."
            )
            hits.append(
                RetrievalHit(
                    record_type="open_question",
                    record_id=q.id,
                    title=q.question,
                    snippet=(q.resolution_summary or q.description or q.status)[:320],
                    full_excerpt=full_text[:900],
                    score=_apply_boost("open_question", score),
                    origin="stated_by_member",
                    validation_status="unresolved" if q.status in {"open", "in_progress"} else "verified_against_source",
                    checksum_or_version=f"question:{q.status}",
                )
            )

    # 6. Code Components & Project Metadata
    components = db.scalars(
        select(CodeComponent).where(
            CodeComponent.organization_id == organization_id,
            CodeComponent.project_id == project_id,
        )
    ).all()
    for comp in components:
        score = _score_text(tokens, f"{comp.name} {comp.component_type} {comp.repo_path} {comp.description}")
        if score > 0:
            full_text = f"Component {comp.name} ({comp.component_type}, {comp.repo_path}): {comp.description}"
            hits.append(
                RetrievalHit(
                    record_type="code_component",
                    record_id=comp.id,
                    title=comp.name,
                    snippet=full_text[:320],
                    full_excerpt=full_text[:900],
                    score=_apply_boost("code_component", score),
                    origin="observed_in_record",
                )
            )

    proj = db.scalar(
        select(Project).where(
            Project.organization_id == organization_id,
            Project.id == project_id,
        )
    )
    if proj is not None and any([proj.description.strip(), proj.goals.strip(), proj.tech_stack.strip()]):
        proj_body = (
            f"Project {proj.name} (status={proj.status}): {proj.description}. "
            f"Goals: {proj.goals}. Tech stack: {proj.tech_stack}."
        )
        score = _score_text(tokens, proj_body)
        if score > 0:
            hits.append(
                RetrievalHit(
                    record_type="project_metadata",
                    record_id=proj.id,
                    title=f"Project Overview: {proj.name}",
                    snippet=proj_body[:320],
                    full_excerpt=proj_body[:1000],
                    score=_apply_boost("project_metadata", score),
                    origin="observed_in_record",
                )
            )

    # 7. Handovers (strictly approved/published versions OR active unexpired grant for current_user_id)
    now_dt = datetime.now(timezone.utc)
    handovers = {
        h.id: h
        for h in db.scalars(
            select(Handover).where(
                Handover.organization_id == organization_id,
                Handover.project_id == project_id,
            )
        ).all()
    }
    if handovers:
        active_grants = db.scalars(
            select(HandoverAccessGrant).where(
                HandoverAccessGrant.organization_id == organization_id,
                HandoverAccessGrant.project_id == project_id,
                HandoverAccessGrant.grantee_user_id == current_user_id,
            )
        ).all()
        granted_version_ids = set()
        for g in active_grants:
            if g.revoked_at is not None:
                continue
            if g.expires_at is not None:
                exp = g.expires_at if g.expires_at.tzinfo is not None else g.expires_at.replace(tzinfo=timezone.utc)
                if exp < now_dt:
                    continue
            granted_version_ids.add(g.handover_version_id)

        versions = db.scalars(
            select(HandoverVersion).where(
                HandoverVersion.organization_id == organization_id,
                HandoverVersion.project_id == project_id,
            )
        ).all()
        items_by_hv: dict[str, list[HandoverItem]] = {}
        for hi in db.scalars(
            select(HandoverItem).where(
                HandoverItem.organization_id == organization_id,
                HandoverItem.project_id == project_id,
            )
        ).all():
            items_by_hv.setdefault(hi.handover_version_id, []).append(hi)

        for hv in versions:
            parent_ho = handovers.get(hv.handover_id)
            if parent_ho is None:
                continue
            is_permitted_hv = (
                hv.status in {"approved", "approved_without_departing_member", "published"}
                or parent_ho.status in {"approved", "approved_without_departing_member", "published"}
                or hv.id in granted_version_ids
            )
            if not is_permitted_hv:
                excluded_notes.append(
                    {"record_type": "handover", "record_id": hv.id, "reason": "unauthorized_handover"}
                )
                continue
            disp_parts = [
                f"{task_titles_by_id.get(it.task_id, it.task_id)} ({it.disposition}: {it.rationale})"
                for it in items_by_hv.get(hv.id, [])[:6]
            ]
            hv_text = (
                f"Handover '{parent_ho.title}' v{hv.version_number} ({hv.status}): "
                f"{hv.change_summary} {hv.content_json[:400]} "
                + (f"Dispositions: {'; '.join(disp_parts)}" if disp_parts else "")
            )
            score = _score_text(tokens, f"{hv_text} onboarding handover continuity")
            if score > 0:
                hits.append(
                    RetrievalHit(
                        record_type="handover",
                        record_id=hv.id,
                        title=f"{parent_ho.title} (v{hv.version_number})",
                        snippet=hv_text[:320],
                        full_excerpt=hv_text[:1000],
                        score=_apply_boost("handover", score),
                        origin="observed_in_record",
                        validation_status="verified_against_source",
                        document_version=f"v{hv.version_number}",
                        checksum_or_version=f"handover:v{hv.version_number}:{hv.status}",
                    )
                )

    # 8. Conversations: ALWAYS exclude other users' private_ai conversations!
    convos = db.scalars(
        select(Conversation).where(
            Conversation.organization_id == organization_id,
            Conversation.project_id == project_id,
        )
    ).all()
    allowed_convo_ids = set()
    for c in convos:
        if c.visibility == "project_shared":
            allowed_convo_ids.add(c.id)
        elif include_private_user_ai and c.visibility == "private_ai" and c.owner_user_id == current_user_id:
            allowed_convo_ids.add(c.id)
        elif c.visibility == "private_ai":
            excluded_notes.append(
                {"record_type": "conversation", "record_id": c.id, "reason": "private_conversation"}
            )
    if allowed_convo_ids:
        messages = db.scalars(
            select(Message).where(
                Message.organization_id == organization_id,
                Message.project_id == project_id,
                Message.conversation_id.in_(allowed_convo_ids),
            )
        ).all()
        for msg in messages:
            score = _score_text(tokens, msg.content)
            if score > 0:
                hits.append(
                    RetrievalHit(
                        record_type="conversation_message",
                        record_id=msg.id,
                        title="Project shared conversation",
                        snippet=msg.content[:320],
                        full_excerpt=msg.content[:900],
                        score=_apply_boost("conversation_message", score),
                        origin="stated_by_member",
                    )
                )

    # 9. Public GitHub Contributions & Contribution Links (strictly non-archived repos)
    all_repos = list(
        db.scalars(
            select(ProjectRepository).where(
                ProjectRepository.organization_id == organization_id,
                ProjectRepository.project_id == project_id,
            )
        ).all()
    )
    active_repo_ids = {r.id for r in all_repos if r.archived_at is None and r.connection_status != "disconnected"}
    archived_repo_ids = {r.id for r in all_repos} - active_repo_ids
    for ar_id in archived_repo_ids:
        excluded_notes.append({"record_type": "project_repository", "record_id": ar_id, "reason": "deleted"})

    if active_repo_ids:
        gh_commits = list(
            db.scalars(
                select(RepositoryCommit).where(
                    RepositoryCommit.organization_id == organization_id,
                    RepositoryCommit.project_id == project_id,
                    RepositoryCommit.project_repository_id.in_(active_repo_ids),
                )
            ).all()
        )
        gh_prs = list(
            db.scalars(
                select(RepositoryPullRequest).where(
                    RepositoryPullRequest.organization_id == organization_id,
                    RepositoryPullRequest.project_id == project_id,
                    RepositoryPullRequest.project_repository_id.in_(active_repo_ids),
                )
            ).all()
        )
        gh_files = list(
            db.scalars(
                select(RepositoryChangedFile).where(
                    RepositoryChangedFile.organization_id == organization_id,
                    RepositoryChangedFile.project_id == project_id,
                    RepositoryChangedFile.project_repository_id.in_(active_repo_ids),
                )
            ).all()
        )
        gh_links = list(
            db.scalars(
                select(ContributionLink).where(
                    ContributionLink.organization_id == organization_id,
                    ContributionLink.project_id == project_id,
                    ContributionLink.project_repository_id.in_(active_repo_ids),
                )
            ).all()
        )

        files_by_commit: dict[str, list[RepositoryChangedFile]] = {}
        for cf in gh_files:
            if cf.commit_id:
                files_by_commit.setdefault(cf.commit_id, []).append(cf)

        for c in gh_commits:
            tags = json.loads(c.classification_tags_json or "[]")
            c_files = [f.file_path for f in files_by_commit.get(c.id, [])]
            searchable = f"commit {c.sha} {c.title} {c.message} {c.author_login or c.author_name} {' '.join(tags)} {' '.join(c_files)}"
            score = _score_text(tokens, searchable)
            if score > 0:
                excerpt = (
                    f"GitHub Commit {c.sha[:7]} ({c.branch}) by {c.author_login or c.author_name or 'unknown'}: "
                    f"{c.title}. Files: {', '.join(c_files[:10]) or 'none'}. Tags: {', '.join(tags)}."
                )
                hits.append(
                    RetrievalHit(
                        record_type="github_commit",
                        record_id=c.id,
                        title=f"Commit {c.sha[:7]}: {c.title[:80]}",
                        snippet=excerpt[:320],
                        full_excerpt=f"{excerpt}\n{c.message[:450]}"[:1000],
                        score=_apply_boost("github_commit", score),
                        origin="imported_external",
                        validation_status="verified_against_source",
                        source_id=c.source_record_id,
                        location_label=f"commit {c.sha[:7]} ({c.branch})",
                        checksum_or_version=f"sha:{c.sha[:12]}",
                    )
                )

        for pr in gh_prs:
            tags = json.loads(pr.classification_tags_json or "[]")
            searchable = f"pull request pr {pr.pr_number} {pr.title} {pr.description} {pr.state} {' '.join(tags)}"
            score = _score_text(tokens, searchable)
            if score > 0:
                excerpt = (
                    f"GitHub PR #{pr.pr_number} [{pr.state}] ({pr.head_branch}->{pr.base_branch}): "
                    f"{pr.title}. Tags: {', '.join(tags)}."
                )
                hits.append(
                    RetrievalHit(
                        record_type="github_pull_request",
                        record_id=pr.id,
                        title=f"PR #{pr.pr_number}: {pr.title[:80]}",
                        snippet=excerpt[:320],
                        full_excerpt=f"{excerpt}\n{pr.description[:450]}"[:1000],
                        score=_apply_boost("github_pull_request", score),
                        origin="imported_external",
                        validation_status="verified_against_source",
                        source_id=pr.source_record_id,
                        location_label=f"PR #{pr.pr_number} ({pr.state})",
                        checksum_or_version=f"pr:{pr.pr_number}:{pr.state}",
                    )
                )

        for cf in gh_files:
            cats = json.loads(cf.categories_json or "[]")
            searchable = f"{cf.file_path} {cf.directory_path} {cf.change_status} {' '.join(cats)} {cf.diff_excerpt[:400]}"
            score = _score_text(tokens, searchable)
            if score > 0:
                excerpt = (
                    f"Changed file {cf.file_path} ({cf.change_status}, +{cf.additions}/-{cf.deletions}, categories={','.join(cats)}): "
                    f"{cf.diff_excerpt[:450]}"
                )
                hits.append(
                    RetrievalHit(
                        record_type="github_changed_file",
                        record_id=cf.id,
                        title=cf.file_path,
                        snippet=excerpt[:320],
                        full_excerpt=excerpt[:1000],
                        score=_apply_boost("github_changed_file", score),
                        origin="observed_in_record",
                        validation_status="verified_against_source",
                        source_id=cf.source_record_id,
                        location_label=cf.file_path[:180],
                        checksum_or_version=cf.change_status,
                    )
                )

        for lnk in gh_links:
            if lnk.link_status in {"rejected", "superseded"}:
                excluded_notes.append(
                    {"record_type": "contribution_link", "record_id": lnk.id, "reason": lnk.link_status}
                )
                continue
            searchable = f"{lnk.contribution_type} {lnk.target_type} {lnk.rationale} {lnk.link_status}"
            score = _score_text(tokens, searchable)
            if score > 0:
                is_confirmed = lnk.link_status == "confirmed"
                hits.append(
                    RetrievalHit(
                        record_type="contribution_link",
                        record_id=lnk.id,
                        title=f"Contribution Link ({lnk.contribution_type} -> {lnk.target_type}) [{lnk.link_status}]",
                        snippet=f"{lnk.link_status} ({lnk.origin}, confidence={lnk.confidence:.2f}): {lnk.rationale}"[:320],
                        full_excerpt=f"{lnk.link_status} ({lnk.origin}, confidence={lnk.confidence:.2f}): {lnk.rationale}"[:900],
                        score=_apply_boost("contribution_link", score),
                        origin=lnk.origin,
                        validation_status="verified_against_source" if is_confirmed else "unresolved",
                        review_status=lnk.link_status,
                        source_id=next(iter(_parse_json_id_list(lnk.evidence_source_ids_json)), None),
                        location_label=f"{lnk.contribution_type} -> {lnk.target_type}",
                        checksum_or_version=f"link:{lnk.link_status}",
                    )
                )

        if any(tok in {"undocumented", "undocumented_hotspot", "documentation", "risk", "risks", "signal"} for tok in tokens):
            from backend.app.integrations.github_analysis import compute_knowledge_risk_signals

            risks = compute_knowledge_risk_signals(
                repos=[r for r in all_repos if r.id in active_repo_ids],
                commits=gh_commits,
                changed_files=gh_files,
                links=gh_links,
                decisions=decisions,
                code_components=components,
            )
            for idx, sig in enumerate(risks[:4]):
                sig_text = f"{sig['title']}: {sig['description']}"
                s_score = max(1, _score_text(tokens, sig_text))
                hits.append(
                    RetrievalHit(
                        record_type="github_risk_signal",
                        record_id=f"risk_{sig['signal_type']}_{idx}",
                        title=str(sig["title"])[:200],
                        snippet=str(sig["description"])[:320],
                        full_excerpt=f"Signal ({sig['severity']}): {sig_text}"[:900],
                        score=_apply_boost("github_risk_signal", s_score),
                        origin="observed_in_record",
                        validation_status="unresolved",
                        location_label=str(sig.get("subject_ref") or ""),
                    )
                )

    # Deduplicate by (record_type, record_id, chunk_id) so distinct chunks from one source survive
    deduped: dict[tuple[str, str, str], RetrievalHit] = {}
    for h in hits:
        key = (h.record_type, h.record_id, h.chunk_id or "")
        if key not in deduped or h.score > deduped[key].score:
            deduped[key] = h
    sorted_hits = sorted(
        deduped.values(),
        key=lambda h: (-h.score, h.record_type, h.record_id, h.chunk_id or ""),
    )
    return sorted_hits[:limit], excluded_notes


def search_project_knowledge(
    db: Session,
    organization_id: str,
    project_id: str,
    query: str,
    current_user_id: str,
    limit: int = 12,
    include_private_user_ai: bool = False,
) -> list[RetrievalHit]:
    """Search permitted project records without leaking private, quarantined, superseded, or cross-tenant data."""
    hits, _ = collect_project_evidence_candidates(
        db=db,
        organization_id=organization_id,
        project_id=project_id,
        query=query,
        current_user_id=current_user_id,
        include_private_user_ai=include_private_user_ai,
        limit=limit,
    )
    return hits
