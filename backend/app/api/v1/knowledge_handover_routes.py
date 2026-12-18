"""Knowledge Engine, AI Assistant, Member Knowledge Cards, and Handover Engine routes."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.ai.providers.factory import build_ai_provider
from backend.app.ai.retrieval.keyword_search import search_project_knowledge
from backend.app.api.deps import (
    TransactionalAPIRoute,
    activate_tenant_context,
    get_app_settings,
    get_current_user,
    get_db,
)
from backend.app.core.config import Settings
from backend.app.core.errors import ForbiddenError, NotFoundError, ValidationDomainError
from backend.app.db.base import utc_now
from backend.app.models.collaboration import Conversation, Message
from backend.app.models.handover import (
    Handover,
    HandoverAccessGrant,
    HandoverAcknowledgement,
    HandoverApproval,
    HandoverItem,
    HandoverVersion,
)
from backend.app.models.knowledge import (
    CorrectionRequest,
    Document,
    DocumentVersion,
    KnowledgeFact,
    OpenQuestion,
    SourceChunk,
    SourceRecordModel,
)
from backend.app.models.tenancy import ProjectMember, User
from backend.app.repositories.tenant import get_scoped_or_404
from backend.app.schemas.api import (
    AssistantAskRequest,
    AssistantConversationUpdateRequest,
    AssistantEditMessageRequest,
    AssistantRegenerateRequest,
    DerivedInterpretationCreate,
    HandoverAcknowledgeCreate,
    HandoverApprovalCreate,
    HandoverAskRequest,
    HandoverCreate,
    HandoverGrantCreate,
    HandoverReviewActionRequest,
    HandoverTransferOwnershipRequest,
    HandoverVersionCreate,
    KnowledgeCorrectionCreate,
    KnowledgeCorrectionResolve,
    KnowledgeExtractRequest,
    KnowledgeFactReviewRequest,
    MemberCardDisputeRequest,
    OnboardingPlanUpdateRequest,
    ProactiveAlertActionRequest,
    QuestionCreate,
    RecommendationActionRequest,
    RiskEvaluateRequest,
    SourceChunkOut,
)
from backend.app.security.rbac import (
    PROJECT_ADMIN_ROLES,
    PROJECT_STANDARD_ROLES,
    PROJECT_WRITE_ROLES,
    has_active_handover_grant,
    require_org_member,
    require_project_in_org,
    require_project_member,
)
from backend.app.services.alert_engine import (
    evaluate_proactive_alerts,
    list_proactive_alerts,
    serialize_proactive_alert,
    update_proactive_alert_status,
)
from backend.app.services.audit import record_audit_log
from backend.app.services.dependency_engine import compute_project_dependencies
from backend.app.services.handover_intelligence import build_onboarding_plan
from backend.app.services.health_engine import assess_project_health
from backend.app.services.recommendation_engine import (
    generate_project_recommendations,
    list_project_recommendations,
    serialize_recommendation,
    update_recommendation_status,
)
from backend.app.services.risk_engine import (
    RiskEngineConfig,
    evaluate_project_risks,
    list_project_risks,
)
from backend.app.services.handover_service import (
    acknowledge_handover_version,
    approve_handover_version,
    assert_handover_scoped_access,
    build_or_refresh_member_card,
    check_and_notify_expiring_grants,
    create_handover_with_initial_version,
    create_new_handover_version,
    flag_member_card_dispute,
    publish_and_grant_handover,
    regenerate_handover_pack,
    request_handover_changes,
    submit_handover_for_review,
    transfer_task_ownership_for_handover,
)
from backend.app.services.knowledge_service import (
    ask_project_assistant,
    create_derived_interpretation,
    extract_claims_from_source,
    request_fact_correction,
    resolve_fact_correction,
    review_knowledge_fact,
)

router = APIRouter(
    prefix="/organizations/{organization_id}/projects/{project_id}",
    route_class=TransactionalAPIRoute,
)


@router.get("/knowledge/sources")
def list_sources(
    organization_id: str,
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_STANDARD_ROLES
    )
    activate_tenant_context(db, organization_id)
    rows = db.scalars(
        select(SourceRecordModel)
        .where(
            SourceRecordModel.organization_id == organization_id,
            SourceRecordModel.project_id == project_id,
        )
        .order_by(SourceRecordModel.created_at.desc())
    ).all()
    return [
        {
            "id": s.id,
            "source_type": s.source_type,
            "title": s.title,
            "version": s.version,
            "origin": s.origin,
            "processing_status": s.processing_status,
            "parser_name": s.parser_name,
            "parser_version": s.parser_version,
            "chunker_version": s.chunker_version,
            "external_ref": s.external_ref,
            "content": s.content,
            "created_at": s.created_at,
        }
        for s in rows
    ]


@router.get("/sources/{source_id}/chunks", response_model=list[SourceChunkOut])
def list_source_chunks(
    organization_id: str,
    project_id: str,
    source_id: str,
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[SourceChunkOut]:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_STANDARD_ROLES
    )
    activate_tenant_context(db, organization_id)
    src = get_scoped_or_404(
        db, SourceRecordModel, source_id, organization_id, project_id, "Source not found."
    )
    if src.processing_status in {"source_document_deleted", "quarantined_infected", "quarantined_pending_scan"}:
        raise ForbiddenError("Source chunks are unavailable because the source is deleted or quarantined.")
    if src.external_ref and src.source_type in {"architecture_doc", "overview"}:
        doc = db.scalar(
            select(Document).where(
                Document.organization_id == organization_id,
                Document.project_id == project_id,
                Document.id == src.external_ref,
            )
        )
        if doc is None or doc.scan_status != "clean":
            raise ForbiddenError("Source chunks are unavailable because the linked document is missing or unverified.")

    chunks = db.scalars(
        select(SourceChunk)
        .where(
            SourceChunk.organization_id == organization_id,
            SourceChunk.project_id == project_id,
            SourceChunk.source_id == src.id,
        )
        .order_by(SourceChunk.chunk_index.asc())
        .limit(limit)
        .offset(offset)
    ).all()
    return [
        SourceChunkOut(
            id=ch.id,
            source_id=ch.source_id,
            document_id=ch.document_id,
            document_version_id=ch.document_version_id,
            chunk_index=ch.chunk_index,
            content=ch.content,
            content_checksum=ch.content_checksum,
            page_number=ch.page_number,
            section_title=ch.section_title,
            row_range=ch.row_range,
            start_char=ch.start_char,
            end_char=ch.end_char,
            token_estimate=ch.token_estimate,
            parser_version=ch.parser_version,
            chunker_version=ch.chunker_version,
            created_at=ch.created_at,
        )
        for ch in chunks
    ]


@router.get("/knowledge/facts")
def list_knowledge_facts(
    organization_id: str,
    project_id: str,
    validation_status: str | None = Query(default=None),
    claim_type: str | None = Query(default=None),
    origin: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_STANDARD_ROLES
    )
    activate_tenant_context(db, organization_id)
    stmt = select(KnowledgeFact).where(
        KnowledgeFact.organization_id == organization_id,
        KnowledgeFact.project_id == project_id,
    )
    if validation_status:
        stmt = stmt.where(KnowledgeFact.validation_status == validation_status)
    if claim_type:
        stmt = stmt.where(KnowledgeFact.claim_type == claim_type)
    if origin:
        stmt = stmt.where(KnowledgeFact.origin == origin)
    facts = db.scalars(
        stmt.order_by(KnowledgeFact.created_at.desc()).limit(limit).offset(offset)
    ).all()
    return [
        {
            "id": f.id,
            "record_kind": f.record_kind,
            "claim_type": f.claim_type,
            "claim_text": f.claim_text,
            "origin": f.origin,
            "validation_status": f.validation_status,
            "review_status": f.review_status,
            "source_ids": json.loads(f.source_ids_json or "[]"),
            "supporting_fact_ids": json.loads(f.supporting_fact_ids_json or "[]"),
            "supporting_text": f.supporting_text,
            "derivation_description": f.derivation_description,
            "semantic_support_assessed": f.semantic_support_assessed,
            "superseded_by_id": f.superseded_by_id,
            "chunk_id": f.chunk_id,
            "location_label": f.location_label,
            "confidence": f.confidence,
            "contradicts_fact_ids": json.loads(f.contradicts_fact_ids_json or "[]"),
            "model_id": f.model_id,
            "prompt_version": f.prompt_version,
            "created_at": f.created_at,
        }
        for f in facts
    ]


@router.get("/knowledge/facts/{fact_id}")
def get_knowledge_fact_detail(
    organization_id: str,
    project_id: str,
    fact_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_STANDARD_ROLES
    )
    activate_tenant_context(db, organization_id)
    fact = get_scoped_or_404(
        db, KnowledgeFact, fact_id, organization_id, project_id, "Knowledge fact not found."
    )
    source_ids: list[str] = json.loads(fact.source_ids_json or "[]")
    sources = []
    if source_ids:
        src_rows = db.scalars(
            select(SourceRecordModel).where(
                SourceRecordModel.organization_id == organization_id,
                SourceRecordModel.project_id == project_id,
                SourceRecordModel.id.in_(source_ids),
            )
        ).all()
        sources = [
            {
                "id": s.id,
                "source_type": s.source_type,
                "title": s.title,
                "version": s.version,
                "origin": s.origin,
                "processing_status": s.processing_status,
                "content": s.content,
                "created_at": s.created_at,
            }
            for s in src_rows
        ]
    corrections = db.scalars(
        select(CorrectionRequest)
        .where(
            CorrectionRequest.organization_id == organization_id,
            CorrectionRequest.project_id == project_id,
            CorrectionRequest.fact_id == fact.id,
        )
        .order_by(CorrectionRequest.created_at.desc())
    ).all()
    cited_chunk = None
    if fact.chunk_id:
        ch = db.scalar(
            select(SourceChunk).where(
                SourceChunk.organization_id == organization_id,
                SourceChunk.project_id == project_id,
                SourceChunk.id == fact.chunk_id,
            )
        )
        if ch is not None:
            cited_chunk = {
                "id": ch.id,
                "source_id": ch.source_id,
                "chunk_index": ch.chunk_index,
                "content": ch.content,
                "page_number": ch.page_number,
                "section_title": ch.section_title,
                "row_range": ch.row_range,
                "start_char": ch.start_char,
                "end_char": ch.end_char,
            }

    return {
        "id": fact.id,
        "record_kind": fact.record_kind,
        "claim_type": fact.claim_type,
        "claim_text": fact.claim_text,
        "origin": fact.origin,
        "validation_status": fact.validation_status,
        "review_status": fact.review_status,
        "source_ids": source_ids,
        "supporting_fact_ids": json.loads(fact.supporting_fact_ids_json or "[]"),
        "supporting_text": fact.supporting_text,
        "derivation_description": fact.derivation_description,
        "semantic_support_assessed": fact.semantic_support_assessed,
        "superseded_by_id": fact.superseded_by_id,
        "chunk_id": fact.chunk_id,
        "location_label": fact.location_label,
        "confidence": fact.confidence,
        "contradicts_fact_ids": json.loads(fact.contradicts_fact_ids_json or "[]"),
        "model_id": fact.model_id,
        "prompt_version": fact.prompt_version,
        "cited_chunk": cited_chunk,
        "created_at": fact.created_at,
        "sources": sources,
        "corrections": [
            {
                "id": c.id,
                "status": c.status,
                "reason": c.reason,
                "suggested_correction": c.suggested_correction,
                "resolution_notes": c.resolution_notes,
                "created_at": c.created_at,
            }
            for c in corrections
        ],
    }


@router.post("/knowledge/extract", status_code=201)
async def run_knowledge_extraction(
    organization_id: str,
    project_id: str,
    payload: KnowledgeExtractRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> list[dict]:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_WRITE_ROLES
    )
    activate_tenant_context(db, organization_id)

    provider = build_ai_provider(settings)
    facts = await extract_claims_from_source(
        db=db,
        provider=provider,
        organization_id=organization_id,
        project_id=project_id,
        source_id=payload.source_id,
        actor_user_id=current_user.id,
    )
    return [
        {
            "id": f.id,
            "claim_type": f.claim_type,
            "claim_text": f.claim_text,
            "origin": f.origin,
            "validation_status": f.validation_status,
            "review_status": f.review_status,
            "source_ids": json.loads(f.source_ids_json or "[]"),
            "supporting_text": f.supporting_text,
            "chunk_id": f.chunk_id,
            "location_label": f.location_label,
            "contradicts_fact_ids": json.loads(f.contradicts_fact_ids_json or "[]"),
        }
        for f in facts
    ]


@router.post("/knowledge/facts/{fact_id}/review")
def review_fact_endpoint(
    organization_id: str,
    project_id: str,
    fact_id: str,
    payload: KnowledgeFactReviewRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    allowed = PROJECT_ADMIN_ROLES if payload.action == "supersede" else PROJECT_WRITE_ROLES
    require_project_member(db, organization_id, project_id, current_user, allowed_roles=allowed)
    activate_tenant_context(db, organization_id)
    updated = review_knowledge_fact(
        db=db,
        organization_id=organization_id,
        project_id=project_id,
        fact_id=fact_id,
        reviewer_user_id=current_user.id,
        action=payload.action,
        notes=payload.notes,
        related_fact_id=payload.related_fact_id,
        replacement_claim_text=payload.replacement_claim_text,
    )
    return {
        "id": updated.id,
        "validation_status": updated.validation_status,
        "review_status": updated.review_status,
        "semantic_support_assessed": updated.semantic_support_assessed,
        "superseded_by_id": updated.superseded_by_id,
        "contradicts_fact_ids": json.loads(updated.contradicts_fact_ids_json or "[]"),
    }


@router.post("/knowledge/interpretations", status_code=201)
def create_derived_interpretation_endpoint(
    organization_id: str,
    project_id: str,
    payload: DerivedInterpretationCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_WRITE_ROLES
    )
    activate_tenant_context(db, organization_id)
    fact = create_derived_interpretation(
        db=db,
        organization_id=organization_id,
        project_id=project_id,
        actor_user_id=current_user.id,
        claim_text=payload.claim,
        claim_type=payload.claim_type,
        supporting_fact_ids=payload.supporting_fact_ids,
        supporting_source_ids=payload.supporting_source_ids,
        derivation_description=payload.derivation_description,
    )
    return {
        "id": fact.id,
        "record_kind": fact.record_kind,
        "claim_type": fact.claim_type,
        "claim_text": fact.claim_text,
        "origin": fact.origin,
        "validation_status": fact.validation_status,
        "supporting_fact_ids": json.loads(fact.supporting_fact_ids_json or "[]"),
        "source_ids": json.loads(fact.source_ids_json or "[]"),
        "semantic_support_assessed": fact.semantic_support_assessed,
    }


@router.get("/knowledge/search")
def search_knowledge(
    organization_id: str,
    project_id: str,
    q: str = Query(..., min_length=1, max_length=200),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_STANDARD_ROLES
    )
    activate_tenant_context(db, organization_id)
    hits = search_project_knowledge(
        db=db,
        organization_id=organization_id,
        project_id=project_id,
        query=q,
        current_user_id=current_user.id,
    )
    return [h.model_dump() for h in hits]


@router.post("/knowledge/facts/{fact_id}/corrections", status_code=201)
def create_correction_request(
    organization_id: str,
    project_id: str,
    fact_id: str,
    payload: KnowledgeCorrectionCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_WRITE_ROLES
    )
    activate_tenant_context(db, organization_id)
    corr = request_fact_correction(
        db=db,
        organization_id=organization_id,
        project_id=project_id,
        fact_id=fact_id,
        actor_user_id=current_user.id,
        reason=payload.reason,
        suggested_correction=payload.suggested_correction,
    )
    return {
        "id": corr.id,
        "fact_id": corr.fact_id,
        "status": corr.status,
        "original_claim_snapshot": corr.original_claim_snapshot,
        "suggested_correction": corr.suggested_correction,
    }


@router.post("/knowledge/corrections/{correction_id}/resolve")
def resolve_correction(
    organization_id: str,
    project_id: str,
    correction_id: str,
    payload: KnowledgeCorrectionResolve,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_ADMIN_ROLES
    )
    activate_tenant_context(db, organization_id)
    corr = resolve_fact_correction(
        db=db,
        organization_id=organization_id,
        project_id=project_id,
        correction_id=correction_id,
        reviewer_user_id=current_user.id,
        action=payload.action,
        resolution_notes=payload.resolution_notes,
    )
    return {"id": corr.id, "status": corr.status, "resolution_notes": corr.resolution_notes}


@router.get("/knowledge/corrections")
def list_corrections(
    organization_id: str,
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_STANDARD_ROLES
    )
    activate_tenant_context(db, organization_id)
    rows = db.scalars(
        select(CorrectionRequest)
        .where(
            CorrectionRequest.organization_id == organization_id,
            CorrectionRequest.project_id == project_id,
        )
        .order_by(CorrectionRequest.created_at.desc())
    ).all()
    return [
        {
            "id": r.id,
            "fact_id": r.fact_id,
            "status": r.status,
            "reason": r.reason,
            "original_claim_snapshot": r.original_claim_snapshot,
            "suggested_correction": r.suggested_correction,
            "created_at": r.created_at,
        }
        for r in rows
    ]


@router.get("/assistant/conversations")
def list_private_assistant_conversations(
    organization_id: str,
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    """List only the current user's private AI conversations in this project."""
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_WRITE_ROLES
    )
    activate_tenant_context(db, organization_id)
    convos = db.scalars(
        select(Conversation)
        .where(
            Conversation.organization_id == organization_id,
            Conversation.project_id == project_id,
            Conversation.visibility == "private_ai",
            Conversation.owner_user_id == current_user.id,
        )
        .order_by(Conversation.updated_at.desc(), Conversation.created_at.desc())
    ).all()
    return [
        {
            "id": c.id,
            "organization_id": c.organization_id,
            "project_id": c.project_id,
            "title": c.title,
            "visibility": c.visibility,
            "mode": c.mode,
            "owner_user_id": c.owner_user_id,
            "created_at": c.created_at,
            "updated_at": c.updated_at,
        }
        for c in convos
    ]


