"""Knowledge Engine and Project AI Assistant services."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone

from pydantic import BaseModel, Field
from sqlalchemy import String, cast, func, select
from sqlalchemy.orm import Session

from backend.app.ai.prompts.templates import (
    ASSISTANT_PROMPT_VERSION,
    EXTRACTION_PROMPT_VERSION,
    build_assistant_prompt,
    build_extraction_prompt,
)
from backend.app.ai.providers.base import AIProvider, AIProviderError, AIRequest
from backend.app.ai.retrieval.keyword_search import RetrievalHit, search_project_knowledge
from backend.app.ai.schemas import ClaimOrigin, ClaimType, ExtractedClaim, SourceRecord, SourceType, ValidationStatus
from backend.app.ai.validation.span_validator import validate_extracted_claim
from backend.app.core.errors import AppError, ConflictError, NotFoundError, ValidationDomainError
from backend.app.core.metrics import metrics_registry
from backend.app.models.collaboration import Conversation, Message
from backend.app.models.knowledge import (
    CorrectionRequest,
    Document,
    DocumentVersion,
    KnowledgeFact,
    SourceRecordModel,
)
from backend.app.models.operations import AIUsageRecord
from backend.app.models.tenancy import Organization
from backend.app.repositories.tenant import get_scoped_or_404
from backend.app.services.audit import record_audit_log


class _ExtractionEnvelope(BaseModel):
    claims: list[ExtractedClaim] = Field(default_factory=list)


def _check_org_ai_budget(db: Session, organization_id: str) -> None:
    """Enforce per-organization daily AI token limit."""
    org = db.scalar(select(Organization).where(Organization.id == organization_id))
    if org is None:
        raise NotFoundError("Organization not found.")

    today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    used_tokens = db.scalar(
        select(
            func.coalesce(func.sum(AIUsageRecord.input_tokens + AIUsageRecord.output_tokens), 0)
        ).where(
            AIUsageRecord.organization_id == organization_id,
            AIUsageRecord.created_at >= today_start,
        )
    )
    if int(used_tokens or 0) >= org.ai_daily_token_limit:
        raise AppError(
            "ai_budget_exceeded",
            "Organization daily AI token limit reached.",
            status_code=429,
        )


def _record_ai_usage(
    db: Session,
    organization_id: str,
    project_id: str,
    user_id: str | None,
    provider: str,
    model: str,
    prompt_version: str,
    operation_type: str,
    input_tokens: int,
    output_tokens: int,
    latency_ms: float,
    status: str = "succeeded",
    error_category: str | None = None,
) -> AIUsageRecord:
    record = AIUsageRecord(
        organization_id=organization_id,
        project_id=project_id,
        user_id=user_id,
        provider=provider,
        model=model,
        prompt_version=prompt_version,
        operation_type=operation_type,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        latency_ms=latency_ms,
        status=status,
        error_category=error_category,
    )
    db.add(record)
    metrics_registry.increment("ai_tokens_recorded_total", input_tokens + output_tokens)
    return record


async def extract_claims_from_source(
    db: Session,
    provider: AIProvider,
    organization_id: str,
    project_id: str,
    source_id: str,
    actor_user_id: str,
) -> list[KnowledgeFact]:
    """Run two-pass extraction + deterministic span validation on a project source."""
    source_model = get_scoped_or_404(
        db, SourceRecordModel, source_id, organization_id, project_id, "Source not found."
    )
    if source_model.processing_status == "source_document_deleted":
        raise ConflictError(
            "AI knowledge extraction is blocked because the source document was deleted."
        )
    if source_model.external_ref:
        linked_doc = db.scalar(
            select(Document).where(
                Document.organization_id == organization_id,
                Document.project_id == project_id,
                Document.id == source_model.external_ref,
            )
        )
        if linked_doc is None and source_model.source_type in {"architecture_doc", "overview"}:
            raise ConflictError(
                "AI knowledge extraction is blocked because the linked source document is missing."
            )
        if linked_doc is not None:
            if (
                linked_doc.scan_status != "clean"
                or not linked_doc.scan_checksum
                or linked_doc.scan_checksum != linked_doc.checksum
            ):
                raise ConflictError(
                    f"AI knowledge extraction is blocked because source document scan_status is '{linked_doc.scan_status}'."
                )
            linked_ver = db.scalar(
                select(DocumentVersion).where(
                    DocumentVersion.organization_id == organization_id,
                    DocumentVersion.project_id == project_id,
                    DocumentVersion.document_id == linked_doc.id,
                    cast(DocumentVersion.version_number, String) == source_model.version,
                )
            )
            if (
                linked_ver is None
                or linked_ver.version_number != linked_doc.current_version
                or linked_ver.scan_status != "clean"
                or not linked_ver.scan_checksum
                or linked_ver.scan_checksum != linked_ver.checksum
                or linked_ver.checksum != linked_doc.checksum
            ):
                raise ConflictError(
                    "AI knowledge extraction is blocked because the source document version is superseded, unverified, or mismatched."
                )
    _check_org_ai_budget(db, organization_id)

    sys_prompt, usr_prompt = build_extraction_prompt(
        source_id=source_model.id,
        source_type=source_model.source_type,
        untrusted_content=source_model.content,
    )
    req = AIRequest(
        system_prompt=sys_prompt,
        user_prompt=usr_prompt,
        prompt_version=EXTRACTION_PROMPT_VERSION,
        operation_type="knowledge_extraction",
    )

    start = time.perf_counter()
    try:
        envelope = await provider.generate_structured(req, _ExtractionEnvelope)
    except AIProviderError as exc:
        _record_ai_usage(
            db,
            organization_id,
            project_id,
            actor_user_id,
            getattr(provider, "provider_name", "unknown"),
            getattr(provider, "model_name", "unknown"),
            EXTRACTION_PROMPT_VERSION,
            "knowledge_extraction",
            0,
            0,
            (time.perf_counter() - start) * 1000.0,
            status="failed",
            error_category=type(exc).__name__,
        )
        raise AppError("ai_unavailable", str(exc), status_code=503) from exc

    latency_ms = (time.perf_counter() - start) * 1000.0
    _record_ai_usage(
        db,
        organization_id,
        project_id,
        actor_user_id,
        getattr(provider, "provider_name", "unknown"),
        getattr(provider, "model_name", "unknown"),
        EXTRACTION_PROMPT_VERSION,
        "knowledge_extraction",
        max(1, len(usr_prompt) // 4),
        max(1, len(envelope.model_dump_json()) // 4),
        latency_ms,
    )

    try:
        source_type_enum = SourceType(source_model.source_type)
    except ValueError:
        source_type_enum = SourceType.OVERVIEW

    source_record = SourceRecord(
        source_id=source_model.id,
        project_id=project_id,
        source_type=source_type_enum,
        content=source_model.content,
        version=source_model.version,
        title=source_model.title,
    )
    sources_map = {source_record.source_id: source_record}

    created_facts: list[KnowledgeFact] = []
    for candidate in envelope.claims:
        # Never trust AI-supplied verified status; reset to unresolved before Pass 2.
        sanitized_candidate = ExtractedClaim(
            claim_id=candidate.claim_id,
            claim=candidate.claim,
            claim_type=candidate.claim_type,
            origin=(
                ClaimOrigin.OBSERVED_IN_RECORD
                if candidate.origin != ClaimOrigin.AI_GENERATED_INTERPRETATION
                else ClaimOrigin.AI_GENERATED_INTERPRETATION
            ),
            source_ids=candidate.source_ids or [source_model.id],
            supporting_text=candidate.supporting_text,
            validation_status=ValidationStatus.UNRESOLVED,
        )
        val = validate_extracted_claim(sanitized_candidate, sources_map, project_id)
        fact = KnowledgeFact(
            organization_id=organization_id,
            project_id=project_id,
            record_kind="extracted",
            claim_type=sanitized_candidate.claim_type.value,
            claim_text=sanitized_candidate.claim,
            origin=sanitized_candidate.origin.value,
            validation_status=val.resulting_status.value,
            review_status="pending",
            source_ids_json=json.dumps(val.matched_source_ids or sanitized_candidate.source_ids),
            supporting_fact_ids_json="[]",
            supporting_text=sanitized_candidate.supporting_text,
            derivation_description="",
            model_id=getattr(provider, "model_name", "unknown"),
            prompt_version=EXTRACTION_PROMPT_VERSION,
            semantic_support_assessed=False,
        )
        db.add(fact)
        created_facts.append(fact)

    db.flush()
    record_audit_log(
        db,
        organization_id,
        actor_user_id,
        "knowledge.extracted",
        "source_record",
        source_model.id,
        project_id=project_id,
        metadata={"facts_created": len(created_facts)},
    )
    return created_facts


def request_fact_correction(
    db: Session,
    organization_id: str,
    project_id: str,
    fact_id: str,
    actor_user_id: str,
    reason: str,
    suggested_correction: str,
) -> CorrectionRequest:
    """Create an auditable correction request without erasing historical facts."""
    fact = get_scoped_or_404(
        db, KnowledgeFact, fact_id, organization_id, project_id, "Knowledge fact not found."
    )
    corr = CorrectionRequest(
        organization_id=organization_id,
        project_id=project_id,
        fact_id=fact.id,
        requested_by_user_id=actor_user_id,
        original_claim_snapshot=fact.claim_text,
        reason=reason,
        suggested_correction=suggested_correction,
        status="pending",
    )
    db.add(corr)
    db.flush()
    record_audit_log(
        db,
        organization_id,
        actor_user_id,
        "knowledge.correction_requested",
        "knowledge_fact",
        fact.id,
        project_id=project_id,
    )
    return corr


def resolve_fact_correction(
    db: Session,
    organization_id: str,
    project_id: str,
    correction_id: str,
    reviewer_user_id: str,
    action: str,
    resolution_notes: str,
) -> CorrectionRequest:
    """Resolve a correction request; accepting supersedes the old record while preserving history."""
    corr = get_scoped_or_404(
        db,
        CorrectionRequest,
        correction_id,
        organization_id,
        project_id,
        "Correction request not found.",
    )
    if corr.status != "pending":
        raise ConflictError("Correction request has already been resolved.")

    old_fact = get_scoped_or_404(
        db, KnowledgeFact, corr.fact_id, organization_id, project_id, "Fact not found."
    )
    corr.reviewed_by_user_id = reviewer_user_id
    corr.resolution_notes = resolution_notes

    if action == "accept":
        new_fact = KnowledgeFact(
            organization_id=organization_id,
            project_id=project_id,
            record_kind=old_fact.record_kind,
            claim_type=old_fact.claim_type,
            claim_text=corr.suggested_correction,
            origin=ClaimOrigin.STATED_BY_MEMBER.value,
            validation_status=old_fact.validation_status,
            review_status="human_reviewed",
            source_ids_json=old_fact.source_ids_json,
            supporting_fact_ids_json=old_fact.supporting_fact_ids_json,
            supporting_text=old_fact.supporting_text,
            derivation_description=old_fact.derivation_description,
            semantic_support_assessed=True,
        )
        db.add(new_fact)
        db.flush()
        old_fact.validation_status = ValidationStatus.SUPERSEDED.value
        old_fact.superseded_by_id = new_fact.id
        corr.status = "accepted"
    elif action == "reject":
        corr.status = "rejected"
    elif action == "mark_unresolved":
        old_fact.validation_status = ValidationStatus.UNRESOLVED.value
        corr.status = "marked_unresolved"
    else:
        raise ValidationDomainError(f"Unsupported resolution action '{action}'.")

    record_audit_log(
        db,
        organization_id,
        reviewer_user_id,
        f"knowledge.correction_{corr.status}",
        "correction_request",
        corr.id,
        project_id=project_id,
    )
    return corr


async def ask_project_assistant(
    db: Session,
    provider: AIProvider,
    organization_id: str,
    project_id: str,
    user_id: str,
    question: str,
    conversation_id: str | None = None,
) -> tuple[Conversation, Message, list[RetrievalHit]]:
    """Answer a project question using permission-filtered retrieval and private history."""
    _check_org_ai_budget(db, organization_id)

    if conversation_id is not None:
        convo = get_scoped_or_404(
            db, Conversation, conversation_id, organization_id, project_id, "Conversation not found."
        )
        if convo.visibility == "private_ai" and convo.owner_user_id != user_id:
            raise NotFoundError("Conversation not found.")
    else:
        convo = Conversation(
            organization_id=organization_id,
            project_id=project_id,
            title=question[:80],
            visibility="private_ai",
            owner_user_id=user_id,
        )
        db.add(convo)
        db.flush()

    user_msg = Message(
        organization_id=organization_id,
        project_id=project_id,
        conversation_id=convo.id,
        author_user_id=user_id,
        role="user",
        content=question,
    )
    db.add(user_msg)

    hits = search_project_knowledge(
        db=db,
        organization_id=organization_id,
        project_id=project_id,
        query=question,
        current_user_id=user_id,
        limit=10,
        include_private_user_ai=False,
    )

    if not hits:
        answer_text = (
            "Insufficient evidence: No permitted project sources matched this question. "
            "Try recording a source document, technical decision, or open question first."
        )
        uncertainty = "Abstained because no permitted evidence matched the query."
        _record_ai_usage(
            db,
            organization_id,
            project_id,
            user_id,
            "deterministic_abstention",
            "none",
            ASSISTANT_PROMPT_VERSION,
            "assistant_query",
            0,
            0,
            0.0,
        )
    else:
        context_blocks = [
            f"[{h.record_id}] ({h.record_type}, origin={h.origin}, validation={h.validation_status}): "
            f"{h.title} — {h.snippet}"
            for h in hits
        ]
        sys_prompt, usr_prompt = build_assistant_prompt(question, context_blocks)
        req = AIRequest(
            system_prompt=sys_prompt,
            user_prompt=usr_prompt,
            prompt_version=ASSISTANT_PROMPT_VERSION,
            operation_type="assistant_query",
        )
        try:
            resp = await provider.generate(req)
        except AIProviderError as exc:
            _record_ai_usage(
                db,
                organization_id,
                project_id,
                user_id,
                getattr(provider, "provider_name", "unknown"),
                getattr(provider, "model_name", "unknown"),
                ASSISTANT_PROMPT_VERSION,
                "assistant_query",
                0,
                0,
                0.0,
                status="failed",
                error_category=type(exc).__name__,
            )
            raise AppError("ai_unavailable", str(exc), status_code=503) from exc

        answer_text = resp.content
        uncertainty = (
            "Answer synthesized from permitted project records; verify cited sources "
            "before treating interpretations as confirmed facts."
        )
        _record_ai_usage(
            db,
            organization_id,
            project_id,
            user_id,
            resp.provider,
            resp.model,
            resp.prompt_version,
            "assistant_query",
            resp.input_tokens or 0,
            resp.output_tokens or 0,
            resp.latency_ms or 0.0,
        )

    citations = [
        {
            "record_type": h.record_type,
            "record_id": h.record_id,
            "title": h.title,
            "origin": h.origin,
            "validation_status": h.validation_status,
        }
        for h in hits
    ]
    assistant_msg = Message(
        organization_id=organization_id,
        project_id=project_id,
        conversation_id=convo.id,
        author_user_id=None,
        role="assistant",
        content=answer_text,
        citations_json=json.dumps(citations),
        uncertainty_note=uncertainty,
    )
    db.add(assistant_msg)
    db.flush()
    return convo, assistant_msg, hits
