"""Tenant-aware background job processor with bounded retries, idempotency, and correlation logging."""

from __future__ import annotations

import asyncio
import json
import logging
import signal
import time

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from backend.app.ai.providers.factory import build_ai_provider
from backend.app.core.config import get_settings
from backend.app.core.logging import configure_logging
from backend.app.core.metrics import metrics_registry
from backend.app.db.base import utc_now
from backend.app.db.session import create_db_engine, create_session_factory, tenant_transaction
from backend.app.models.operations import BackgroundJob
from backend.app.models.tenancy import Organization, Project, ProjectMember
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
                project = db.scalar(
                    select(Project).where(
                        Project.organization_id == job.organization_id,
                        Project.id == job.project_id,
                    )
                )
                if project is None or project.status != "active":
                    raise ValueError("Target project is missing or inactive.")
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
            metrics_registry.increment("worker_jobs_succeeded_total")
        except PermissionError:
            job.error_category = "PermissionError"
            job.safe_error_message = "Actor authorization revoked before job execution."
            job.status = "failed"
            job.completed_at = utc_now()
            metrics_registry.increment("worker_jobs_failed_total")
        except ValueError:
            job.error_category = "ValueError"
            job.safe_error_message = "Invalid or unsupported background job specification."
            job.status = "failed"
            job.completed_at = utc_now()
            metrics_registry.increment("worker_jobs_failed_total")
        except Exception as exc:
            job.error_category = type(exc).__name__
            job.safe_error_message = "Background job execution failed safely."
            job.status = "retry_scheduled" if job.attempt_count < job.max_attempts else "failed"
            job.completed_at = utc_now()
            metrics_registry.increment("worker_jobs_failed_total")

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


def compute_retry_backoff_seconds(
    attempt_count: int,
    *,
    base_seconds: float = 2.0,
    max_seconds: float = 300.0,
) -> float:
    """Compute bounded exponential retry delay so failed jobs do not hot-loop."""
    if attempt_count <= 0:
        return 0.0
    return min(max_seconds, base_seconds * (2 ** min(attempt_count - 1, 8)))


def _is_retry_eligible(
    job: BackgroundJob,
    now_dt,
    *,
    retry_backoff_base_seconds: float,
) -> bool:
    if job.status == "queued":
        return True
    if job.status != "retry_scheduled":
        return False
    if job.completed_at is None or retry_backoff_base_seconds <= 0.0:
        return True
    completed_at = job.completed_at
    if completed_at.tzinfo is None:
        completed_at = completed_at.replace(tzinfo=now_dt.tzinfo)
    elapsed = (now_dt - completed_at).total_seconds()
    return elapsed >= compute_retry_backoff_seconds(
        job.attempt_count,
        base_seconds=retry_backoff_base_seconds,
    )


def claim_and_process_next_job(
    session_factory: sessionmaker[Session],
    *,
    retry_backoff_base_seconds: float = 2.0,
) -> str | None:
    """Poll queued/retryable jobs per tenant without bypassing PostgreSQL RLS."""
    with session_factory() as db:
        org_ids = list(db.scalars(select(Organization.id).order_by(Organization.created_at.asc())))

    now_dt = utc_now()
    for org_id in org_ids:
        next_job_id: str | None = None
        with tenant_transaction(session_factory, org_id) as db:
            candidates = list(
                db.scalars(
                    select(BackgroundJob)
                    .where(
                        BackgroundJob.organization_id == org_id,
                        BackgroundJob.status.in_(("queued", "retry_scheduled")),
                        BackgroundJob.attempt_count < BackgroundJob.max_attempts,
                    )
                    .order_by(BackgroundJob.created_at.asc())
                    .limit(10)
                ).all()
            )
            for candidate in candidates:
                if _is_retry_eligible(
                    candidate,
                    now_dt,
                    retry_backoff_base_seconds=retry_backoff_base_seconds,
                ):
                    next_job_id = candidate.id
                    break
        if next_job_id is not None:
            return process_single_job(session_factory, next_job_id, org_id)
    return None


def run_worker_loop(
    session_factory: sessionmaker[Session] | None = None,
    *,
    poll_interval_seconds: float = 2.0,
    max_iterations: int | None = None,
) -> int:
    """Run the tenant-safe worker loop until SIGTERM/SIGINT or max_iterations."""
    settings = get_settings()
    configure_logging(settings.inherit_log_level)
    if session_factory is None:
        engine = create_db_engine(settings.database_url, settings=settings)
        session_factory = create_session_factory(engine)

    stop_requested = False

    def _request_stop(_signum, _frame) -> None:
        nonlocal stop_requested
        stop_requested = True

    try:
        signal.signal(signal.SIGTERM, _request_stop)
        signal.signal(signal.SIGINT, _request_stop)
    except ValueError:
        # Running inside a non-main thread (e.g., pytest); skip process signal hooks.
        pass

    processed = 0
    iterations = 0
    logger.info("worker_started")
    while not stop_requested:
        if max_iterations is not None and iterations >= max_iterations:
            break
        iterations += 1
        outcome = claim_and_process_next_job(session_factory)
        if outcome is not None:
            processed += 1
            continue
        if max_iterations is not None and iterations >= max_iterations:
            break
        time.sleep(poll_interval_seconds)

    logger.info("worker_stopped", extra={"extra_fields": {"processed": processed}})
    return processed


if __name__ == "__main__":
    run_worker_loop()