@router.patch("/assistant/conversations/{conversation_id}")
def rename_private_assistant_conversation(
    organization_id: str,
    project_id: str,
    conversation_id: str,
    payload: AssistantConversationUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Rename the current user's private AI conversation."""
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_WRITE_ROLES
    )
    activate_tenant_context(db, organization_id)
    convo = get_scoped_or_404(
        db, Conversation, conversation_id, organization_id, project_id, "Conversation not found."
    )
    if convo.visibility != "private_ai" or convo.owner_user_id != current_user.id:
        raise NotFoundError("Conversation not found.")
    convo.title = payload.title
    convo.updated_at = utc_now()
    db.flush()
    return {
        "id": convo.id,
        "organization_id": convo.organization_id,
        "project_id": convo.project_id,
        "title": convo.title,
        "visibility": convo.visibility,
        "mode": convo.mode,
        "owner_user_id": convo.owner_user_id,
        "created_at": convo.created_at,
        "updated_at": convo.updated_at,
    }


@router.delete("/assistant/conversations/{conversation_id}", status_code=204)
def delete_private_assistant_conversation(
    organization_id: str,
    project_id: str,
    conversation_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Delete the current user's private AI conversation."""
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_WRITE_ROLES
    )
    activate_tenant_context(db, organization_id)
    convo = get_scoped_or_404(
        db, Conversation, conversation_id, organization_id, project_id, "Conversation not found."
    )
    if convo.visibility != "private_ai" or convo.owner_user_id != current_user.id:
        raise NotFoundError("Conversation not found.")
    db.delete(convo)
    db.flush()


