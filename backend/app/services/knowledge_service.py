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
from backend.app.ai.schemas import (
    ClaimOrigin,
    ClaimType,
    DerivedClaim,
    ExtractedClaim,
    SourceRecord,
    SourceType,
    ValidationStatus,
)
from backend.app.ai.validation.span_validator import (
    detect_contradictions,
    validate_derived_claim,
    validate_extracted_claim,
)
from backend.app.core.errors import AppError, ConflictError, NotFoundError, ValidationDomainError
from backend.app.core.metrics import metrics_registry
from backend.app.models.collaboration import Conversation, Message
from backend.app.models.knowledge import (
    CorrectionRequest,
    Document,
    DocumentVersion,
    KnowledgeFact,
    SourceChunk,
    SourceRecordModel,
)
from backend.app.models.operations import AIUsageRecord
from backend.app.models.tenancy import Organization
from backend.app.repositories.tenant import get_scoped_or_404
from backend.app.services.audit import record_audit_log

MAX_CHUNKS_PER_EXTRACTION = 15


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


def _chunk_location_label(chunk: SourceChunk | None) -> str | None:
    if chunk is None:
        return None
    if chunk.page_number is not None:
        return f"Page {chunk.page_number}"
    if chunk.section_title:
        return f"Section: {chunk.section_title}"
    if chunk.row_range:
        return f"CSV {chunk.row_range}"
    return f"Chars {chunk.start_char}-{chunk.end_char}"


