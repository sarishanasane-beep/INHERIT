"""Tenant-aware background job processor with bounded retries, idempotency, and correlation logging."""

from __future__ import annotations

import asyncio
import json
import logging

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from backend.app.ai.providers.factory import build_ai_provider
from backend.app.db.base import utc_now
from backend.app.db.session import tenant_transaction
from backend.app.models.operations import BackgroundJob
from backend.app.models.tenancy import ProjectMember
from backend.app.security.rbac import PROJECT_WRITE_ROLES
from backend.app.services.knowledge_service import extract_claims_from_source

logger = logging.getLogger("inherit.worker")


def enqueue_tenant_job(
    db: Session,
    organization_id: str,
    job_type: str,
    payload: dict,
    project_id: str | None = None,
    idempotency_key: str | None = None,
) -> BackgroundJob:
    """Enqueue an idempotent tenant-scoped background job."""
    if not organization_id or not organization_id.strip():
        raise ValueError("Background jobs require a non-empty organization_id.")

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


def cancel_tenant_job(
    db: Session,
    organization_id: str,
    job_id: str,
) -> BackgroundJob | None:
    """Cancel a queued or retry-scheduled job safely within its tenant."""
    job = db.scalar(
        select(BackgroundJob).where(
            BackgroundJob.id == job_id,
            BackgroundJob.organization_id == organization_id,
        )
    )
    if job is None:
        return None
    if job.status in {"queued", "retry_scheduled"}:
        job.status = "cancelled"
        job.completed_at = utc_now()
    return job


def process_single_job(
    session_factory: sessionmaker[Session],
    job_id: str,
    organization_id: str,
) -> str:
    """Execute one queued job inside an explicit tenant-local transaction."""
    if not organization_id or not organization_id.strip():
        raise ValueError("organization_id is mandatory for tenant-aware worker execution.")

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

        logger.info(
            "worker_job_started",
            extra={
                "extra_fields": {
                    "job_id": job.id,
                    "organization_id": job.organization_id,
                    "project_id": job.project_id,
                    "job_type": job.job_type,
                    "attempt": job.attempt_count,
                }
            },
        )

        try:
            payload = json.loads(job.payload_json or "{}")
            if job.job_type == "extract_source_knowledge":
                if not job.project_id:
                    raise ValueError("Job missing required project_id.")
                actor_user_id = str(payload.get("actor_user_id", "")).strip()
                source_id = str(payload.get("source_id", "")).strip()
                if not actor_user_id or not source_id:
                    raise ValueError("Job payload missing actor_user_id or source_id.")

                # Re-verify active project write membership at execution time
                member = db.scalar(
                    select(ProjectMember).where(
                        ProjectMember.organization_id == job.organization_id,
                        ProjectMember.project_id == job.project_id,
                        ProjectMember.user_id == actor_user_id,
                    )
                )
                if member is None or member.role not in PROJECT_WRITE_ROLES:
                    raise PermissionError("Actor no longer holds project write access.")

                provider = build_ai_provider()
                asyncio.run(
                    extract_claims_from_source(
                        db=db,
                        provider=provider,
                        organization_id=job.organization_id,
                        project_id=job.project_id,
                        source_id=source_id,
                        actor_user_id=actor_user_id,
                    )
                )
            else:
                raise ValueError(f"Unsupported job_type '{job.job_type}'.")

            job.status = "succeeded"
            job.completed_at = utc_now()
            job.error_category = None
            job.safe_error_message = None
        except PermissionError:
            job.error_category = "PermissionError"
            job.safe_error_message = "Actor authorization revoked before job execution."
            job.status = "failed"
            job.completed_at = utc_now()
        except ValueError:
            job.error_category = "ValueError"
            job.safe_error_message = "Invalid or unsupported background job specification."
            job.status = "failed"
            job.completed_at = utc_now()
        except Exception as exc:
            job.error_category = type(exc).__name__
            job.safe_error_message = "Background job execution failed safely."
            job.status = "retry_scheduled" if job.attempt_count < job.max_attempts else "failed"
            job.completed_at = utc_now()

        logger.info(
            "worker_job_finished",
            extra={
                "extra_fields": {
                    "job_id": job.id,
                    "organization_id": job.organization_id,
                    "status": job.status,
                    "error_category": job.error_category,
                }
            },
        )
        return job.status