def _format_assistant_turn_response(turn, settings: Settings) -> dict:
    response: dict = {
        "conversation_id": turn.conversation.id,
        "visibility": turn.conversation.visibility,
        "mode": turn.conversation.mode,
        "message_id": turn.assistant_message.id,
        "answer": turn.assistant_message.content,
        "uncertainty_note": turn.assistant_message.uncertainty_note,
        "uncertainty_classification": turn.uncertainty_classification.value,
        "uncertainty_label": turn.uncertainty_label,
        "abstained": turn.abstained,
        "abstention_reason": turn.abstention_reason,
        "claims": [c.model_dump() for c in turn.claims],
        "follow_up_questions": turn.follow_up_questions,
        "citations": json.loads(turn.assistant_message.citations_json or "[]"),
        "evidence_count": len(turn.citations) if turn.citations else len(turn.hits),
        "provider": turn.provider,
        "model": turn.model,
        "prompt_version": turn.prompt_version,
        "idempotent_replay": turn.idempotent_replay,
    }
    if settings.inherit_env in {"development", "test"}:
        response["diagnostics"] = turn.diagnostics.model_dump()
    return response


@router.post("/assistant/ask", status_code=201)
async def ask_assistant(
    organization_id: str,
    project_id: str,
    payload: AssistantAskRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_WRITE_ROLES
    )
    activate_tenant_context(db, organization_id)

    from backend.app.ai.assistant.orchestrator import (
        assistant_idempotency_guard,
        orchestrate_project_assistant,
    )

    provider = build_ai_provider(settings)
    async with assistant_idempotency_guard(
        organization_id, project_id, current_user.id, payload.idempotency_key
    ) as clean_idem:
        turn = await orchestrate_project_assistant(
            db=db,
            provider=provider,
            organization_id=organization_id,
            project_id=project_id,
            user_id=current_user.id,
            question=payload.question,
            conversation_id=payload.conversation_id,
            mode=payload.mode,
            idempotency_key=clean_idem,
        )
        response = _format_assistant_turn_response(turn, settings)
        if clean_idem:
            # Commit before releasing the idempotency guard so concurrent requests see the persisted turn cleanly.
            db.commit()
    return response


@router.post("/assistant/conversations/{conversation_id}/messages/{message_id}/edit", status_code=201)
async def edit_and_resend_assistant_message(
    organization_id: str,
    project_id: str,
    conversation_id: str,
    message_id: str,
    payload: AssistantEditMessageRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_WRITE_ROLES
    )
    activate_tenant_context(db, organization_id)

    from backend.app.ai.assistant.orchestrator import (
        assistant_idempotency_guard,
        orchestrate_edit_and_resend,
    )

    provider = build_ai_provider(settings)
    async with assistant_idempotency_guard(
        organization_id, project_id, current_user.id, payload.idempotency_key
    ) as clean_idem:
        turn = await orchestrate_edit_and_resend(
            db=db,
            provider=provider,
            organization_id=organization_id,
            project_id=project_id,
            user_id=current_user.id,
            conversation_id=conversation_id,
            message_id=message_id,
            edited_question=payload.question,
            idempotency_key=clean_idem,
        )
        response = _format_assistant_turn_response(turn, settings)
        if clean_idem:
            db.commit()
    return response


@router.post("/assistant/conversations/{conversation_id}/messages/{message_id}/regenerate", status_code=201)
async def regenerate_assistant_message(
    organization_id: str,
    project_id: str,
    conversation_id: str,
    message_id: str,
    payload: AssistantRegenerateRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_WRITE_ROLES
    )
    activate_tenant_context(db, organization_id)

    from backend.app.ai.assistant.orchestrator import (
        assistant_idempotency_guard,
        orchestrate_regenerate_response,
    )

    idem_key = payload.idempotency_key if payload else None
    provider = build_ai_provider(settings)
    async with assistant_idempotency_guard(
        organization_id, project_id, current_user.id, idem_key
    ) as clean_idem:
        turn = await orchestrate_regenerate_response(
            db=db,
            provider=provider,
            organization_id=organization_id,
            project_id=project_id,
            user_id=current_user.id,
            conversation_id=conversation_id,
            message_id=message_id,
            idempotency_key=clean_idem,
        )
        response = _format_assistant_turn_response(turn, settings)
        if clean_idem:
            db.commit()
    return response