def _parse_id_list(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return [str(x) for x in parsed if isinstance(x, str)]
    except ValueError:
        pass
    return []


async def extract_claims_from_source(
    db: Session,
    provider: AIProvider,
    organization_id: str,
    project_id: str,
    source_id: str,
    actor_user_id: str,
) -> list[KnowledgeFact]:
    """Run chunk-aware two-pass extraction, deterministic validation, dedup, and contradiction linking."""
    source_model = get_scoped_or_404(
        db, SourceRecordModel, source_id, organization_id, project_id, "Source not found."
    )
    if source_model.processing_status in {"source_document_deleted", "parse_failed", "no_meaningful_text", "queued"}:
        raise ConflictError(
            f"AI knowledge extraction is blocked because source status is '{source_model.processing_status}'."
        )
    linked_doc: Document | None = None
    linked_ver: DocumentVersion | None = None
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

    chunks = list(
        db.scalars(
            select(SourceChunk)
            .where(
                SourceChunk.organization_id == organization_id,
                SourceChunk.project_id == project_id,
                SourceChunk.source_id == source_model.id,
            )
            .order_by(SourceChunk.chunk_index.asc())
        ).all()
    )
    if source_model.chunker_version:
        versioned_chunks = [c for c in chunks if c.chunker_version == source_model.chunker_version]
        if versioned_chunks:
            chunks = versioned_chunks

    extraction_units: list[tuple[SourceChunk | None, str]] = (
        [(ch, ch.content) for ch in chunks[:MAX_CHUNKS_PER_EXTRACTION]]
        if chunks
        else [(None, source_model.content)]
    )

    candidate_pairs: list[tuple[SourceChunk | None, ExtractedClaim]] = []
    for chunk_ref, unit_text in extraction_units:
        if not unit_text or not unit_text.strip():
            continue
        sys_prompt, usr_prompt = build_extraction_prompt(
            source_id=source_model.id,
            source_type=source_model.source_type,
            untrusted_content=unit_text,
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
            if linked_doc is not None and linked_ver is not None:
                linked_doc.extraction_status = "failed"
                linked_ver.extraction_status = "failed"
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
        for cand in envelope.claims:
            candidate_pairs.append((chunk_ref, cand))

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

    existing_facts = list(
        db.scalars(
            select(KnowledgeFact).where(
                KnowledgeFact.organization_id == organization_id,
                KnowledgeFact.project_id == project_id,
                ~KnowledgeFact.validation_status.in_(("rejected", "superseded")),
            )
        ).all()
    )
    existing_keys = {
        (f.claim_text.strip(), f.supporting_text.strip(), f.source_ids_json)
        for f in existing_facts
    }

    created_facts: list[KnowledgeFact] = []
    created_schema_claims: list[tuple[KnowledgeFact, ExtractedClaim]] = []

    for chunk_ref, candidate in candidate_pairs:
        # Preserve interpretation origin distinctly; reset validation_status before Pass 2.
        if candidate.origin == ClaimOrigin.AI_GENERATED_INTERPRETATION:
            fact_origin = ClaimOrigin.AI_GENERATED_INTERPRETATION.value
            resulting_status = ValidationStatus.UNRESOLVED.value
            matched_ids = candidate.source_ids or [source_model.id]
            clean_claim_text = candidate.claim
            clean_supporting = candidate.supporting_text
        else:
            sanitized_candidate = ExtractedClaim(
                claim_id=candidate.claim_id,
                claim=candidate.claim,
                claim_type=candidate.claim_type,
                origin=ClaimOrigin.OBSERVED_IN_RECORD,
                source_ids=candidate.source_ids or [source_model.id],
                supporting_text=candidate.supporting_text,
                validation_status=ValidationStatus.UNRESOLVED,
            )
            val = validate_extracted_claim(sanitized_candidate, sources_map, project_id)
            fact_origin = sanitized_candidate.origin.value
            resulting_status = val.resulting_status.value
            matched_ids = val.matched_source_ids or sanitized_candidate.source_ids
            clean_claim_text = sanitized_candidate.claim
            clean_supporting = sanitized_candidate.supporting_text

        matched_chunk = chunk_ref
        if matched_chunk is None and chunks and clean_supporting:
            matched_chunk = next((c for c in chunks if clean_supporting in c.content), None)
        elif (
            matched_chunk is not None
            and clean_supporting
            and clean_supporting not in matched_chunk.content
            and chunks
        ):
            matched_chunk = next((c for c in chunks if clean_supporting in c.content), matched_chunk)

        src_json = json.dumps(matched_ids)
        dedup_key = (clean_claim_text.strip(), clean_supporting.strip(), src_json)
        if dedup_key in existing_keys:
            continue
        existing_keys.add(dedup_key)

        fact = KnowledgeFact(
            organization_id=organization_id,
            project_id=project_id,
            record_kind="extracted",
            claim_type=candidate.claim_type.value,
            claim_text=clean_claim_text,
            origin=fact_origin,
            validation_status=resulting_status,
            review_status="pending",
            source_ids_json=src_json,
            supporting_fact_ids_json="[]",
            supporting_text=clean_supporting,
            derivation_description="",
            model_id=getattr(provider, "model_name", "unknown"),
            prompt_version=EXTRACTION_PROMPT_VERSION,
            semantic_support_assessed=False,
            chunk_id=matched_chunk.id if matched_chunk is not None else None,
            location_label=_chunk_location_label(matched_chunk),
        )
        db.add(fact)
        created_facts.append(fact)
        if resulting_status == ValidationStatus.VERIFIED_AGAINST_SOURCE.value:
            created_schema_claims.append(
                (
                    fact,
                    ExtractedClaim(
                        claim_id=candidate.claim_id,
                        claim=clean_claim_text,
                        claim_type=candidate.claim_type,
                        origin=ClaimOrigin.OBSERVED_IN_RECORD,
                        source_ids=matched_ids,
                        supporting_text=clean_supporting,
                        validation_status=ValidationStatus.VERIFIED_AGAINST_SOURCE,
                    ),
                )
            )

    db.flush()

    # Run deterministic contradiction detection across existing + newly verified facts
    if created_schema_claims:
        fact_by_schema_id: dict[str, KnowledgeFact] = {}
        schema_pool: list[ExtractedClaim] = []
        for ex in existing_facts:
            if ex.validation_status not in {
                ValidationStatus.VERIFIED_AGAINST_SOURCE.value,
                ValidationStatus.CONTRADICTED.value,
            }:
                continue
            try:
                ct_enum = ClaimType(ex.claim_type)
            except ValueError:
                ct_enum = ClaimType.PROJECT_FACT
            try:
                orig_enum = ClaimOrigin(ex.origin)
            except ValueError:
                orig_enum = ClaimOrigin.OBSERVED_IN_RECORD
            if orig_enum == ClaimOrigin.AI_GENERATED_INTERPRETATION:
                continue
            schema_id = f"existing:{ex.id}"
            fact_by_schema_id[schema_id] = ex
            schema_pool.append(
                ExtractedClaim(
                    claim_id=schema_id,
                    claim=ex.claim_text,
                    claim_type=ct_enum,
                    origin=orig_enum,
                    source_ids=_parse_id_list(ex.source_ids_json) or [source_model.id],
                    supporting_text=ex.supporting_text or ex.claim_text[:40],
                    validation_status=ValidationStatus.CONTRADICTED,
                )
            )
        for fact_obj, sc in created_schema_claims:
            schema_id = f"new:{fact_obj.id}"
            fact_by_schema_id[schema_id] = fact_obj
            schema_pool.append(
                ExtractedClaim(
                    claim_id=schema_id,
                    claim=sc.claim,
                    claim_type=sc.claim_type,
                    origin=sc.origin,
                    source_ids=sc.source_ids,
                    supporting_text=sc.supporting_text,
                    validation_status=sc.validation_status,
                )
            )

        conflicts = detect_contradictions(schema_pool)
        for conflict in conflicts:
            fa = fact_by_schema_id.get(conflict.claim_a_id)
            fb = fact_by_schema_id.get(conflict.claim_b_id)
            if fa is None or fb is None or fa.id == fb.id:
                continue
            fa.validation_status = ValidationStatus.CONTRADICTED.value
            fb.validation_status = ValidationStatus.CONTRADICTED.value
            fa.review_status = "flagged"
            fb.review_status = "flagged"
            a_links = set(_parse_id_list(fa.contradicts_fact_ids_json))
            b_links = set(_parse_id_list(fb.contradicts_fact_ids_json))
            a_links.add(fb.id)
            b_links.add(fa.id)
            fa.contradicts_fact_ids_json = json.dumps(sorted(a_links))
            fb.contradicts_fact_ids_json = json.dumps(sorted(b_links))
            record_audit_log(
                db,
                organization_id,
                actor_user_id,
                "knowledge.contradiction_detected",
                "knowledge_fact",
                fa.id,
                project_id=project_id,
                metadata={"conflicting_fact_id": fb.id, "reason": conflict.reason},
            )

    if linked_doc is not None and linked_ver is not None:
        has_any_facts = bool(created_facts) or any(
            source_model.id in _parse_id_list(ef.source_ids_json) for ef in existing_facts
        )
        new_ext_status = "completed" if has_any_facts else "no_claims"
        linked_doc.extraction_status = new_ext_status
        linked_ver.extraction_status = new_ext_status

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


def review_knowledge_fact(
    db: Session,
    organization_id: str,
    project_id: str,
    fact_id: str,
    reviewer_user_id: str,
    action: str,
    notes: str = "",
    *,
    related_fact_id: str | None = None,
    replacement_claim_text: str | None = None,
) -> KnowledgeFact:
    """Explicit human review lifecycle for a knowledge fact preserving historical auditability."""
    fact = get_scoped_or_404(
        db, KnowledgeFact, fact_id, organization_id, project_id, "Knowledge fact not found."
    )
    if action == "confirm_human_reviewed":
        if fact.validation_status in {ValidationStatus.REJECTED.value, ValidationStatus.SUPERSEDED.value}:
            raise ConflictError("Cannot mark rejected or superseded fact as human reviewed.")
        fact.review_status = "human_reviewed"
        # Preserve epistemic boundary: AI interpretations are never promoted to verified_against_source automatically.
        fact.semantic_support_assessed = fact.origin != ClaimOrigin.AI_GENERATED_INTERPRETATION.value
        audit_action = "knowledge.fact_human_reviewed"
    elif action == "mark_contradicted":
        fact.validation_status = ValidationStatus.CONTRADICTED.value
        fact.review_status = "flagged"
        if related_fact_id and related_fact_id != fact.id:
            other = get_scoped_or_404(
                db, KnowledgeFact, related_fact_id, organization_id, project_id, "Related fact not found."
            )
            other.validation_status = ValidationStatus.CONTRADICTED.value
            other.review_status = "flagged"
            f_links = sorted(set(_parse_id_list(fact.contradicts_fact_ids_json)) | {other.id})
            o_links = sorted(set(_parse_id_list(other.contradicts_fact_ids_json)) | {fact.id})
            fact.contradicts_fact_ids_json = json.dumps(f_links)
            other.contradicts_fact_ids_json = json.dumps(o_links)
        audit_action = "knowledge.fact_marked_contradicted"
    elif action == "mark_unresolved":
        fact.validation_status = ValidationStatus.UNRESOLVED.value
        fact.review_status = "pending"
        audit_action = "knowledge.fact_marked_unresolved"
    elif action == "supersede":
        clean_replacement = (replacement_claim_text or "").strip()
        if not clean_replacement:
            raise ValidationDomainError("Superseding a fact requires replacement_claim_text.")
        new_fact = KnowledgeFact(
            organization_id=organization_id,
            project_id=project_id,
            record_kind=fact.record_kind,
            claim_type=fact.claim_type,
            claim_text=clean_replacement,
            origin=ClaimOrigin.STATED_BY_MEMBER.value,
            validation_status=ValidationStatus.VERIFIED_AGAINST_SOURCE.value
            if _parse_id_list(fact.source_ids_json) and fact.supporting_text.strip()
            else ValidationStatus.UNRESOLVED.value,
            review_status="human_reviewed",
            source_ids_json=fact.source_ids_json,
            supporting_fact_ids_json=fact.supporting_fact_ids_json,
            supporting_text=fact.supporting_text,
            derivation_description=fact.derivation_description,
            semantic_support_assessed=True,
            chunk_id=fact.chunk_id,
            location_label=fact.location_label,
        )
        db.add(new_fact)
        db.flush()
        fact.validation_status = ValidationStatus.SUPERSEDED.value
        fact.superseded_by_id = new_fact.id
        fact.review_status = "human_reviewed"
        record_audit_log(
            db,
            organization_id,
            reviewer_user_id,
            "knowledge.fact_superseded",
            "knowledge_fact",
            fact.id,
            project_id=project_id,
            metadata={"superseded_by_id": new_fact.id, "notes": notes[:200]},
        )
        return new_fact
    else:
        raise ValidationDomainError(f"Unsupported review action '{action}'.")

    db.flush()
    record_audit_log(
        db,
        organization_id,
        reviewer_user_id,
        audit_action,
        "knowledge_fact",
        fact.id,
        project_id=project_id,
        metadata={"notes": notes[:200]},
    )
    return fact


def create_derived_interpretation(
    db: Session,
    organization_id: str,
    project_id: str,
    actor_user_id: str,
    claim_text: str,
    claim_type: ClaimType,
    supporting_fact_ids: list[str],
    supporting_source_ids: list[str],
    derivation_description: str,
) -> KnowledgeFact:
    """Create a provenance-validated DerivedClaim guaranteed never to be verified_against_source."""
    db_facts = {
        f.id: f
        for f in db.scalars(
            select(KnowledgeFact).where(
                KnowledgeFact.organization_id == organization_id,
                KnowledgeFact.project_id == project_id,
                KnowledgeFact.id.in_(supporting_fact_ids),
            )
        ).all()
    }
    db_sources = {
        s.id: s
        for s in db.scalars(
            select(SourceRecordModel).where(
                SourceRecordModel.organization_id == organization_id,
                SourceRecordModel.project_id == project_id,
                SourceRecordModel.id.in_(supporting_source_ids),
            )
        ).all()
    }
    schema_facts: dict[str, ExtractedClaim] = {}
    for fid, f in db_facts.items():
        schema_facts[fid] = ExtractedClaim(
            claim_id=fid,
            claim=f.claim_text,
            claim_type=ClaimType(f.claim_type) if f.claim_type in {c.value for c in ClaimType} else ClaimType.PROJECT_FACT,
            origin=ClaimOrigin.OBSERVED_IN_RECORD,
            source_ids=_parse_id_list(f.source_ids_json) or supporting_source_ids[:1],
            supporting_text=f.supporting_text or f.claim_text[:40],
            validation_status=(
                ValidationStatus(f.validation_status)
                if f.validation_status in {v.value for v in ValidationStatus}
                else ValidationStatus.UNRESOLVED
            ),
        )
    schema_sources: dict[str, SourceRecord] = {}
    for sid, s in db_sources.items():
        schema_sources[sid] = SourceRecord(
            source_id=sid,
            project_id=project_id,
            source_type=SourceType(s.source_type) if s.source_type in {st.value for st in SourceType} else SourceType.OVERVIEW,
            content=s.content or s.title,
            version=s.version,
            title=s.title,
        )

    derived_schema = DerivedClaim(
        claim_id=f"drv_{supporting_fact_ids[0][:12]}",
        claim=claim_text,
        origin=ClaimOrigin.AI_GENERATED_INTERPRETATION,
        supporting_fact_ids=supporting_fact_ids,
        supporting_source_ids=supporting_source_ids,
        derivation_description=derivation_description,
        validation_status=ValidationStatus.UNRESOLVED,
    )
    val = validate_derived_claim(derived_schema, schema_facts, schema_sources, project_id)
    if val.resulting_status == ValidationStatus.REJECTED:
        raise ValidationDomainError(
            "; ".join(val.failure_reasons) or "Derived interpretation failed provenance validation."
        )

    fact = KnowledgeFact(
        organization_id=organization_id,
        project_id=project_id,
        record_kind="derived",
        claim_type=claim_type.value,
        claim_text=derived_schema.claim,
        origin=ClaimOrigin.AI_GENERATED_INTERPRETATION.value,
        validation_status=val.resulting_status.value,
        review_status="pending",
        source_ids_json=json.dumps(derived_schema.supporting_source_ids),
        supporting_fact_ids_json=json.dumps(derived_schema.supporting_fact_ids),
        supporting_text="",
        derivation_description=derived_schema.derivation_description,
        model_id="member_or_derived",
        prompt_version=EXTRACTION_PROMPT_VERSION,
        semantic_support_assessed=False,
    )
    db.add(fact)
    db.flush()
    record_audit_log(
        db,
        organization_id,
        actor_user_id,
        "knowledge.derived_created",
        "knowledge_fact",
        fact.id,
        project_id=project_id,
    )
    return fact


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
            validation_status=(
                old_fact.validation_status
                if old_fact.validation_status != ValidationStatus.CONTRADICTED.value
                else ValidationStatus.VERIFIED_AGAINST_SOURCE.value
            ),
            review_status="human_reviewed",
            source_ids_json=old_fact.source_ids_json,
            supporting_fact_ids_json=old_fact.supporting_fact_ids_json,
            supporting_text=old_fact.supporting_text,
            derivation_description=old_fact.derivation_description,
            semantic_support_assessed=True,
            chunk_id=old_fact.chunk_id,
            location_label=old_fact.location_label,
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
            f"[{h.record_id}] ({h.record_type}, origin={h.origin}, validation={h.validation_status}"
            + (f", location={h.location_label}" if h.location_label else "")
            + f"): {h.title} — {h.snippet}"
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
            "source_id": h.source_id,
            "chunk_id": h.chunk_id,
            "location_label": h.location_label,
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
