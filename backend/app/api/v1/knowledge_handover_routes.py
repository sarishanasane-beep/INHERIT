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
    SourceChunk,
    SourceRecordModel,
)
from backend.app.models.tenancy import ProjectMember, User
from backend.app.repositories.tenant import get_scoped_or_404
from backend.app.schemas.api import (
    AssistantAskRequest,
    DerivedInterpretationCreate,
    HandoverAcknowledgeCreate,
    HandoverApprovalCreate,
    HandoverCreate,
    HandoverGrantCreate,
    HandoverVersionCreate,
    KnowledgeCorrectionCreate,
    KnowledgeCorrectionResolve,
    KnowledgeExtractRequest,
    KnowledgeFactReviewRequest,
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
from backend.app.services.audit import record_audit_log
from backend.app.services.handover_service import (
    acknowledge_handover_version,
    approve_handover_version,
    build_or_refresh_member_card,
    create_handover_with_initial_version,
    create_new_handover_version,
    publish_and_grant_handover,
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
        .order_by(Conversation.created_at.desc())
    ).all()
    return [
        {
            "id": c.id,
            "organization_id": c.organization_id,
            "project_id": c.project_id,
            "title": c.title,
            "visibility": c.visibility,
            "owner_user_id": c.owner_user_id,
            "created_at": c.created_at,
        }
        for c in convos
    ]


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
            idempotency_key=clean_idem,
        )
        response: dict = {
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
        }
        if settings.inherit_env in {"development", "test"}:
            response["diagnostics"] = turn.diagnostics.model_dump()
        if clean_idem:
            # Commit before releasing the idempotency guard so concurrent requests see the persisted turn cleanly.
            db.commit()
    return response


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

    convo = get_scoped_or_404(
        db, Conversation, conversation_id, organization_id, project_id, "Conversation not found."
    )
    if convo.visibility == "private_ai" and convo.owner_user_id != current_user.id:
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

    if matched_citation.get("record_type") == "knowledge_fact":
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
    rec_type = matched_citation.get("record_type")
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
        if source_obj is not None:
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
    return {
        "id": card.id,
        "user_id": card.user_id,
        "responsibilities": json.loads(card.responsibilities_json or "[]"),
        "owned_components": json.loads(card.owned_components_json or "[]"),
        "open_work": json.loads(card.open_work_json or "[]"),
        "supporting_source_ids": json.loads(card.supporting_source_ids_json or "[]"),
        "dispute_notes": card.dispute_notes,
        "note": "Evidence-backed responsibility summary; not a performance evaluation.",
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
    )
    return {
        "id": handover.id,
        "title": handover.title,
        "departing_user_id": handover.departing_user_id,
        "status": handover.status,
        "current_version_number": handover.current_version_number,
        "initial_version_id": version.id,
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

    handovers = db.scalars(
        select(Handover)
        .where(Handover.organization_id == organization_id, Handover.project_id == project_id)
        .order_by(Handover.created_at.desc())
    ).all()

    if member.role == "incoming_member":
        grants = db.scalars(
            select(HandoverAccessGrant).where(
                HandoverAccessGrant.organization_id == organization_id,
                HandoverAccessGrant.project_id == project_id,
                HandoverAccessGrant.grantee_user_id == current_user.id,
                HandoverAccessGrant.revoked_at.is_(None),
            )
        ).all()
        allowed_ids = {g.handover_id for g in grants}
        handovers = [h for h in handovers if h.id in allowed_ids and h.status == "published"]

    return [
        {
            "id": h.id,
            "title": h.title,
            "departing_user_id": h.departing_user_id,
            "status": h.status,
            "current_version_number": h.current_version_number,
            "created_at": h.created_at,
        }
        for h in handovers
    ]


@router.get("/handovers/{handover_id}/versions")
def get_handover_versions(
    organization_id: str,
    project_id: str,
    handover_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    require_project_member(
        db, organization_id, project_id, current_user, allowed_roles=PROJECT_STANDARD_ROLES
    )
    activate_tenant_context(db, organization_id)
    get_scoped_or_404(db, Handover, handover_id, organization_id, project_id, "Handover not found.")

    versions = db.scalars(
        select(HandoverVersion)
        .where(
            HandoverVersion.organization_id == organization_id,
            HandoverVersion.project_id == project_id,
            HandoverVersion.handover_id == handover_id,
        )
        .order_by(HandoverVersion.version_number.desc())
    ).all()

    results = []
    for v in versions:
        items = db.scalars(
            select(HandoverItem).where(HandoverItem.handover_version_id == v.id)
        ).all()
        approvals = db.scalars(
            select(HandoverApproval).where(HandoverApproval.handover_version_id == v.id)
        ).all()
        results.append(
            {
                "id": v.id,
                "version_number": v.version_number,
                "status": v.status,
                "is_immutable": v.is_immutable,
                "change_summary": v.change_summary,
                "content": json.loads(v.content_json),
                "sources": json.loads(v.sources_json or "[]"),
                "items": [
                    {
                        "id": it.id,
                        "task_id": it.task_id,
                        "task_status_snapshot": it.task_status_snapshot,
                        "disposition": it.disposition,
                        "rationale": it.rationale,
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
        )
    return results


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
    )
    return {
        "id": version.id,
        "version_number": version.version_number,
        "status": version.status,
        "is_immutable": version.is_immutable,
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
    )
    return {
        "grant_id": grant.id,
        "handover_version_id": grant.handover_version_id,
        "grantee_user_id": grant.grantee_user_id,
        "expires_at": grant.expires_at,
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
    require_org_member(db, organization_id, current_user)
    require_project_in_org(db, organization_id, project_id)
    activate_tenant_context(db, organization_id)

    handover = get_scoped_or_404(
        db, Handover, handover_id, organization_id, project_id, "Handover not found."
    )
    published_version = db.scalar(
        select(HandoverVersion)
        .where(
            HandoverVersion.organization_id == organization_id,
            HandoverVersion.project_id == project_id,
            HandoverVersion.handover_id == handover.id,
            HandoverVersion.status == "published",
        )
        .order_by(HandoverVersion.version_number.desc())
    )
    if published_version is None:
        raise ForbiddenError("No published handover version is available for onboarding.")

    member = db.scalar(
        select(ProjectMember).where(
            ProjectMember.organization_id == organization_id,
            ProjectMember.project_id == project_id,
            ProjectMember.user_id == current_user.id,
        )
    )
    grant = has_active_handover_grant(
        db, organization_id, project_id, handover.id, published_version.id, current_user.id
    )
    if grant is None and (member is None or member.role not in PROJECT_STANDARD_ROLES):
        raise ForbiddenError(
            "Valid, unrevoked handover access grant is required for onboarding."
        )

    items = db.scalars(
        select(HandoverItem).where(HandoverItem.handover_version_id == published_version.id)
    ).all()
    acks = db.scalars(
        select(HandoverAcknowledgement).where(
            HandoverAcknowledgement.handover_version_id == published_version.id,
            HandoverAcknowledgement.user_id == current_user.id,
        )
    ).all()
    return {
        "handover_id": handover.id,
        "title": handover.title,
        "version_id": published_version.id,
        "version_number": published_version.version_number,
        "content": json.loads(published_version.content_json),
        "task_dispositions": [
            {
                "task_id": it.task_id,
                "task_status_snapshot": it.task_status_snapshot,
                "disposition": it.disposition,
                "rationale": it.rationale,
            }
            for it in items
        ],
        "starter_plan": [
            {"day": "Day 1", "focus": "Read project context, architecture decisions, and open questions."},
            {"day": "Day 2", "focus": "Review task dispositions, blockers, and owned Code Map components."},
            {"day": "Day 3+", "focus": "Clarify missing knowledge items and acknowledge responsibility transfer."},
        ],
        "acknowledged": len(acks) > 0,
    }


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
