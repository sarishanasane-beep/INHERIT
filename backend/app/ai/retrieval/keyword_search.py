"""Permission-filtered keyword retrieval across permitted project knowledge and chunks."""

from __future__ import annotations

import json
import re

from pydantic import BaseModel, ConfigDict
from sqlalchemy import String, and_, cast, select
from sqlalchemy.orm import Session

from backend.app.models.collaboration import Conversation, Message, Task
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
    source_id: str | None = None
    chunk_id: str | None = None
    location_label: str | None = None


def _tokenize(text: str) -> list[str]:
    return [tok for tok in _TOKEN_RE.findall(text.lower()) if tok not in _STOPWORDS]


def _score_text(query_tokens: list[str], text: str) -> int:
    if not query_tokens:
        return 0
    doc_tokens = set(_TOKEN_RE.findall(text.lower()))
    return sum(1 for tok in query_tokens if tok in doc_tokens)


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
    tokens = _tokenize(query)
    hits: list[RetrievalHit] = []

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

    blocked_source_ids: set[str] = set()
    seen_source_ids: set[str] = set()
    for src, doc, ver in source_rows:
        if src.id in seen_source_ids:
            continue
        seen_source_ids.add(src.id)
        if not _is_source_retrieval_allowed(src, doc, ver):
            blocked_source_ids.add(src.id)
            continue

        src_chunks = [
            ch
            for ch in chunks_by_source.get(src.id, [])
            if not src.chunker_version or ch.chunker_version == src.chunker_version
        ]
        if src_chunks:
            best_chunk: SourceChunk | None = None
            best_score = 0
            for ch in src_chunks:
                ch_score = _score_text(tokens, f"{src.title} {ch.section_title or ''} {ch.content}")
                if ch_score > best_score:
                    best_score = ch_score
                    best_chunk = ch
            if best_chunk is not None and best_score > 0:
                hits.append(
                    RetrievalHit(
                        record_type="source",
                        record_id=src.id,
                        title=src.title,
                        snippet=best_chunk.content[:320],
                        score=best_score,
                        origin=src.origin,
                        source_id=src.id,
                        chunk_id=best_chunk.id,
                        location_label=_format_chunk_location(best_chunk),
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
                        score=score,
                        origin=src.origin,
                        source_id=src.id,
                    )
                )

    facts = db.scalars(
        select(KnowledgeFact).where(
            KnowledgeFact.organization_id == organization_id,
            KnowledgeFact.project_id == project_id,
            ~KnowledgeFact.validation_status.in_(("rejected", "superseded")),
        )
    ).all()
    for fact in facts:
        referenced_sources = set(_parse_json_id_list(fact.source_ids_json))
        if referenced_sources & blocked_source_ids:
            continue
        score = _score_text(tokens, f"{fact.claim_text} {fact.supporting_text}")
        if score > 0:
            hits.append(
                RetrievalHit(
                    record_type="knowledge_fact",
                    record_id=fact.id,
                    title=fact.claim_type,
                    snippet=fact.claim_text[:320],
                    score=score + 1,
                    origin=fact.origin,
                    validation_status=fact.validation_status,
                    source_id=next(iter(referenced_sources), None),
                    chunk_id=fact.chunk_id,
                    location_label=fact.location_label,
                )
            )

    decisions = db.scalars(
        select(TechnicalDecision).where(
            TechnicalDecision.organization_id == organization_id,
            TechnicalDecision.project_id == project_id,
        )
    ).all()
    for dec in decisions:
        score = _score_text(tokens, f"{dec.title} {dec.problem} {dec.chosen_solution} {dec.rationale}")
        if score > 0:
            hits.append(
                RetrievalHit(
                    record_type="decision",
                    record_id=dec.id,
                    title=dec.title,
                    snippet=f"{dec.chosen_solution} — {dec.rationale}"[:320],
                    score=score,
                    origin="stated_by_member",
                )
            )

    tasks = db.scalars(
        select(Task).where(
            Task.organization_id == organization_id,
            Task.project_id == project_id,
        )
    ).all()
    for task in tasks:
        score = _score_text(tokens, f"{task.title} {task.description} {task.status}")
        if score > 0:
            hits.append(
                RetrievalHit(
                    record_type="task",
                    record_id=task.id,
                    title=f"{task.title} [{task.status}]",
                    snippet=task.description[:320] or task.status,
                    score=score,
                    origin="observed_in_record",
                )
            )

    questions = db.scalars(
        select(OpenQuestion).where(
            OpenQuestion.organization_id == organization_id,
            OpenQuestion.project_id == project_id,
        )
    ).all()
    for q in questions:
        score = _score_text(tokens, f"{q.question} {q.description} {q.resolution_summary or ''}")
        if score > 0:
            hits.append(
                RetrievalHit(
                    record_type="open_question",
                    record_id=q.id,
                    title=q.question,
                    snippet=(q.resolution_summary or q.description or q.status)[:320],
                    score=score,
                    origin="stated_by_member",
                )
            )

    components = db.scalars(
        select(CodeComponent).where(
            CodeComponent.organization_id == organization_id,
            CodeComponent.project_id == project_id,
        )
    ).all()
    for comp in components:
        score = _score_text(tokens, f"{comp.name} {comp.repo_path} {comp.description}")
        if score > 0:
            hits.append(
                RetrievalHit(
                    record_type="code_component",
                    record_id=comp.id,
                    title=comp.name,
                    snippet=f"{comp.component_type} ({comp.repo_path}): {comp.description}"[:320],
                    score=score,
                    origin="observed_in_record",
                )
            )

    # Conversations: ALWAYS exclude other users' private_ai conversations!
    convos = db.scalars(
        select(Conversation).where(
            Conversation.organization_id == organization_id,
            Conversation.project_id == project_id,
        )
    ).all()
    allowed_convo_ids = {
        c.id
        for c in convos
        if c.visibility == "project_shared"
        or (include_private_user_ai and c.visibility == "private_ai" and c.owner_user_id == current_user_id)
    }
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
                        title="Project conversation excerpt",
                        snippet=msg.content[:320],
                        score=score,
                        origin="stated_by_member",
                    )
                )

    hits.sort(key=lambda h: h.score, reverse=True)
    return hits[:limit]