def _resolve_conversation_citation_detail(
    db: Session,
    *,
    organization_id: str,
    project_id: str,
    conversation_id: str,
    record_id: str,
    current_user_id: str,
    allowed_handover_version_ids: set[str] | None = None,
    allowed_record_types: set[str] | None = None,
) -> dict:
    """Resolve and re-authorize live source/chunk provenance for an assistant or handover citation."""
    convo = get_scoped_or_404(
        db, Conversation, conversation_id, organization_id, project_id, "Conversation not found."
    )
    if convo.visibility == "private_ai" and convo.owner_user_id != current_user_id:
        raise ForbiddenError("Private AI conversation citations are restricted to the conversation owner.")

    msgs = db.scalars(
        select(Message)
        .where(
            Message.organization_id == organization_id,
            Message.project_id == project_id,
            Message.conversation_id == convo.id,
            Message.role == "assistant",
        )
        .order_by(Message.created_at.desc())
    ).all()

    matched_citation: dict | None = None
    for m in msgs:
        for cit in json.loads(m.citations_json or "[]"):
            if cit.get("record_id") == record_id:
                matched_citation = cit
                break
        if matched_citation is not None:
            break

    if matched_citation is None:
        raise NotFoundError("Cited record was not found in this conversation.")

    from backend.app.ai.retrieval.keyword_search import _is_source_retrieval_allowed

    src_id = matched_citation.get("source_id") or (
        record_id if matched_citation.get("record_type") == "source" else None
    )
    source_obj: SourceRecordModel | None = None
    chunk_obj: SourceChunk | None = None

    rec_type = matched_citation.get("record_type")
    if allowed_record_types is not None and rec_type not in allowed_record_types:
        raise ForbiddenError("Cited resource type is outside your handover access scope.")
    if (
        allowed_handover_version_ids is not None
        and rec_type == "handover"
        and record_id not in allowed_handover_version_ids
    ):
        raise ForbiddenError("Cited handover version is outside your handover access scope.")

    if rec_type == "knowledge_fact":
        live_fact = db.scalar(
            select(KnowledgeFact).where(
                KnowledgeFact.organization_id == organization_id,
                KnowledgeFact.project_id == project_id,
                KnowledgeFact.id == record_id,
            )
        )
        if live_fact is None or live_fact.validation_status == "rejected":
            raise ForbiddenError("Cited knowledge record is rejected or no longer available.")

    github_provenance_extra: dict | None = None
    if rec_type in {"github_commit", "github_pull_request", "github_changed_file"}:
        from backend.app.models.github import (
            ProjectRepository,
            RepositoryChangedFile,
            RepositoryCommit,
            RepositoryPullRequest,
        )

        gh_obj = None
        if rec_type == "github_commit":
            gh_obj = db.scalar(
                select(RepositoryCommit).where(
                    RepositoryCommit.organization_id == organization_id,
                    RepositoryCommit.project_id == project_id,
                    RepositoryCommit.id == record_id,
                )
            )
            if gh_obj is not None:
                github_provenance_extra = {
                    "source_title": f"Commit {gh_obj.sha[:7]}: {gh_obj.title}",
                    "source_content": f"{gh_obj.message}\nURL: {gh_obj.html_url}",
                    "sha": gh_obj.sha,
                    "html_url": gh_obj.html_url,
                }
        elif rec_type == "github_pull_request":
            gh_obj = db.scalar(
                select(RepositoryPullRequest).where(
                    RepositoryPullRequest.organization_id == organization_id,
                    RepositoryPullRequest.project_id == project_id,
                    RepositoryPullRequest.id == record_id,
                )
            )
            if gh_obj is not None:
                github_provenance_extra = {
                    "source_title": f"PR #{gh_obj.pr_number}: {gh_obj.title}",
                    "source_content": f"State: {gh_obj.state}\n{gh_obj.description}",
                    "pr_number": gh_obj.pr_number,
                    "html_url": gh_obj.html_url,
                }
        elif rec_type == "github_changed_file":
            gh_obj = db.scalar(
                select(RepositoryChangedFile).where(
                    RepositoryChangedFile.organization_id == organization_id,
                    RepositoryChangedFile.project_id == project_id,
                    RepositoryChangedFile.id == record_id,
                )
            )
            if gh_obj is not None:
                github_provenance_extra = {
                    "source_title": f"Changed File: {gh_obj.file_path}",
                    "source_content": gh_obj.diff_excerpt or matched_citation.get("excerpt"),
                    "file_path": gh_obj.file_path,
                }

        if gh_obj is None:
            raise ForbiddenError("Cited GitHub contribution record is no longer available.")
        repo_check = db.scalar(
            select(ProjectRepository).where(
                ProjectRepository.organization_id == organization_id,
                ProjectRepository.project_id == project_id,
                ProjectRepository.id == gh_obj.project_repository_id,
                ProjectRepository.archived_at.is_(None),
            )
        )
        if repo_check is None or repo_check.connection_status == "disconnected":
            raise ForbiddenError("Cited repository has been disconnected or archived.")

    if src_id:
        source_obj = db.scalar(
            select(SourceRecordModel).where(
                SourceRecordModel.organization_id == organization_id,
                SourceRecordModel.project_id == project_id,
                SourceRecordModel.id == src_id,
            )
        )
        if source_obj is None:
            raise ForbiddenError("Cited source record is no longer available.")
        doc = None
        ver = None
        if source_obj.external_ref:
            doc = db.scalar(
                select(Document).where(
                    Document.organization_id == organization_id,
                    Document.project_id == project_id,
                    Document.id == source_obj.external_ref,
                )
            )
            if doc is not None:
                ver = db.scalar(
                    select(DocumentVersion).where(
                        DocumentVersion.organization_id == organization_id,
                        DocumentVersion.project_id == project_id,
                        DocumentVersion.document_id == doc.id,
                        DocumentVersion.version_number == doc.current_version,
                    )
                )
        if not _is_source_retrieval_allowed(source_obj, doc, ver):
            raise ForbiddenError(
                "Cited source is no longer available because its document was deleted, quarantined, or modified."
            )

    chunk_id = matched_citation.get("chunk_id")
    if chunk_id:
        chunk_obj = db.scalar(
            select(SourceChunk).where(
                SourceChunk.organization_id == organization_id,
                SourceChunk.project_id == project_id,
                SourceChunk.id == chunk_id,
            )
        )

    payload_out = {
        **matched_citation,
        "source_title": source_obj.title if source_obj else matched_citation.get("title"),
        "source_content": (source_obj.content[:2000] if source_obj else matched_citation.get("excerpt")),
        "chunk_content": chunk_obj.content if chunk_obj else None,
        "page_number": chunk_obj.page_number if chunk_obj else None,
        "section_title": chunk_obj.section_title if chunk_obj else None,
        "row_range": chunk_obj.row_range if chunk_obj else None,
        "start_char": chunk_obj.start_char if chunk_obj else None,
        "end_char": chunk_obj.end_char if chunk_obj else None,
    }
    if github_provenance_extra:
        payload_out.update(github_provenance_extra)
    return payload_out


