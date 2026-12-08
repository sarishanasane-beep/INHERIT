"""Tenant-aware background job processor with bounded retries and idempotency."""

from __future__ import annotations

import asyncio
import json

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from backend.app.ai.providers.factory import build_ai_provider
from backend.app.db.base import utc_now
from backend.app.db.session import tenant_transaction
from backend.app.models.operations import BackgroundJob
from backend.app.services.knowledge_service import extract_claims_from_source


def enqueue_tenant_job(
    db: Session,
    organization_id: str,
    job_type: str,
    payload: dict,
    project_id: str | None = None,
    idempotency_key: str | None = None,
) -> BackgroundJob:
    """Enqueue an idempotent tenant-scoped background job."""
    if idempotency_key:
        existing = db.scalar(
            select(BackgroundJob).where(
                BackgroundJob.organization_id == organization_id,
                BackgroundJob.idempotency_key == idempotency_key,
            )
        )
        if existing is not None:
            return existing

    job = BackgroundJob(
        organization_id=organization_id,
        project_id=project_id,
        job_type=job_type,
        status="queued",
        payload_json=json.dumps(payload),
        idempotency_key=idempotency_key,
    )
    db.add(job)
    db.flush()
    return job


def process_single_job(session_factory: sessionmaker[Session], job_id: str, organization_id: str) -> str:
    """Execute one queued job inside an explicit tenant-local transaction."""
    with tenant_transaction(session_factory, organization_id) as db:
        job = db.scalar(
            select(BackgroundJob).where(
                BackgroundJob.id == job_id,
                BackgroundJob.organization_id == organization_id,
            )
        )
        if job is None:
            return "not_found"
        if job.status in {"succeeded", "cancelled"}:
            return job.status
        if job.attempt_count >= job.max_attempts:
            job.status = "failed"
            job.error_category = "max_attempts_exceeded"
            job.safe_error_message = "Job exceeded bounded retry limit."
            return "failed"

        job.status = "running"
        job.attempt_count += 1
        job.started_at = utc_now()
        db.flush()

        try:
            payload = json.loads(job.payload_json or "{}")
            if job.job_type == "extract_source_knowledge":
                if not job.project_id:
                    raise ValueError("Job missing required project_id.")
                provider = build_ai_provider()
                asyncio.run(
                    extract_claims_from_source(
                        db=db,
                        provider=provider,
                        organization_id=job.organization_id,
                        project_id=job.project_id,
                        source_id=str(payload["source_id"]),
                        actor_user_id=str(payload["actor_user_id"]),
                    )
                )
            job.status = "succeeded"
            job.completed_at = utc_now()
            job.error_category = None
            job.safe_error_message = None
        except Exception as exc:
            job.error_category = type(exc).__name__
            job.safe_error_message = "Background job execution failed safely."
            job.status = "retry_scheduled" if job.attempt_count < job.max_attempts else "failed"
            job.completed_at = utc_now()
        return job.status
