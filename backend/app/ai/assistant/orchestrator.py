"""Assistant Orchestrator integrating planning, evidence packing, generation, citation validation, and persistence."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

from datetime import timedelta
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.ai.assistant.evidence_pack import assemble_evidence_context, build_evidence_pack
from backend.app.ai.assistant.planner import build_retrieval_plan
from backend.app.ai.assistant.schemas import (
    UNCERTAINTY_DESCRIPTIONS,
    AssistantCitationRecord,
    AssistantClaimItem,
    AssistantStructuredAnswer,
    EvidencePack,
    QueryIntent,
    RetrievalDiagnostics,
    RetrievalPlan,
    SupportClassification,
)
from backend.app.ai.assistant.validator import build_uncertainty_note, validate_assistant_answer
from backend.app.ai.prompts.templates import (
    ASSISTANT_PROMPT_VERSION,
    GENERAL_ASSISTANT_PROMPT_VERSION,
    build_assistant_prompt,
    build_general_assistant_prompt,
)
from backend.app.ai.providers.base import AIProvider, AIProviderError, AIRequest
from backend.app.ai.retrieval.keyword_search import RetrievalHit
import logging

from backend.app.core.errors import AppError, NotFoundError, ValidationDomainError
from backend.app.core.metrics import metrics_registry
from backend.app.db.base import utc_now
from backend.app.models.collaboration import Conversation, Message
from backend.app.models.operations import AIUsageRecord
from backend.app.models.tenancy import Organization
from backend.app.repositories.tenant import get_scoped_or_404

logger = logging.getLogger("inherit.assistant")


def _handle_provider_failure(
    db: Session,
    *,
    exc: AIProviderError,
    organization_id: str,
    project_id: str,
    user_id: str,
    conversation_id: str,
    provider_name: str,
    model_name: str,
    prompt_version: str,
    operation_type: str,
    mode: str,
    latency_ms: float,
    default_user_message: str,
) -> AppError:
    """Record failed usage, emit sanitized provider diagnostics, and return a safe AppError."""
    record_assistant_usage(
        db,
        organization_id=organization_id,
        project_id=project_id,
        user_id=user_id,
        conversation_id=conversation_id,
        provider=provider_name,
        model=model_name,
        prompt_version=prompt_version,
        operation_type=operation_type,
        input_tokens=0,
        output_tokens=0,
        latency_ms=latency_ms,
        status="failed",
        error_category=exc.error_category,
    )
    logger.warning(
        "ai_provider_failed",
        extra={
            "organization_id": organization_id,
            "project_id": project_id,
            "conversation_id": conversation_id,
            "mode": mode,
            "provider": provider_name,
            "model": model_name,
            "error_category": exc.error_category,
            "upstream_status_code": exc.status_code,
            "upstream_error_code": exc.upstream_error_code,
            "upstream_request_id": exc.request_id,
        },
    )
    return AppError(
        "ai_unavailable",
        exc.user_message or default_user_message,
        status_code=503,
    )


@dataclass
class AssistantTurnResult:
    """Complete orchestrated assistant turn output plus diagnostics."""

    conversation: Conversation
    assistant_message: Message
    hits: list[RetrievalHit]
    citations: list[AssistantCitationRecord]
    claims: list[AssistantClaimItem]
    uncertainty_classification: SupportClassification
    uncertainty_label: str
    abstained: bool
    abstention_reason: str | None
    follow_up_questions: list[str]
    provider: str
    model: str
    prompt_version: str
    diagnostics: RetrievalDiagnostics
    mode: str = "project_intelligence"
    request_id: str | None = None
    idempotent_replay: bool = False


def check_org_ai_budget(db: Session, organization_id: str) -> None:
    """Enforce per-organization daily AI token limit."""
    from datetime import datetime, timezone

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


def record_assistant_usage(
    db: Session,
    *,
    organization_id: str,
    project_id: str,
    user_id: str | None,
    conversation_id: str | None,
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
    """Persist AI usage metadata without storing raw prompts or customer content."""
    rec = AIUsageRecord(
        organization_id=organization_id,
        project_id=project_id,
        user_id=user_id,
        conversation_id=conversation_id,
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
    db.add(rec)
    metrics_registry.increment("ai_tokens_recorded_total", input_tokens + output_tokens)
    return rec


def _build_diagnostics(
    pack: EvidencePack,
    *,
    rejected_citation_ids: list[str] | None = None,
) -> RetrievalDiagnostics:
    reason_counts: dict[str, int] = {}
    for ex in pack.excluded_notes:
        reason_counts[ex.reason] = reason_counts.get(ex.reason, 0) + 1
    return RetrievalDiagnostics(
        intent=pack.plan.intent,
        tokens=pack.plan.tokens,
        selected_count=len(pack.items),
        excluded_count=len(pack.excluded_notes),
        excluded_reasons=reason_counts,
        total_context_chars=pack.total_chars,
        has_direct_support=pack.has_direct_support,
        has_contradictions=pack.has_contradictions,
        has_unresolved=pack.has_unresolved,
        rejected_citation_ids=list(rejected_citation_ids or []),
    )


def _pack_to_hits(pack: EvidencePack) -> list[RetrievalHit]:
    return [
        RetrievalHit(
            record_type=it.record_type,
            record_id=it.record_id,
            title=it.title,
            snippet=it.excerpt[:320],
            score=it.score,
            origin=it.origin,
            validation_status=it.validation_status,
            review_status=it.review_status,
            superseded=it.superseded,
            source_id=it.source_id,
            chunk_id=it.chunk_id,
            document_id=it.document_id,
            document_version=it.document_version,
            location_label=it.location_label,
            checksum_or_version=it.checksum_or_version,
            contradicts_fact_ids=it.contradicts_record_ids,
            full_excerpt=it.excerpt,
        )
        for it in pack.items
    ]


def parse_message_assistant_metadata(msg: Message) -> dict:
    """Safely deserialize additive assistant metadata persisted on Message."""
    try:
        raw = json.loads(getattr(msg, "assistant_metadata_json", "{}") or "{}")
        return raw if isinstance(raw, dict) else {}
    except ValueError:
        return {}


_IDEMPOTENCY_LOCKS_GUARD = threading.Lock()
_IDEMPOTENCY_LOCKS: dict[tuple[str, str, str, str], threading.Lock] = {}


@asynccontextmanager
async def assistant_idempotency_guard(
    organization_id: str,
    project_id: str,
    user_id: str,
    idempotency_key: str | None,
) -> AsyncIterator[str | None]:
    """Serialize overlapping same-user/same-key assistant requests cleanly without blocking event loops."""
    clean_idem = idempotency_key.strip()[:128] if idempotency_key and idempotency_key.strip() else None
    if not clean_idem:
        yield None
        return

    lock_key = (organization_id, project_id, user_id, clean_idem)
    with _IDEMPOTENCY_LOCKS_GUARD:
        lock = _IDEMPOTENCY_LOCKS.get(lock_key)
        if lock is None:
            if len(_IDEMPOTENCY_LOCKS) > 4096:
                _IDEMPOTENCY_LOCKS.clear()
            lock = threading.Lock()
            _IDEMPOTENCY_LOCKS[lock_key] = lock

    while not lock.acquire(blocking=False):
        await asyncio.sleep(0.005)
    try:
        yield clean_idem
    finally:
        lock.release()


def _find_replayed_turn(
    db: Session,
    *,
    organization_id: str,
    project_id: str,
    user_id: str,
    clean_idem: str,
    conversation_id: str | None,
    provider: AIProvider,
) -> AssistantTurnResult | None:
    """Look up an already persisted assistant turn matching the scoped idempotency key."""
    replay_stmt = (
        select(Message, Conversation)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(
            Message.organization_id == organization_id,
            Message.project_id == project_id,
            Message.role == "assistant",
            Message.idempotency_key == clean_idem,
            Conversation.owner_user_id == user_id,
        )
    )
    if conversation_id is not None:
        replay_stmt = replay_stmt.where(Conversation.id == conversation_id)
    replayed = db.execute(replay_stmt).first()
    if replayed is None:
        return None
    replay_msg, replay_convo = replayed
    meta = parse_message_assistant_metadata(replay_msg)
    cits = [AssistantCitationRecord.model_validate(c) for c in json.loads(replay_msg.citations_json or "[]")]
    claims = [AssistantClaimItem.model_validate(c) for c in meta.get("claims", [])]
    unc_val = meta.get("uncertainty_classification", SupportClassification.PARTIALLY_SUPPORTED.value)
    try:
        unc_enum = SupportClassification(unc_val)
    except ValueError:
        unc_enum = SupportClassification.PARTIALLY_SUPPORTED
    diag_data = meta.get("diagnostics") or {
        "intent": "general_factual",
        "tokens": [],
        "selected_count": len(cits),
        "excluded_count": 0,
        "excluded_reasons": {},
        "total_context_chars": 0,
        "has_direct_support": not meta.get("abstained", False),
        "has_contradictions": False,
        "has_unresolved": False,
        "rejected_citation_ids": [],
    }
    return AssistantTurnResult(
        conversation=replay_convo,
        assistant_message=replay_msg,
        hits=[],
        citations=cits,
        claims=claims,
        uncertainty_classification=unc_enum,
        uncertainty_label=meta.get("uncertainty_label") or UNCERTAINTY_DESCRIPTIONS[unc_enum],
        abstained=bool(meta.get("abstained", False)),
        abstention_reason=meta.get("abstention_reason"),
        follow_up_questions=list(meta.get("follow_up_questions", [])),
        provider=str(meta.get("provider", getattr(provider, "provider_name", "unknown"))),
        model=str(meta.get("model", getattr(provider, "model_name", "unknown"))),
        prompt_version=str(meta.get("prompt_version", ASSISTANT_PROMPT_VERSION)),
        diagnostics=RetrievalDiagnostics.model_validate(diag_data),
        mode=str(meta.get("mode") or getattr(replay_convo, "mode", "project_intelligence")),
        request_id=meta.get("request_id"),
        idempotent_replay=True,
    )


async def orchestrate_project_assistant(
    db: Session,
    provider: AIProvider,
    organization_id: str,
    project_id: str,
    user_id: str,
    question: str,
    conversation_id: str | None = None,
    mode: str | None = None,
    idempotency_key: str | None = None,
    allowed_record_types: set[str] | None = None,
    allowed_handover_version_ids: set[str] | None = None,
) -> AssistantTurnResult:
    """Execute an assistant turn in either General AI or Project Intelligence mode."""
    clean_idem = idempotency_key.strip()[:128] if idempotency_key and idempotency_key.strip() else None
    if mode is not None and mode not in {"general", "project_intelligence"}:
        raise ValidationDomainError("Unsupported assistant mode.")

    # 1. Request idempotency replay before charging budget or re-invoking AI provider
    if clean_idem:
        replay_hit = _find_replayed_turn(
            db,
            organization_id=organization_id,
            project_id=project_id,
            user_id=user_id,
            clean_idem=clean_idem,
            conversation_id=conversation_id,
            provider=provider,
        )
        if replay_hit is not None:
            return replay_hit

    # 2. Enforce budget before generation
    check_org_ai_budget(db, organization_id)

    # 3. Validate conversation access, mode consistency & strict private_ai ownership
    if conversation_id is not None:
        convo = get_scoped_or_404(
            db, Conversation, conversation_id, organization_id, project_id, "Conversation not found."
        )
        if convo.visibility == "private_ai" and convo.owner_user_id != user_id:
            raise NotFoundError("Conversation not found.")
        effective_mode = getattr(convo, "mode", "project_intelligence") or "project_intelligence"
        if mode is not None and mode != effective_mode:
            raise ValidationDomainError(
                "Conversation mode cannot be switched mid-thread. Start a new chat to use another mode."
            )
    else:
        effective_mode = mode or "project_intelligence"
        convo = Conversation(
            organization_id=organization_id,
            project_id=project_id,
            title=question.strip()[:80],
            visibility="private_ai",
            mode=effective_mode,
            owner_user_id=user_id,
        )
        db.add(convo)
        db.flush()

    prior_messages = list(
        db.scalars(
            select(Message)
            .where(
                Message.organization_id == organization_id,
                Message.project_id == project_id,
                Message.conversation_id == convo.id,
            )
            .order_by(Message.created_at.asc(), Message.id.asc())
        ).all()
    )
    history_turns = [
        (m.role, m.content)
        for m in prior_messages
        if not parse_message_assistant_metadata(m).get("superseded")
    ]

    provider_name = getattr(provider, "provider_name", "unknown")
    model_name = getattr(provider, "model_name", "unknown")
    used_prompt_version = ASSISTANT_PROMPT_VERSION
    used_operation_type = "assistant_query"
    request_id: str | None = None

    if effective_mode == "general":
        # General AI mode: strictly isolated from project records/EvidencePack.
        pack = EvidencePack(
            organization_id=organization_id,
            project_id=project_id,
            plan=RetrievalPlan(
                raw_query=question.strip(),
                normalized_query=question.strip(),
                intent=QueryIntent.GENERAL_FACTUAL,
            ),
            max_chars=6000,
            has_missing_evidence=False,
        )
        history_blocks = [f"{role}: {content[:1200]}" for role, content in history_turns[-10:]]
        sys_prompt, usr_prompt = build_general_assistant_prompt(
            question.strip(),
            history_blocks=history_blocks,
        )
        used_prompt_version = GENERAL_ASSISTANT_PROMPT_VERSION
        used_operation_type = "general_assistant"
        req = AIRequest(
            system_prompt=sys_prompt,
            user_prompt=usr_prompt,
            temperature=0.4,
            max_tokens=2048,
            prompt_version=used_prompt_version,
            operation_type=used_operation_type,
        )
        start = time.perf_counter()
        try:
            gen_resp = await provider.generate(req)
        except AIProviderError as exc:
            raise _handle_provider_failure(
                db,
                exc=exc,
                organization_id=organization_id,
                project_id=project_id,
                user_id=user_id,
                conversation_id=convo.id,
                provider_name=provider_name,
                model_name=model_name,
                prompt_version=used_prompt_version,
                operation_type=used_operation_type,
                mode="general",
                latency_ms=(time.perf_counter() - start) * 1000.0,
                default_user_message="AI assistant could not generate a response right now. Please try again.",
            ) from exc

        latency_ms = gen_resp.latency_ms if gen_resp.latency_ms is not None else (time.perf_counter() - start) * 1000.0
        answer_text = gen_resp.content.strip()
        if not answer_text:
            raise AppError(
                "ai_unavailable",
                "AI assistant returned an empty response. Please try again.",
                status_code=503,
            )
        validated = AssistantStructuredAnswer(
            answer=answer_text,
            claims=[],
            cited_evidence_ids=[],
            uncertainty_classification=SupportClassification.AI_GENERATED_INTERPRETATION,
            abstained=False,
            abstention_reason=None,
            follow_up_questions=[],
        )
        citations = []
        rejected_ids = []
        diagnostics = _build_diagnostics(pack)
        used_provider = gen_resp.provider or provider_name
        used_model = gen_resp.model or model_name
        request_id = gen_resp.request_id
        in_toks = gen_resp.input_tokens if gen_resp.input_tokens is not None else max(1, len(usr_prompt) // 4)
        out_toks = gen_resp.output_tokens if gen_resp.output_tokens is not None else max(1, len(answer_text) // 4)
        usage_status = "succeeded"
        uncertainty_label = "General AI response"
        uncertainty_note = None
    else:
        # 4. Plan & build bounded EvidencePack for Project Intelligence mode
        plan = build_retrieval_plan(question)
        pack = build_evidence_pack(
            db=db,
            organization_id=organization_id,
            project_id=project_id,
            user_id=user_id,
            query=question,
            plan=plan,
            allowed_record_types=allowed_record_types,
            allowed_handover_version_ids=allowed_handover_version_ids,
        )

        if not pack.items:
            validated = AssistantStructuredAnswer(
                answer=(
                    "Insufficient evidence: No permitted project sources matched this question. "
                    "Try uploading a project document or recording a decision, task, or open question first."
                ),
                claims=[
                    AssistantClaimItem(
                        claim_text="Insufficient permitted project evidence to answer this question.",
                        support_classification=SupportClassification.INSUFFICIENT_EVIDENCE,
                        evidence_ids=[],
                        citation_record_ids=[],
                        semantic_support_assessed=False,
                    )
                ],
                cited_evidence_ids=[],
                uncertainty_classification=SupportClassification.INSUFFICIENT_EVIDENCE,
                abstained=True,
                abstention_reason="No permitted project sources matched the query.",
                follow_up_questions=[],
            )
            citations = []
            rejected_ids = []
            diagnostics = _build_diagnostics(pack)
            used_provider = "deterministic_abstention"
            used_model = "none"
            latency_ms = 0.0
            in_toks = 0
            out_toks = 0
            usage_status = "abstained"
        else:
            evidence_blocks, history_blocks = assemble_evidence_context(pack, history_turns=history_turns)
            sys_prompt, usr_prompt = build_assistant_prompt(
                plan.normalized_query,
                evidence_blocks,
                history_blocks=history_blocks,
                intent=plan.intent.value,
            )
            req = AIRequest(
                system_prompt=sys_prompt,
                user_prompt=usr_prompt,
                prompt_version=ASSISTANT_PROMPT_VERSION,
                operation_type="assistant_query",
            )
            start = time.perf_counter()
            try:
                raw_answer = await provider.generate_structured(req, AssistantStructuredAnswer)
            except AIProviderError as exc:
                raise _handle_provider_failure(
                    db,
                    exc=exc,
                    organization_id=organization_id,
                    project_id=project_id,
                    user_id=user_id,
                    conversation_id=convo.id,
                    provider_name=provider_name,
                    model_name=model_name,
                    prompt_version=ASSISTANT_PROMPT_VERSION,
                    operation_type="assistant_query",
                    mode="project_intelligence",
                    latency_ms=(time.perf_counter() - start) * 1000.0,
                    default_user_message="AI assistant could not generate a validated response.",
                ) from exc

            latency_ms = (time.perf_counter() - start) * 1000.0
            validated, citations, rejected_ids = validate_assistant_answer(
                raw_answer,
                pack,
                organization_id=organization_id,
                project_id=project_id,
            )
            diagnostics = _build_diagnostics(pack, rejected_citation_ids=rejected_ids)
            used_provider = provider_name
            used_model = model_name
            in_toks = max(1, len(usr_prompt) // 4)
            out_toks = max(1, len(validated.model_dump_json()) // 4)
            usage_status = "abstained" if validated.abstained else "succeeded"

        uncertainty_label = UNCERTAINTY_DESCRIPTIONS[validated.uncertainty_classification]
        uncertainty_note = build_uncertainty_note(
            validated.uncertainty_classification,
            rejected_count=len(rejected_ids),
            has_superseded=pack.has_superseded_history,
        )

    # Persist user message + usage + assistant message atomically inside a savepoint so a
    # cross-worker concurrent IntegrityError on uq_messages_user_idempotency can roll back cleanly
    # and replay the winning turn without double-billing or duplicate messages.
    created_new_convo = conversation_id is None
    turn_now = utc_now()
    user_msg = Message(
        organization_id=organization_id,
        project_id=project_id,
        conversation_id=convo.id,
        author_user_id=user_id,
        role="user",
        content=question.strip(),
        idempotency_key=clean_idem,
        created_at=turn_now,
    )
    citations_payload = [c.model_dump() for c in citations]
    metadata_payload = {
        "mode": effective_mode,
        "uncertainty_classification": validated.uncertainty_classification.value,
        "uncertainty_label": uncertainty_label,
        "abstained": validated.abstained,
        "abstention_reason": validated.abstention_reason,
        "claims": [c.model_dump() for c in validated.claims],
        "follow_up_questions": validated.follow_up_questions,
        "provider": used_provider,
        "model": used_model,
        "prompt_version": used_prompt_version,
        "request_id": request_id,
        "retrieval_count": len(pack.items),
        "diagnostics": diagnostics.model_dump(),
    }
    assistant_msg = Message(
        organization_id=organization_id,
        project_id=project_id,
        conversation_id=convo.id,
        author_user_id=None,
        role="assistant",
        content=validated.answer,
        citations_json=json.dumps(citations_payload),
        uncertainty_note=uncertainty_note,
        assistant_metadata_json=json.dumps(metadata_payload),
        idempotency_key=clean_idem,
        created_at=turn_now + timedelta(milliseconds=1),
    )
    convo.updated_at = utc_now()
    try:
        with db.begin_nested():
            db.add(user_msg)
            record_assistant_usage(
                db,
                organization_id=organization_id,
                project_id=project_id,
                user_id=user_id,
                conversation_id=convo.id,
                provider=used_provider,
                model=used_model,
                prompt_version=used_prompt_version,
                operation_type=used_operation_type,
                input_tokens=in_toks,
                output_tokens=out_toks,
                latency_ms=latency_ms,
                status=usage_status,
            )
            db.add(assistant_msg)
            db.flush()
    except IntegrityError:
        if clean_idem:
            if created_new_convo and convo in db:
                db.expunge(convo)
            replay_hit = _find_replayed_turn(
                db,
                organization_id=organization_id,
                project_id=project_id,
                user_id=user_id,
                clean_idem=clean_idem,
                conversation_id=conversation_id,
                provider=provider,
            )
            if replay_hit is not None:
                return replay_hit
        raise

    return AssistantTurnResult(
        conversation=convo,
        assistant_message=assistant_msg,
        hits=_pack_to_hits(pack),
        citations=citations,
        claims=validated.claims,
        uncertainty_classification=validated.uncertainty_classification,
        uncertainty_label=uncertainty_label,
        abstained=validated.abstained,
        abstention_reason=validated.abstention_reason,
        follow_up_questions=validated.follow_up_questions,
        provider=used_provider,
        model=used_model,
        prompt_version=used_prompt_version,
        diagnostics=diagnostics,
        mode=effective_mode,
        request_id=request_id,
        idempotent_replay=False,
    )


def _mark_messages_superseded(messages: list[Message], *, reason: str) -> None:
    """Preserve historical messages in DB while marking them superseded for auditability."""
    now_iso = utc_now().isoformat()
    for msg in messages:
        meta = parse_message_assistant_metadata(msg)
        meta["superseded"] = True
        meta["superseded_at"] = now_iso
        meta["superseded_reason"] = reason
        msg.assistant_metadata_json = json.dumps(meta)


async def _generate_turn_artifacts(
    *,
    db: Session,
    provider: AIProvider,
    organization_id: str,
    project_id: str,
    user_id: str,
    convo: Conversation,
    effective_mode: str,
    question: str,
    history_turns: list[tuple[str, str]],
    allowed_record_types: set[str] | None = None,
    allowed_handover_version_ids: set[str] | None = None,
) -> dict:
    """Run General AI or Project Intelligence generation + validation without persisting messages."""
    provider_name = getattr(provider, "provider_name", "unknown")
    model_name = getattr(provider, "model_name", "unknown")
    used_prompt_version = ASSISTANT_PROMPT_VERSION
    used_operation_type = "assistant_query"
    request_id: str | None = None

    if effective_mode == "general":
        pack = EvidencePack(
            organization_id=organization_id,
            project_id=project_id,
            plan=RetrievalPlan(
                raw_query=question.strip(),
                normalized_query=question.strip(),
                intent=QueryIntent.GENERAL_FACTUAL,
            ),
            max_chars=6000,
            has_missing_evidence=False,
        )
        history_blocks = [f"{role}: {content[:1200]}" for role, content in history_turns[-10:]]
        sys_prompt, usr_prompt = build_general_assistant_prompt(
            question.strip(),
            history_blocks=history_blocks,
        )
        used_prompt_version = GENERAL_ASSISTANT_PROMPT_VERSION
        used_operation_type = "general_assistant"
        req = AIRequest(
            system_prompt=sys_prompt,
            user_prompt=usr_prompt,
            temperature=0.4,
            max_tokens=2048,
            prompt_version=used_prompt_version,
            operation_type=used_operation_type,
        )
        start = time.perf_counter()
        try:
            gen_resp = await provider.generate(req)
        except AIProviderError as exc:
            raise _handle_provider_failure(
                db,
                exc=exc,
                organization_id=organization_id,
                project_id=project_id,
                user_id=user_id,
                conversation_id=convo.id,
                provider_name=provider_name,
                model_name=model_name,
                prompt_version=used_prompt_version,
                operation_type=used_operation_type,
                mode="general",
                latency_ms=(time.perf_counter() - start) * 1000.0,
                default_user_message="AI assistant could not generate a response right now. Please try again.",
            ) from exc

        latency_ms = gen_resp.latency_ms if gen_resp.latency_ms is not None else (time.perf_counter() - start) * 1000.0
        answer_text = gen_resp.content.strip()
        if not answer_text:
            raise AppError(
                "ai_unavailable",
                "AI assistant returned an empty response. Please try again.",
                status_code=503,
            )
        validated = AssistantStructuredAnswer(
            answer=answer_text,
            claims=[],
            cited_evidence_ids=[],
            uncertainty_classification=SupportClassification.AI_GENERATED_INTERPRETATION,
            abstained=False,
            abstention_reason=None,
            follow_up_questions=[],
        )
        citations: list[AssistantCitationRecord] = []
        diagnostics = _build_diagnostics(pack)
        used_provider = gen_resp.provider or provider_name
        used_model = gen_resp.model or model_name
        request_id = gen_resp.request_id
        in_toks = gen_resp.input_tokens if gen_resp.input_tokens is not None else max(1, len(usr_prompt) // 4)
        out_toks = gen_resp.output_tokens if gen_resp.output_tokens is not None else max(1, len(answer_text) // 4)
        usage_status = "succeeded"
        uncertainty_label = "General AI response"
        uncertainty_note = None
    else:
        plan = build_retrieval_plan(question)
        pack = build_evidence_pack(
            db=db,
            organization_id=organization_id,
            project_id=project_id,
            user_id=user_id,
            query=question,
            plan=plan,
            allowed_record_types=allowed_record_types,
            allowed_handover_version_ids=allowed_handover_version_ids,
        )
        if not pack.items:
            validated = AssistantStructuredAnswer(
                answer=(
                    "Insufficient evidence: No permitted project sources matched this question. "
                    "Try uploading a project document or recording a decision, task, or open question first."
                ),
                claims=[
                    AssistantClaimItem(
                        claim_text="Insufficient permitted project evidence to answer this question.",
                        support_classification=SupportClassification.INSUFFICIENT_EVIDENCE,
                        evidence_ids=[],
                        citation_record_ids=[],
                        semantic_support_assessed=False,
                    )
                ],
                cited_evidence_ids=[],
                uncertainty_classification=SupportClassification.INSUFFICIENT_EVIDENCE,
                abstained=True,
                abstention_reason="No permitted project sources matched the query.",
                follow_up_questions=[],
            )
            citations = []
            rejected_ids: list[str] = []
            diagnostics = _build_diagnostics(pack)
            used_provider = "deterministic_abstention"
            used_model = "none"
            latency_ms = 0.0
            in_toks = 0
            out_toks = 0
            usage_status = "abstained"
        else:
            evidence_blocks, history_blocks = assemble_evidence_context(pack, history_turns=history_turns)
            sys_prompt, usr_prompt = build_assistant_prompt(
                plan.normalized_query,
                evidence_blocks,
                history_blocks=history_blocks,
                intent=plan.intent.value,
            )
            req = AIRequest(
                system_prompt=sys_prompt,
                user_prompt=usr_prompt,
                prompt_version=ASSISTANT_PROMPT_VERSION,
                operation_type="assistant_query",
            )
            start = time.perf_counter()
            try:
                raw_answer = await provider.generate_structured(req, AssistantStructuredAnswer)
            except AIProviderError as exc:
                raise _handle_provider_failure(
                    db,
                    exc=exc,
                    organization_id=organization_id,
                    project_id=project_id,
                    user_id=user_id,
                    conversation_id=convo.id,
                    provider_name=provider_name,
                    model_name=model_name,
                    prompt_version=ASSISTANT_PROMPT_VERSION,
                    operation_type="assistant_query",
                    mode="project_intelligence",
                    latency_ms=(time.perf_counter() - start) * 1000.0,
                    default_user_message="AI assistant could not generate a validated response.",
                ) from exc

            latency_ms = (time.perf_counter() - start) * 1000.0
            validated, citations, rejected_ids = validate_assistant_answer(
                raw_answer,
                pack,
                organization_id=organization_id,
                project_id=project_id,
            )
            diagnostics = _build_diagnostics(pack, rejected_citation_ids=rejected_ids)
            used_provider = provider_name
            used_model = model_name
            in_toks = max(1, len(usr_prompt) // 4)
            out_toks = max(1, len(validated.model_dump_json()) // 4)
            usage_status = "abstained" if validated.abstained else "succeeded"

        uncertainty_label = UNCERTAINTY_DESCRIPTIONS[validated.uncertainty_classification]
        uncertainty_note = build_uncertainty_note(
            validated.uncertainty_classification,
            rejected_count=len(rejected_ids),
            has_superseded=pack.has_superseded_history,
        )

    return {
        "pack": pack,
        "validated": validated,
        "citations": citations,
        "diagnostics": diagnostics,
        "used_provider": used_provider,
        "used_model": used_model,
        "used_prompt_version": used_prompt_version,
        "used_operation_type": used_operation_type,
        "request_id": request_id,
        "in_toks": in_toks,
        "out_toks": out_toks,
        "latency_ms": latency_ms,
        "usage_status": usage_status,
        "uncertainty_label": uncertainty_label,
        "uncertainty_note": uncertainty_note,
    }


async def orchestrate_edit_and_resend(
    db: Session,
    provider: AIProvider,
    organization_id: str,
    project_id: str,
    user_id: str,
    conversation_id: str,
    message_id: str,
    edited_question: str,
    idempotency_key: str | None = None,
) -> AssistantTurnResult:
    """Supersede the edited user message and later branch, then generate a fresh turn from preceding context."""
    clean_idem = idempotency_key.strip()[:128] if idempotency_key and idempotency_key.strip() else None
    if clean_idem:
        replay_hit = _find_replayed_turn(
            db,
            organization_id=organization_id,
            project_id=project_id,
            user_id=user_id,
            clean_idem=clean_idem,
            conversation_id=conversation_id,
            provider=provider,
        )
        if replay_hit is not None:
            return replay_hit

    check_org_ai_budget(db, organization_id)

    convo = get_scoped_or_404(
        db, Conversation, conversation_id, organization_id, project_id, "Conversation not found."
    )
    if convo.visibility != "private_ai" or convo.owner_user_id != user_id:
        raise NotFoundError("Conversation not found.")
    effective_mode = getattr(convo, "mode", "project_intelligence") or "project_intelligence"

    all_msgs = list(
        db.scalars(
            select(Message)
            .where(
                Message.organization_id == organization_id,
                Message.project_id == project_id,
                Message.conversation_id == convo.id,
            )
            .order_by(Message.created_at.asc(), Message.id.asc())
        ).all()
    )
    target_idx = next((idx for idx, m in enumerate(all_msgs) if m.id == message_id), None)
    if target_idx is None:
        raise NotFoundError("Message not found.")
    target_msg = all_msgs[target_idx]
    if target_msg.role != "user":
        raise ValidationDomainError("Only user messages can be edited and resent.")
    if parse_message_assistant_metadata(target_msg).get("superseded") is True:
        raise ValidationDomainError("Cannot edit a message that has already been superseded.")

    preceding_active = [
        m for m in all_msgs[:target_idx] if not parse_message_assistant_metadata(m).get("superseded")
    ]
    to_supersede = [
        m for m in all_msgs[target_idx:] if not parse_message_assistant_metadata(m).get("superseded")
    ]
    history_turns = [(m.role, m.content) for m in preceding_active]

    art = await _generate_turn_artifacts(
        db=db,
        provider=provider,
        organization_id=organization_id,
        project_id=project_id,
        user_id=user_id,
        convo=convo,
        effective_mode=effective_mode,
        question=edited_question,
        history_turns=history_turns,
    )
    validated: AssistantStructuredAnswer = art["validated"]
    pack: EvidencePack = art["pack"]
    citations: list[AssistantCitationRecord] = art["citations"]
    diagnostics: RetrievalDiagnostics = art["diagnostics"]

    edit_now = utc_now()
    user_msg = Message(
        organization_id=organization_id,
        project_id=project_id,
        conversation_id=convo.id,
        author_user_id=user_id,
        role="user",
        content=edited_question.strip(),
        assistant_metadata_json=json.dumps({"edited_from_message_id": target_msg.id}),
        idempotency_key=clean_idem,
        created_at=edit_now,
    )
    metadata_payload = {
        "mode": effective_mode,
        "edited_from_message_id": target_msg.id,
        "uncertainty_classification": validated.uncertainty_classification.value,
        "uncertainty_label": art["uncertainty_label"],
        "abstained": validated.abstained,
        "abstention_reason": validated.abstention_reason,
        "claims": [c.model_dump() for c in validated.claims],
        "follow_up_questions": validated.follow_up_questions,
        "provider": art["used_provider"],
        "model": art["used_model"],
        "prompt_version": art["used_prompt_version"],
        "request_id": art["request_id"],
        "retrieval_count": len(pack.items),
        "diagnostics": diagnostics.model_dump(),
    }
    assistant_msg = Message(
        organization_id=organization_id,
        project_id=project_id,
        conversation_id=convo.id,
        author_user_id=None,
        role="assistant",
        content=validated.answer,
        citations_json=json.dumps([c.model_dump() for c in citations]),
        uncertainty_note=art["uncertainty_note"],
        assistant_metadata_json=json.dumps(metadata_payload),
        idempotency_key=clean_idem,
        created_at=edit_now + timedelta(milliseconds=1),
    )
    convo.updated_at = utc_now()
    try:
        with db.begin_nested():
            _mark_messages_superseded(to_supersede, reason="user_edit")
            db.add(user_msg)
            record_assistant_usage(
                db,
                organization_id=organization_id,
                project_id=project_id,
                user_id=user_id,
                conversation_id=convo.id,
                provider=art["used_provider"],
                model=art["used_model"],
                prompt_version=art["used_prompt_version"],
                operation_type=art["used_operation_type"],
                input_tokens=art["in_toks"],
                output_tokens=art["out_toks"],
                latency_ms=art["latency_ms"],
                status=art["usage_status"],
            )
            db.add(assistant_msg)
            db.flush()
    except IntegrityError:
        if clean_idem:
            replay_hit = _find_replayed_turn(
                db,
                organization_id=organization_id,
                project_id=project_id,
                user_id=user_id,
                clean_idem=clean_idem,
                conversation_id=conversation_id,
                provider=provider,
            )
            if replay_hit is not None:
                return replay_hit
        raise

    return AssistantTurnResult(
        conversation=convo,
        assistant_message=assistant_msg,
        hits=_pack_to_hits(pack),
        citations=citations,
        claims=validated.claims,
        uncertainty_classification=validated.uncertainty_classification,
        uncertainty_label=art["uncertainty_label"],
        abstained=validated.abstained,
        abstention_reason=validated.abstention_reason,
        follow_up_questions=validated.follow_up_questions,
        provider=art["used_provider"],
        model=art["used_model"],
        prompt_version=art["used_prompt_version"],
        diagnostics=diagnostics,
        mode=effective_mode,
        request_id=art["request_id"],
        idempotent_replay=False,
    )


async def orchestrate_regenerate_response(
    db: Session,
    provider: AIProvider,
    organization_id: str,
    project_id: str,
    user_id: str,
    conversation_id: str,
    message_id: str,
    idempotency_key: str | None = None,
) -> AssistantTurnResult:
    """Supersede an assistant message and regenerate using the preceding user prompt and prior context."""
    clean_idem = idempotency_key.strip()[:128] if idempotency_key and idempotency_key.strip() else None
    if clean_idem:
        replay_hit = _find_replayed_turn(
            db,
            organization_id=organization_id,
            project_id=project_id,
            user_id=user_id,
            clean_idem=clean_idem,
            conversation_id=conversation_id,
            provider=provider,
        )
        if replay_hit is not None:
            return replay_hit

    check_org_ai_budget(db, organization_id)

    convo = get_scoped_or_404(
        db, Conversation, conversation_id, organization_id, project_id, "Conversation not found."
    )
    if convo.visibility != "private_ai" or convo.owner_user_id != user_id:
        raise NotFoundError("Conversation not found.")
    effective_mode = getattr(convo, "mode", "project_intelligence") or "project_intelligence"

    all_msgs = list(
        db.scalars(
            select(Message)
            .where(
                Message.organization_id == organization_id,
                Message.project_id == project_id,
                Message.conversation_id == convo.id,
            )
            .order_by(Message.created_at.asc(), Message.id.asc())
        ).all()
    )
    target_idx = next((idx for idx, m in enumerate(all_msgs) if m.id == message_id), None)
    if target_idx is None:
        raise NotFoundError("Message not found.")
    target_msg = all_msgs[target_idx]
    if target_msg.role != "assistant":
        raise ValidationDomainError("Only assistant messages can be regenerated.")
    if parse_message_assistant_metadata(target_msg).get("superseded") is True:
        raise ValidationDomainError("Cannot regenerate a message that has already been superseded.")

    prompt_user_idx = next(
        (
            idx
            for idx in range(target_idx - 1, -1, -1)
            if all_msgs[idx].role == "user"
            and not parse_message_assistant_metadata(all_msgs[idx]).get("superseded")
        ),
        None,
    )
    if prompt_user_idx is None:
        raise ValidationDomainError("No active preceding user prompt found for regeneration.")

    prompt_user_msg = all_msgs[prompt_user_idx]
    preceding_active = [
        m for m in all_msgs[:prompt_user_idx] if not parse_message_assistant_metadata(m).get("superseded")
    ]
    to_supersede = [
        m for m in all_msgs[target_idx:] if not parse_message_assistant_metadata(m).get("superseded")
    ]
    history_turns = [(m.role, m.content) for m in preceding_active]

    art = await _generate_turn_artifacts(
        db=db,
        provider=provider,
        organization_id=organization_id,
        project_id=project_id,
        user_id=user_id,
        convo=convo,
        effective_mode=effective_mode,
        question=prompt_user_msg.content,
        history_turns=history_turns,
    )
    validated: AssistantStructuredAnswer = art["validated"]
    pack: EvidencePack = art["pack"]
    citations: list[AssistantCitationRecord] = art["citations"]
    diagnostics: RetrievalDiagnostics = art["diagnostics"]

    metadata_payload = {
        "mode": effective_mode,
        "regenerated_from_message_id": target_msg.id,
        "uncertainty_classification": validated.uncertainty_classification.value,
        "uncertainty_label": art["uncertainty_label"],
        "abstained": validated.abstained,
        "abstention_reason": validated.abstention_reason,
        "claims": [c.model_dump() for c in validated.claims],
        "follow_up_questions": validated.follow_up_questions,
        "provider": art["used_provider"],
        "model": art["used_model"],
        "prompt_version": art["used_prompt_version"],
        "request_id": art["request_id"],
        "retrieval_count": len(pack.items),
        "diagnostics": diagnostics.model_dump(),
    }
    assistant_msg = Message(
        organization_id=organization_id,
        project_id=project_id,
        conversation_id=convo.id,
        author_user_id=None,
        role="assistant",
        content=validated.answer,
        citations_json=json.dumps([c.model_dump() for c in citations]),
        uncertainty_note=art["uncertainty_note"],
        assistant_metadata_json=json.dumps(metadata_payload),
        idempotency_key=clean_idem,
    )
    convo.updated_at = utc_now()
    with db.begin_nested():
        _mark_messages_superseded(to_supersede, reason="regenerate")
        record_assistant_usage(
            db,
            organization_id=organization_id,
            project_id=project_id,
            user_id=user_id,
            conversation_id=convo.id,
            provider=art["used_provider"],
            model=art["used_model"],
            prompt_version=art["used_prompt_version"],
            operation_type=art["used_operation_type"],
            input_tokens=art["in_toks"],
            output_tokens=art["out_toks"],
            latency_ms=art["latency_ms"],
            status=art["usage_status"],
        )
        db.add(assistant_msg)
        db.flush()

    return AssistantTurnResult(
        conversation=convo,
        assistant_message=assistant_msg,
        hits=_pack_to_hits(pack),
        citations=citations,
        claims=validated.claims,
        uncertainty_classification=validated.uncertainty_classification,
        uncertainty_label=art["uncertainty_label"],
        abstained=validated.abstained,
        abstention_reason=validated.abstention_reason,
        follow_up_questions=validated.follow_up_questions,
        provider=art["used_provider"],
        model=art["used_model"],
        prompt_version=art["used_prompt_version"],
        diagnostics=diagnostics,
        mode=effective_mode,
        request_id=art["request_id"],
        idempotent_replay=False,
    )