@router.get("/assistant/conversations/{conversation_id}/citations/{record_id}")
def get_assistant_citation_detail(
    organization_id: str,
    project_id: str,
    conversation_id: str,
    record_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Resolve and re-authorize live source/chunk provenance for an assistant citation."""
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_STANDARD_ROLES
    )
    activate_tenant_context(db, organization_id)
    return _resolve_conversation_citation_detail(
        db,
        organization_id=organization_id,
        project_id=project_id,
        conversation_id=conversation_id,
        record_id=record_id,
        current_user_id=current_user.id,
    )


@router.get("/assistant/diagnostics")
def get_assistant_retrieval_diagnostics(
    organization_id: str,
    project_id: str,
    q: str = Query(..., min_length=1, max_length=2000),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict:
    """Dev/test-only retrieval planner and evidence-pack diagnostics endpoint."""
    if settings.inherit_env not in {"development", "test"}:
        raise ForbiddenError("Assistant retrieval diagnostics are restricted to development/test environments.")
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_WRITE_ROLES
    )
    activate_tenant_context(db, organization_id)

    from backend.app.ai.assistant.evidence_pack import build_evidence_pack
    from backend.app.ai.assistant.orchestrator import _build_diagnostics
    from backend.app.ai.assistant.planner import build_retrieval_plan

    plan = build_retrieval_plan(q)
    pack = build_evidence_pack(
        db=db,
        organization_id=organization_id,
        project_id=project_id,
        user_id=current_user.id,
        query=q,
        plan=plan,
    )
    diag = _build_diagnostics(pack)
    return {
        "diagnostics": diag.model_dump(),
        "selected_items": [
            {
                "evidence_id": it.evidence_id,
                "record_type": it.record_type,
                "record_id": it.record_id,
                "title": it.title,
                "bucket": it.bucket,
                "location_label": it.location_label,
                "validation_status": it.validation_status,
                "superseded": it.superseded,
                "selection_reason": it.selection_reason,
            }
            for it in pack.items
        ],
    }


@router.post("/assistant/messages/{message_id}/share")
def share_assistant_message_to_project(
    organization_id: str,
    project_id: str,
    message_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_WRITE_ROLES
    )
    activate_tenant_context(db, organization_id)

    msg = get_scoped_or_404(db, Message, message_id, organization_id, project_id, "Message not found.")
    convo = get_scoped_or_404(
        db, Conversation, msg.conversation_id, organization_id, project_id, "Conversation not found."
    )
    if convo.owner_user_id != current_user.id:
        raise ForbiddenError("Only the conversation owner may share a private AI message.")
    if getattr(convo, "mode", "project_intelligence") == "general":
        raise ValidationDomainError(
            "General AI messages cannot be shared to the verified project continuity ledger."
        )

    msg.shared_to_project = True
    src = SourceRecordModel(
        organization_id=organization_id,
        project_id=project_id,
        source_type="discussion",
        title=f"Shared Assistant Insight ({convo.title[:60]})",
        content=msg.content,
        version="1.0",
        origin="ai_generated_interpretation",
        external_ref=msg.id,
    )
    db.add(src)
    db.flush()
    return {"shared": True, "source_id": src.id}


def _serialize_member_card(card) -> dict:
    payload = json.loads(card.card_payload_json or "{}") if card.card_payload_json else {}
    return {
        "id": card.id,
        "user_id": card.user_id,
        "display_name": payload.get("display_name", card.user_id),
        "project_role": payload.get("project_role", "member"),
        "responsibilities": json.loads(card.responsibilities_json or "[]"),
        "owned_components": json.loads(card.owned_components_json or "[]"),
        "owned_component_details": payload.get("owned_component_details", []),
        "open_work": json.loads(card.open_work_json or "[]"),
        "completed_work": payload.get("completed_work", []),
        "created_tasks": payload.get("created_tasks", []),
        "dependencies": payload.get("dependencies", []),
        "decisions": payload.get("decisions", []),
        "open_questions": payload.get("open_questions", []),
        "documents": payload.get("documents", []),
        "shared_conversations": payload.get("shared_conversations", []),
        "github_contributions": payload.get("github_contributions", {"commits": [], "pull_requests": [], "code_relationships": []}),
        "approved_handovers": payload.get("approved_handovers", []),
        "substantive_claims": payload.get("substantive_claims", []),
        "knowledge_coverage": payload.get("knowledge_coverage", {}),
        "supporting_source_ids": json.loads(card.supporting_source_ids_json or "[]"),
        "privacy_guarantee": payload.get("privacy_guarantee", "Private AI conversations excluded."),
        "dispute_notes": card.dispute_notes,
        "last_refreshed_at": card.last_refreshed_at,
        "note": "Evidence-backed responsibility summary; not a performance evaluation.",
    }


@router.get("/member-cards/{target_user_id}")
def get_member_knowledge_card(
    organization_id: str,
    project_id: str,
    target_user_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_STANDARD_ROLES
    )
    activate_tenant_context(db, organization_id)

    target_member = db.scalar(
        select(ProjectMember).where(
            ProjectMember.organization_id == organization_id,
            ProjectMember.project_id == project_id,
            ProjectMember.user_id == target_user_id,
        )
    )
    if target_member is None:
        raise NotFoundError("Member not found in project.")

    card = build_or_refresh_member_card(db, organization_id, project_id, target_user_id)
    return _serialize_member_card(card)


@router.post("/member-cards/{target_user_id}/dispute")
def dispute_member_knowledge_card(
    organization_id: str,
    project_id: str,
    target_user_id: str,
    payload: MemberCardDisputeRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_WRITE_ROLES
    )
    activate_tenant_context(db, organization_id)
    target_member = db.scalar(
        select(ProjectMember).where(
            ProjectMember.organization_id == organization_id,
            ProjectMember.project_id == project_id,
            ProjectMember.user_id == target_user_id,
        )
    )
    if target_member is None:
        raise NotFoundError("Member not found in project.")
    card = flag_member_card_dispute(
        db, organization_id, project_id, target_user_id, current_user.id, payload.dispute_notes
    )
    return _serialize_member_card(card)


def _serialize_handover_summary(h: Handover) -> dict:
    return {
        "id": h.id,
        "title": h.title,
        "departing_user_id": h.departing_user_id,
        "created_by_user_id": h.created_by_user_id,
        "handover_reason": h.handover_reason,
        "expected_transition_date": h.expected_transition_date,
        "incoming_user_id": h.incoming_user_id,
        "reviewer_user_id": h.reviewer_user_id,
        "relevant_responsibilities": json.loads(h.relevant_responsibilities_json or "[]"),
        "initiator_notes": h.initiator_notes,
        "status": h.status,
        "current_version_number": h.current_version_number,
        "created_at": h.created_at,
    }


def _serialize_handover_version(db: Session, v: HandoverVersion) -> dict:
    items = db.scalars(
        select(HandoverItem).where(HandoverItem.handover_version_id == v.id)
    ).all()
    approvals = db.scalars(
        select(HandoverApproval).where(HandoverApproval.handover_version_id == v.id)
    ).all()
    return {
        "id": v.id,
        "version_number": v.version_number,
        "status": v.status,
        "is_immutable": v.is_immutable,
        "change_summary": v.change_summary,
        "review_notes": v.review_notes,
        "reviewed_by_user_id": v.reviewed_by_user_id,
        "submitted_for_review_at": v.submitted_for_review_at,
        "approved_without_departing_member": any(
            ap.approval_type == "approved_without_departing_member" for ap in approvals
        ),
        "content": json.loads(v.content_json),
        "sources": json.loads(v.sources_json or "[]"),
        "onboarding_plan": json.loads(v.onboarding_plan_json or "{}"),
        "items": [
            {
                "id": it.id,
                "task_id": it.task_id,
                "task_status_snapshot": it.task_status_snapshot,
                "disposition": it.disposition,
                "rationale": it.rationale,
                "proposed_owner_user_id": it.proposed_owner_user_id,
                "ownership_confirmed": it.ownership_confirmed,
                "ownership_transferred_at": it.ownership_transferred_at,
                "required_next_action": it.required_next_action,
                "supporting_source_ids": json.loads(it.supporting_source_ids_json or "[]"),
            }
            for it in items
        ],
        "approvals": [
            {
                "id": ap.id,
                "approval_type": ap.approval_type,
                "approver_user_id": ap.approver_user_id,
                "reason": ap.reason,
                "created_at": ap.created_at,
            }
            for ap in approvals
        ],
    }


@router.post("/handovers", status_code=201)
def create_handover(
    organization_id: str,
    project_id: str,
    payload: HandoverCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_WRITE_ROLES
    )
    activate_tenant_context(db, organization_id)

    handover, version = create_handover_with_initial_version(
        db=db,
        organization_id=organization_id,
        project_id=project_id,
        departing_user_id=payload.departing_user_id,
        created_by_user_id=current_user.id,
        title=payload.title.strip(),
        handover_reason=payload.handover_reason,
        expected_transition_date=payload.expected_transition_date,
        incoming_user_id=payload.incoming_user_id,
        reviewer_user_id=payload.reviewer_user_id,
        relevant_responsibilities=payload.relevant_responsibilities,
        initiator_notes=payload.initiator_notes,
        defer_generation=payload.defer_generation,
    )
    job_id: str | None = None
    if payload.defer_generation:
        from worker.runner import enqueue_tenant_job

        job = enqueue_tenant_job(
            db,
            organization_id,
            "generate_handover_pack",
            {"handover_id": handover.id, "actor_user_id": current_user.id},
            project_id=project_id,
            idempotency_key=f"ho_pack:{handover.id}:v1",
        )
        job_id = job.id
    return {
        **_serialize_handover_summary(handover),
        "initial_version_id": version.id,
        "generation_job_id": job_id,
    }


@router.get("/handovers")
def list_handovers(
    organization_id: str,
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    member = require_project_member(db, organization_id, project_id, current_user)
    activate_tenant_context(db, organization_id)

    check_and_notify_expiring_grants(db, organization_id, project_id)
    handovers = db.scalars(
        select(Handover)
        .where(Handover.organization_id == organization_id, Handover.project_id == project_id)
        .order_by(Handover.created_at.desc())
    ).all()

    if member.role == "incoming_member":
        allowed_handovers: list[Handover] = []
        for h in handovers:
            if h.status != "published":
                continue
            pub_ver = db.scalar(
                select(HandoverVersion)
                .where(
                    HandoverVersion.organization_id == organization_id,
                    HandoverVersion.project_id == project_id,
                    HandoverVersion.handover_id == h.id,
                    HandoverVersion.status == "published",
                )
                .order_by(HandoverVersion.version_number.desc())
            )
            if pub_ver is not None and has_active_handover_grant(
                db, organization_id, project_id, h.id, pub_ver.id, current_user.id
            ):
                allowed_handovers.append(h)
        handovers = allowed_handovers

    return [_serialize_handover_summary(h) for h in handovers]


@router.get("/handovers/{handover_id}/versions")
def get_handover_versions(
    organization_id: str,
    project_id: str,
    handover_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    member = require_project_member(db, organization_id, project_id, current_user)
    activate_tenant_context(db, organization_id)
    handover, published_version, _ = assert_handover_scoped_access(
        db, organization_id, project_id, handover_id, member
    )

    stmt = (
        select(HandoverVersion)
        .where(
            HandoverVersion.organization_id == organization_id,
            HandoverVersion.project_id == project_id,
            HandoverVersion.handover_id == handover.id,
        )
        .order_by(HandoverVersion.version_number.desc())
    )
    if member.role == "incoming_member" and published_version is not None:
        stmt = stmt.where(HandoverVersion.id == published_version.id)

    versions = db.scalars(stmt).all()
    return [_serialize_handover_version(db, v) for v in versions]


@router.post("/handovers/{handover_id}/regenerate")
def regenerate_handover_endpoint(
    organization_id: str,
    project_id: str,
    handover_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_WRITE_ROLES
    )
    activate_tenant_context(db, organization_id)
    version = regenerate_handover_pack(
        db=db,
        organization_id=organization_id,
        project_id=project_id,
        handover_id=handover_id,
        actor_user_id=current_user.id,
    )
    return _serialize_handover_version(db, version)


@router.post("/handovers/{handover_id}/versions", status_code=201)
def create_handover_version(
    organization_id: str,
    project_id: str,
    handover_id: str,
    payload: HandoverVersionCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_WRITE_ROLES
    )
    activate_tenant_context(db, organization_id)

    version = create_new_handover_version(
        db=db,
        organization_id=organization_id,
        project_id=project_id,
        handover_id=handover_id,
        actor_user_id=current_user.id,
        change_summary=payload.change_summary,
        notes=payload.notes,
        dispositions=payload.dispositions,
        flagged_claims=payload.flagged_claims,
        clarifications=payload.clarifications,
    )
    return {
        "id": version.id,
        "version_number": version.version_number,
        "status": version.status,
        "is_immutable": version.is_immutable,
    }


@router.post("/handovers/{handover_id}/submit-review")
def submit_handover_review_endpoint(
    organization_id: str,
    project_id: str,
    handover_id: str,
    payload: HandoverReviewActionRequest = HandoverReviewActionRequest(),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_WRITE_ROLES
    )
    activate_tenant_context(db, organization_id)
    handover = get_scoped_or_404(
        db, Handover, handover_id, organization_id, project_id, "Handover not found."
    )
    latest_ver = db.scalar(
        select(HandoverVersion).where(
            HandoverVersion.organization_id == organization_id,
            HandoverVersion.project_id == project_id,
            HandoverVersion.handover_id == handover.id,
            HandoverVersion.version_number == handover.current_version_number,
        )
    )
    if latest_ver is None:
        raise NotFoundError("Current handover version not found.")
    updated = submit_handover_for_review(
        db, organization_id, project_id, handover.id, latest_ver.id, current_user.id, payload.review_notes
    )
    return {"id": updated.id, "version_number": updated.version_number, "status": updated.status}


@router.post("/handovers/{handover_id}/request-changes")
def request_handover_changes_endpoint(
    organization_id: str,
    project_id: str,
    handover_id: str,
    payload: HandoverReviewActionRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    member = require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_WRITE_ROLES
    )
    activate_tenant_context(db, organization_id)
    handover = get_scoped_or_404(
        db, Handover, handover_id, organization_id, project_id, "Handover not found."
    )
    latest_ver = db.scalar(
        select(HandoverVersion).where(
            HandoverVersion.organization_id == organization_id,
            HandoverVersion.project_id == project_id,
            HandoverVersion.handover_id == handover.id,
            HandoverVersion.version_number == handover.current_version_number,
        )
    )
    if latest_ver is None:
        raise NotFoundError("Current handover version not found.")
    updated = request_handover_changes(
        db, organization_id, project_id, handover.id, latest_ver.id, member, payload.review_notes
    )
    return {
        "id": updated.id,
        "version_number": updated.version_number,
        "status": updated.status,
        "review_notes": updated.review_notes,
    }


@router.post("/handovers/{handover_id}/approve", status_code=201)
def approve_handover(
    organization_id: str,
    project_id: str,
    handover_id: str,
    payload: HandoverApprovalCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    member = require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_WRITE_ROLES
    )
    activate_tenant_context(db, organization_id)

    approval = approve_handover_version(
        db=db,
        organization_id=organization_id,
        project_id=project_id,
        handover_id=handover_id,
        handover_version_id=payload.handover_version_id,
        approver=member,
        approval_type=payload.approval_type,
        reason=payload.reason,
    )
    return {
        "id": approval.id,
        "handover_version_id": approval.handover_version_id,
        "approval_type": approval.approval_type,
        "reason": approval.reason,
    }


@router.post("/handovers/{handover_id}/transfer-ownership")
def transfer_handover_task_ownership(
    organization_id: str,
    project_id: str,
    handover_id: str,
    payload: HandoverTransferOwnershipRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_ADMIN_ROLES
    )
    activate_tenant_context(db, organization_id)
    results = transfer_task_ownership_for_handover(
        db=db,
        organization_id=organization_id,
        project_id=project_id,
        handover_id=handover_id,
        handover_version_id=payload.handover_version_id,
        actor_user_id=current_user.id,
        transfers=payload.transfers,
        confirm_reassignment=payload.confirm_reassignment,
    )
    return {"transferred": results, "count": len(results)}


@router.post("/handovers/{handover_id}/publish-grant", status_code=201)
def publish_handover_and_grant_access(
    organization_id: str,
    project_id: str,
    handover_id: str,
    payload: HandoverGrantCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_ADMIN_ROLES
    )
    activate_tenant_context(db, organization_id)

    grant = publish_and_grant_handover(
        db=db,
        organization_id=organization_id,
        project_id=project_id,
        handover_id=handover_id,
        handover_version_id=payload.handover_version_id,
        granter_user_id=current_user.id,
        grantee_user_id=payload.grantee_user_id,
        expires_in_days=payload.expires_in_days,
        scope=payload.scope,
    )
    return {
        "grant_id": grant.id,
        "handover_version_id": grant.handover_version_id,
        "grantee_user_id": grant.grantee_user_id,
        "expires_at": grant.expires_at,
        "scope": json.loads(grant.scope_json or "{}"),
    }


@router.get("/handovers/{handover_id}/grants")
def list_handover_grants(
    organization_id: str,
    project_id: str,
    handover_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_ADMIN_ROLES
    )
    activate_tenant_context(db, organization_id)
    get_scoped_or_404(db, Handover, handover_id, organization_id, project_id, "Handover not found.")
    rows = db.execute(
        select(HandoverAccessGrant, User)
        .join(User, User.id == HandoverAccessGrant.grantee_user_id)
        .where(
            HandoverAccessGrant.organization_id == organization_id,
            HandoverAccessGrant.project_id == project_id,
            HandoverAccessGrant.handover_id == handover_id,
        )
        .order_by(HandoverAccessGrant.created_at.desc())
    ).all()
    return [
        {
            "id": g.id,
            "handover_version_id": g.handover_version_id,
            "grantee_user_id": g.grantee_user_id,
            "grantee_email": u.email,
            "grantee_display_name": u.display_name,
            "expires_at": g.expires_at,
            "revoked_at": g.revoked_at,
            "scope": json.loads(g.scope_json or "{}"),
            "created_at": g.created_at,
        }
        for g, u in rows
    ]


@router.post("/handovers/{handover_id}/grants/{grant_id}/revoke")
def revoke_handover_grant(
    organization_id: str,
    project_id: str,
    handover_id: str,
    grant_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_ADMIN_ROLES
    )
    activate_tenant_context(db, organization_id)

    grant = get_scoped_or_404(
        db, HandoverAccessGrant, grant_id, organization_id, project_id, "Access grant not found."
    )
    if grant.handover_id != handover_id:
        raise NotFoundError("Access grant not found for this handover.")
    grant.revoked_at = utc_now()
    record_audit_log(
        db,
        organization_id,
        current_user.id,
        "handover.access_revoked",
        "handover_access_grant",
        grant.id,
        project_id=project_id,
    )
    return {"revoked": True, "grant_id": grant.id}


@router.get("/handovers/{handover_id}/onboarding")
def get_incoming_onboarding_view(
    organization_id: str,
    project_id: str,
    handover_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Scoped onboarding view strictly enforcing approved/published handover access."""
    member = require_project_member(db, organization_id, project_id, current_user)
    activate_tenant_context(db, organization_id)
    handover, published_version, grant = assert_handover_scoped_access(
        db, organization_id, project_id, handover_id, member
    )
    if published_version is None:
        raise ForbiddenError("No published handover version is available for onboarding.")

    items = list(
        db.scalars(
            select(HandoverItem).where(HandoverItem.handover_version_id == published_version.id)
        ).all()
    )
    acks = db.scalars(
        select(HandoverAcknowledgement).where(
            HandoverAcknowledgement.handover_version_id == published_version.id,
            HandoverAcknowledgement.user_id == current_user.id,
        )
    ).all()
    approvals = db.scalars(
        select(HandoverApproval).where(HandoverApproval.handover_version_id == published_version.id)
    ).all()
    grant_scope = json.loads(grant.scope_json or "{}") if grant else {}
    content = json.loads(published_version.content_json)
    if grant_scope:
        if not grant_scope.get("tasks", True):
            content.pop("current_tasks", None)
        if not grant_scope.get("decisions", True):
            content.pop("decisions", None)
        if not grant_scope.get("documents", True) and isinstance(content.get("sections"), dict):
            content["sections"].pop("10_relevant_documents_and_resources", None)
        if not grant_scope.get("github", True) and isinstance(content.get("sections"), dict):
            content["sections"].pop("9_technical_architecture_and_code_areas", None)

    plan = build_onboarding_plan(
        db,
        organization_id,
        project_id,
        handover,
        published_version,
        items,
        current_user.id,
        member.role,
    )
    approved_without_dep = next(
        (ap for ap in approvals if ap.approval_type == "approved_without_departing_member"),
        None,
    )
    return {
        "handover_id": handover.id,
        "title": handover.title,
        "version_id": published_version.id,
        "version_number": published_version.version_number,
        "content": content,
        "task_dispositions": [
            {
                "task_id": it.task_id,
                "task_status_snapshot": it.task_status_snapshot,
                "disposition": it.disposition,
                "rationale": it.rationale,
                "proposed_owner_user_id": it.proposed_owner_user_id,
                "ownership_confirmed": it.ownership_confirmed,
                "required_next_action": it.required_next_action,
            }
            for it in items
        ],
        "starter_plan": [
            {"day": "Day 1", "focus": "Review project context, architecture decisions, and open questions."},
            {"day": "Day 2", "focus": "Review task dispositions, blockers, and owned Code Map components."},
            {"day": "Week 1", "focus": "Clarify missing knowledge items and acknowledge continuity scope."},
        ],
        "day_1_plan": plan["day_1_plan"],
        "week_1_plan": plan["week_1_plan"],
        "onboarding_adjustments": json.loads(handover.onboarding_adjustments_json or "{}"),
        "access_grant": {
            "grant_id": grant.id if grant else None,
            "expires_at": grant.expires_at if grant else None,
            "scope": grant_scope,
            "is_temporary": grant is not None,
        },
        "approved_without_departing_member": approved_without_dep is not None,
        "approval_disclosure": (
            f"Approved without departing member participation: {approved_without_dep.reason}"
            if approved_without_dep is not None
            else None
        ),
        "acknowledged": len(acks) > 0,
    }


@router.patch("/handovers/{handover_id}/onboarding")
def adjust_onboarding_plan(
    organization_id: str,
    project_id: str,
    handover_id: str,
    payload: OnboardingPlanUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Allow authorized project admins to customize Day 1/Week 1 focus without mutating immutable versions."""
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_ADMIN_ROLES
    )
    activate_tenant_context(db, organization_id)
    handover = get_scoped_or_404(
        db, Handover, handover_id, organization_id, project_id, "Handover not found."
    )
    adjustments = {
        "day_1_focus": [s.strip() for s in payload.day_1_focus if s.strip()],
        "week_1_focus": [s.strip() for s in payload.week_1_focus if s.strip()],
        "checkpoints": [s.strip() for s in payload.checkpoints if s.strip()],
        "notes": payload.notes.strip(),
        "updated_by_user_id": current_user.id,
    }
    handover.onboarding_adjustments_json = json.dumps(adjustments)
    record_audit_log(
        db,
        organization_id,
        current_user.id,
        "handover.onboarding_adjusted",
        "handover",
        handover.id,
        project_id=project_id,
    )
    db.flush()
    return {"handover_id": handover.id, "onboarding_adjustments": adjustments}


def _scope_to_allowed_record_types(scope: dict[str, bool] | None) -> set[str] | None:
    if not scope:
        return None
    allowed = {"project_metadata", "handover", "open_question", "knowledge_fact", "conversation"}
    if scope.get("tasks", True):
        allowed.add("task")
    if scope.get("decisions", True):
        allowed.add("decision")
    if scope.get("documents", True):
        allowed.update({"source", "document_chunk"})
    if scope.get("github", True):
        allowed.update(
            {
                "github_commit",
                "github_pull_request",
                "github_changed_file",
                "contribution_link",
                "github_risk_signal",
                "code_component",
            }
        )
    return allowed


@router.post("/handovers/{handover_id}/ask", status_code=201)
async def ask_handover_scoped_question(
    organization_id: str,
    project_id: str,
    handover_id: str,
    payload: HandoverAskRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict:
    """Answer an incoming-member continuity question strictly from authorized handover/project evidence."""
    member = require_project_member(db, organization_id, project_id, current_user)
    activate_tenant_context(db, organization_id)
    handover, published_version, grant = assert_handover_scoped_access(
        db, organization_id, project_id, handover_id, member
    )
    if member.role == "incoming_member":
        grant_scope = json.loads(grant.scope_json or "{}") if grant else {}
        if not grant_scope.get("assistant_qna", True):
            raise ForbiddenError("Handover Q&A is outside this temporary access grant scope.")
        allowed_types = _scope_to_allowed_record_types(grant_scope)
        allowed_hv_ids = {published_version.id} if published_version else set()
    else:
        allowed_types = None
        allowed_hv_ids = None

    from backend.app.ai.assistant.orchestrator import (
        assistant_idempotency_guard,
        orchestrate_project_assistant,
    )

    provider = build_ai_provider(settings)
    async with assistant_idempotency_guard(
        organization_id, project_id, current_user.id, payload.idempotency_key
    ) as clean_idem:
        turn = await orchestrate_project_assistant(
            db=db,
            provider=provider,
            organization_id=organization_id,
            project_id=project_id,
            user_id=current_user.id,
            question=payload.question,
            conversation_id=payload.conversation_id,
            idempotency_key=clean_idem,
            allowed_record_types=allowed_types,
            allowed_handover_version_ids=allowed_hv_ids,
        )
        if clean_idem:
            db.commit()

    return {
        "handover_id": handover.id,
        "conversation_id": turn.conversation.id,
        "visibility": turn.conversation.visibility,
        "message_id": turn.assistant_message.id,
        "answer": turn.assistant_message.content,
        "uncertainty_note": turn.assistant_message.uncertainty_note,
        "uncertainty_classification": turn.uncertainty_classification.value,
        "uncertainty_label": turn.uncertainty_label,
        "abstained": turn.abstained,
        "abstention_reason": turn.abstention_reason,
        "claims": [c.model_dump() for c in turn.claims],
        "follow_up_questions": turn.follow_up_questions,
        "citations": json.loads(turn.assistant_message.citations_json or "[]"),
        "evidence_count": len(turn.citations) if turn.citations else len(turn.hits),
        "provider": turn.provider,
        "model": turn.model,
        "prompt_version": turn.prompt_version,
        "idempotent_replay": turn.idempotent_replay,
        "speaker_disclosure": (
            "AI assistant grounded strictly in authorized handover and project records; "
            "this is not a live response from the departing member."
        ),
        "escalation_question_suggestion": (
            payload.question.strip()[:450] if turn.abstained else None
        ),
    }


@router.get("/handovers/{handover_id}/conversations/{conversation_id}/citations/{record_id}")
def get_handover_citation_detail(
    organization_id: str,
    project_id: str,
    handover_id: str,
    conversation_id: str,
    record_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Resolve and re-authorize live citation provenance within an active handover scope."""
    member = require_project_member(db, organization_id, project_id, current_user)
    activate_tenant_context(db, organization_id)
    _, published_version, grant = assert_handover_scoped_access(
        db, organization_id, project_id, handover_id, member
    )
    allowed_types = (
        _scope_to_allowed_record_types(json.loads(grant.scope_json or "{}"))
        if member.role == "incoming_member" and grant
        else None
    )
    allowed_hv_ids = (
        {published_version.id} if member.role == "incoming_member" and published_version else None
    )
    return _resolve_conversation_citation_detail(
        db,
        organization_id=organization_id,
        project_id=project_id,
        conversation_id=conversation_id,
        record_id=record_id,
        current_user_id=current_user.id,
        allowed_handover_version_ids=allowed_hv_ids,
        allowed_record_types=allowed_types,
    )


@router.post("/handovers/{handover_id}/questions", status_code=201)
def escalate_handover_open_question(
    organization_id: str,
    project_id: str,
    handover_id: str,
    payload: QuestionCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Allow an authorized incoming member or reviewer to log an unanswered handover question for the team."""
    member = require_project_member(db, organization_id, project_id, current_user)
    activate_tenant_context(db, organization_id)
    handover, _, _ = assert_handover_scoped_access(
        db, organization_id, project_id, handover_id, member
    )
    q = OpenQuestion(
        organization_id=organization_id,
        project_id=project_id,
        question=payload.question.strip(),
        description=(
            f"{payload.description.strip()}\nEscalated from handover '{handover.title}'."
            if payload.description.strip()
            else f"Escalated from handover '{handover.title}'."
        ),
        priority=payload.priority,
        status="open",
        supporting_source_ids_json=json.dumps([handover.id]),
    )
    db.add(q)
    db.flush()
    record_audit_log(
        db,
        organization_id,
        current_user.id,
        "handover.open_question_escalated",
        "open_question",
        q.id,
        project_id=project_id,
        metadata={"handover_id": handover.id},
    )
    return {"id": q.id, "question": q.question, "status": q.status, "priority": q.priority}


@router.post("/handovers/{handover_id}/acknowledge", status_code=201)
def acknowledge_handover(
    organization_id: str,
    project_id: str,
    handover_id: str,
    payload: HandoverAcknowledgeCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    member = require_project_member(db, organization_id, project_id, current_user)
    activate_tenant_context(db, organization_id)

    version = get_scoped_or_404(
        db,
        HandoverVersion,
        payload.handover_version_id,
        organization_id,
        project_id,
        "Handover version not found.",
    )
    if version.handover_id != handover_id:
        raise ValidationDomainError("Version does not belong to the specified handover.")
    if version.status != "published":
        raise ForbiddenError("Only a published handover version can be acknowledged.")

    if member.role == "incoming_member":
        grant = has_active_handover_grant(
            db, organization_id, project_id, handover_id, version.id, current_user.id
        )
        if grant is None:
            raise ForbiddenError("Active handover access grant required to acknowledge.")

    ack = acknowledge_handover_version(
        db,
        organization_id,
        project_id,
        handover_id,
        version.id,
        current_user.id,
        payload.notes,
    )
    return {"id": ack.id, "acknowledged": True, "handover_version_id": version.id}


@router.get("/risks")
def get_project_risks_endpoint(
    organization_id: str,
    project_id: str,
    category: str | None = Query(
        default=None,
        pattern="^(documentation|ownership|knowledge_coverage|freshness|consistency)$",
    ),
    severity: str | None = Query(default=None, pattern="^(critical|high|medium|low)$"),
    status: str | None = Query(default=None, pattern="^(open|resolved)$"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    require_project_member(
        db,
        organization_id,
        project_id,
        current_user,
        allowed_roles=PROJECT_STANDARD_ROLES,
    )
    activate_tenant_context(db, organization_id)
    return list_project_risks(
        db,
        organization_id=organization_id,
        project_id=project_id,
        category=category,
        severity=severity,
        status=status,
        limit=limit,
        offset=offset,
    )


@router.post("/risks/evaluate")
def evaluate_project_risks_endpoint(
    organization_id: str,
    project_id: str,
    payload: RiskEvaluateRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    require_project_member(
        db,
        organization_id,
        project_id,
        current_user,
        allowed_roles=PROJECT_WRITE_ROLES,
    )
    activate_tenant_context(db, organization_id)
    defaults = RiskEngineConfig()
    cfg = RiskEngineConfig(
        stale_decision_days=payload.stale_decision_days if payload and payload.stale_decision_days is not None else defaults.stale_decision_days,
        stale_document_days=payload.stale_document_days if payload and payload.stale_document_days is not None else defaults.stale_document_days,
        stale_fact_days=payload.stale_fact_days if payload and payload.stale_fact_days is not None else defaults.stale_fact_days,
        large_change_line_threshold=(
            payload.large_change_line_threshold
            if payload and payload.large_change_line_threshold is not None
            else defaults.large_change_line_threshold
        ),
    )
    result = evaluate_project_risks(
        db,
        organization_id=organization_id,
        project_id=project_id,
        config=cfg,
    )
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_user_id=current_user.id,
        action="project_risks.evaluate",
        resource_type="project",
        resource_id=project_id,
        project_id=project_id,
        metadata={
            "created_count": result["created_count"],
            "updated_count": result["updated_count"],
            "resolved_count": result["resolved_count"],
            "open_count": result["open_count"],
        },
    )
    return result


@router.get("/dependencies")
def get_project_dependencies_endpoint(
    organization_id: str,
    project_id: str,
    classification: str | None = Query(default=None, pattern="^(explicit|inferred|unknown)$"),
    member_id: str | None = Query(default=None, max_length=36),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    require_project_member(
        db,
        organization_id,
        project_id,
        current_user,
        allowed_roles=PROJECT_STANDARD_ROLES,
    )
    activate_tenant_context(db, organization_id)
    return compute_project_dependencies(
        db,
        organization_id=organization_id,
        project_id=project_id,
        classification=classification,
        member_id=member_id,
        limit=limit,
        offset=offset,
    )


@router.get("/health")
def get_project_health_endpoint(
    organization_id: str,
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    require_project_member(
        db,
        organization_id,
        project_id,
        current_user,
        allowed_roles=PROJECT_STANDARD_ROLES,
    )
    activate_tenant_context(db, organization_id)
    return assess_project_health(
        db,
        organization_id=organization_id,
        project_id=project_id,
    )


@router.get("/recommendations")
def get_project_recommendations_endpoint(
    organization_id: str,
    project_id: str,
    status: str | None = Query(
        default=None,
        pattern="^(open|accepted|dismissed|completed|expired|superseded)$",
    ),
    priority: str | None = Query(default=None, pattern="^(critical|high|medium|low)$"),
    category: str | None = Query(
        default=None,
        pattern="^(documentation|ownership|knowledge_coverage|freshness|consistency|handover)$",
    ),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    require_project_member(
        db,
        organization_id,
        project_id,
        current_user,
        allowed_roles=PROJECT_STANDARD_ROLES,
    )
    activate_tenant_context(db, organization_id)
    return list_project_recommendations(
        db,
        organization_id=organization_id,
        project_id=project_id,
        status=status,
        priority=priority,
        category=category,
        limit=limit,
        offset=offset,
    )


@router.post("/recommendations/generate")
def generate_project_recommendations_endpoint(
    organization_id: str,
    project_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    require_project_member(
        db,
        organization_id,
        project_id,
        current_user,
        allowed_roles=PROJECT_WRITE_ROLES,
    )
    activate_tenant_context(db, organization_id)
    result = generate_project_recommendations(
        db,
        organization_id=organization_id,
        project_id=project_id,
    )
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_user_id=current_user.id,
        action="project_recommendations.generate",
        resource_type="project",
        resource_id=project_id,
        project_id=project_id,
        metadata={
            "created_count": result["created_count"],
            "updated_count": result["updated_count"],
            "expired_count": result["expired_count"],
        },
    )
    return result


@router.post("/recommendations/{recommendation_id}/action")
def act_on_recommendation_endpoint(
    organization_id: str,
    project_id: str,
    recommendation_id: str,
    payload: RecommendationActionRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    require_project_member(
        db,
        organization_id,
        project_id,
        current_user,
        allowed_roles=PROJECT_WRITE_ROLES,
    )
    activate_tenant_context(db, organization_id)
    rec = update_recommendation_status(
        db,
        organization_id=organization_id,
        project_id=project_id,
        recommendation_id=recommendation_id,
        action=payload.action,
        actor_user_id=current_user.id,
    )
    if rec is None:
        raise NotFoundError("Recommendation not found.")
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_user_id=current_user.id,
        action=f"project_recommendation.{payload.action}",
        resource_type="project_recommendation",
        resource_id=rec.id,
        project_id=project_id,
        metadata={"status": rec.status},
    )
    return serialize_recommendation(rec)


@router.get("/alerts")
def get_proactive_alerts_endpoint(
    organization_id: str,
    project_id: str,
    status: str | None = Query(default=None, pattern="^(new|acknowledged|dismissed|resolved|expired)$"),
    severity: str | None = Query(default=None, pattern="^(critical|high|medium|low)$"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    require_project_member(
        db,
        organization_id,
        project_id,
        current_user,
        allowed_roles=PROJECT_STANDARD_ROLES,
    )
    activate_tenant_context(db, organization_id)
    return list_proactive_alerts(
        db,
        organization_id=organization_id,
        project_id=project_id,
        recipient_user_id=current_user.id,
        status=status,
        severity=severity,
        limit=limit,
        offset=offset,
    )


@router.post("/alerts/{alert_id}/action")
def act_on_proactive_alert_endpoint(
    organization_id: str,
    project_id: str,
    alert_id: str,
    payload: ProactiveAlertActionRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    require_project_member(
        db,
        organization_id,
        project_id,
        current_user,
        allowed_roles=PROJECT_STANDARD_ROLES,
    )
    activate_tenant_context(db, organization_id)
    alert = update_proactive_alert_status(
        db,
        organization_id=organization_id,
        project_id=project_id,
        alert_id=alert_id,
        recipient_user_id=current_user.id,
        action=payload.action,
        resolution_reason=payload.resolution_reason,
    )
    if alert is None:
        raise NotFoundError("Proactive alert not found.")
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_user_id=current_user.id,
        action=f"proactive_alert.{payload.action}",
        resource_type="proactive_alert",
        resource_id=alert.id,
        project_id=project_id,
        metadata={"status": alert.status},
    )
    return serialize_proactive_alert(alert)


@router.post("/intelligence/evaluate")
def evaluate_full_project_intelligence_endpoint(
    organization_id: str,
    project_id: str,
    payload: RiskEvaluateRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    require_project_member(
        db,
        organization_id,
        project_id,
        current_user,
        allowed_roles=PROJECT_WRITE_ROLES,
    )
    activate_tenant_context(db, organization_id)
    if payload and payload.defer_to_worker:
        from worker.runner import enqueue_tenant_job

        job = enqueue_tenant_job(
            db,
            organization_id=organization_id,
            project_id=project_id,
            job_type="evaluate_project_intelligence",
            payload={"actor_user_id": current_user.id},
            idempotency_key=f"intel-eval-{project_id}-{utc_now().strftime('%Y%m%d%H')}",
        )
        return {"queued": True, "job_id": job.id, "status": job.status}

    defaults = RiskEngineConfig()
    cfg = RiskEngineConfig(
        stale_decision_days=payload.stale_decision_days if payload and payload.stale_decision_days is not None else defaults.stale_decision_days,
        stale_document_days=payload.stale_document_days if payload and payload.stale_document_days is not None else defaults.stale_document_days,
        stale_fact_days=payload.stale_fact_days if payload and payload.stale_fact_days is not None else defaults.stale_fact_days,
        large_change_line_threshold=(
            payload.large_change_line_threshold
            if payload and payload.large_change_line_threshold is not None
            else defaults.large_change_line_threshold
        ),
    )
    risks_res = evaluate_project_risks(db, organization_id=organization_id, project_id=project_id, config=cfg)
    recs_res = generate_project_recommendations(db, organization_id=organization_id, project_id=project_id)
    alerts_res = evaluate_proactive_alerts(db, organization_id=organization_id, project_id=project_id)
    health_res = assess_project_health(db, organization_id=organization_id, project_id=project_id)
    record_audit_log(
        db,
        organization_id=organization_id,
        actor_user_id=current_user.id,
        action="project_intelligence.evaluate",
        resource_type="project",
        resource_id=project_id,
        project_id=project_id,
        metadata={
            "open_risks": risks_res["open_count"],
            "recommendations_created": recs_res["created_count"],
            "alerts_created": alerts_res["created_count"],
            "health_status": health_res["overall_status"],
        },
    )
    return {
        "queued": False,
        "risks": risks_res,
        "recommendations": recs_res,
        "alerts": alerts_res,
        "health": health_res,
    }
