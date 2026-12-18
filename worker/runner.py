"""Tenant-aware background job processor with bounded retries, idempotency, and correlation logging."""

from __future__ import annotations

import asyncio
import json
import logging
import signal
import time

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from backend.app.ai.providers.factory import build_ai_provider
from backend.app.core.config import Settings, get_settings
from backend.app.core.logging import configure_logging
from backend.app.core.metrics import metrics_registry
from backend.app.db.base import utc_now
from backend.app.db.session import create_db_engine, create_session_factory, tenant_transaction
from backend.app.integrations.storage import build_object_storage
from backend.app.models.operations import BackgroundJob
from backend.app.models.tenancy import Organization, Project, ProjectMember
from backend.app.security.rbac import PROJECT_WRITE_ROLES
from backend.app.security.uploads import build_malware_scanner
from backend.app.services.document_service import (
    ingest_stored_document_version,
    run_document_version_scan,
)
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


def retry_tenant_job(
    db: Session,
    organization_id: str,
    job_id: str,
) -> BackgroundJob | None:
    """Schedule a failed or cancelled tenant job for bounded retry without crossing tenants."""
    job = db.scalar(
        select(BackgroundJob).where(
            BackgroundJob.id == job_id,
            BackgroundJob.organization_id == organization_id,
        )
    )
    if job is None:
        return None
    if job.status in {"failed", "cancelled"}:
        if job.attempt_count >= job.max_attempts:
            job.max_attempts = job.attempt_count + 1
        job.status = "retry_scheduled"
        job.completed_at = None
        job.error_category = None
        job.safe_error_message = None
    return job


def process_single_job(
    session_factory: sessionmaker[Session],
    job_id: str,
    organization_id: str,
    *,
    settings: Settings | None = None,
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
        if job.status in {"succeeded", "cancelled", "failed", "running"}:
            return job.status
        if job.attempt_count >= job.max_attempts:
            job.status = "failed"
            job.error_category = "max_attempts_exceeded"
            job.safe_error_message = "Job exceeded bounded retry limit."
            return "failed"

        claimed_at = utc_now()
        claim_result = db.execute(
            update(BackgroundJob)
            .where(
                BackgroundJob.id == job_id,
                BackgroundJob.organization_id == organization_id,
                BackgroundJob.status.in_(("queued", "retry_scheduled")),
                BackgroundJob.attempt_count < BackgroundJob.max_attempts,
            )
            .values(
                status="running",
                attempt_count=BackgroundJob.attempt_count + 1,
                started_at=claimed_at,
            )
        )
        if claim_result.rowcount != 1:
            db.refresh(job)
            return job.status
        db.flush()
        db.refresh(job)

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

        deferred_scan_retry = False
        terminal_parse_failure = False
        terminal_parse_message: str | None = None
        try:
            # Isolate domain writes in a SAVEPOINT so mid-job crashes roll back cleanly
            # while still recording attempt_count and failure metadata on the job row.
            with db.begin_nested():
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
                elif job.job_type == "ingest_document_version":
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
                    document_id = str(payload.get("document_id", "")).strip()
                    version_number = int(payload.get("version_number", 0))
                    if not actor_user_id or not document_id or version_number < 1:
                        raise ValueError("Ingestion job missing actor_user_id, document_id, or version_number.")
                    member = db.scalar(
                        select(ProjectMember).where(
                            ProjectMember.organization_id == job.organization_id,
                            ProjectMember.project_id == job.project_id,
                            ProjectMember.user_id == actor_user_id,
                        )
                    )
                    if member is None or member.role not in PROJECT_WRITE_ROLES:
                        raise PermissionError("Actor no longer holds project write access.")
                    cfg = settings or get_settings()
                    _, version, source, _ = ingest_stored_document_version(
                        db=db,
                        storage=build_object_storage(cfg),
                        organization_id=job.organization_id,
                        project_id=job.project_id,
                        document_id=document_id,
                        version_number=version_number,
                        actor_user_id=actor_user_id,
                        force_reprocess=bool(payload.get("force_reprocess", False)),
                    )
                    if version.parse_status == "failed":
                        terminal_parse_failure = True
                        terminal_parse_message = version.ingestion_error or "Document parsing failed."
                    elif version.parse_status == "parsed" and bool(payload.get("auto_extract", False)):
                        provider = build_ai_provider(cfg)
                        asyncio.run(
                            extract_claims_from_source(
                                db=db,
                                provider=provider,
                                organization_id=job.organization_id,
                                project_id=job.project_id,
                                source_id=source.id,
                                actor_user_id=actor_user_id,
                            )
                        )
                elif job.job_type == "scan_document_version":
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
                    document_id = str(payload.get("document_id", "")).strip()
                    version_number = int(payload.get("version_number", 0))
                    if not actor_user_id or not document_id or version_number < 1:
                        raise ValueError("Scan job missing actor_user_id, document_id, or version_number.")
                    member = db.scalar(
                        select(ProjectMember).where(
                            ProjectMember.organization_id == job.organization_id,
                            ProjectMember.project_id == job.project_id,
                            ProjectMember.user_id == actor_user_id,
                        )
                    )
                    if member is None or member.role not in PROJECT_WRITE_ROLES:
                        raise PermissionError("Actor no longer holds project write access.")
                    cfg = settings or get_settings()
                    scanned = run_document_version_scan(
                        db=db,
                        storage=build_object_storage(cfg),
                        organization_id=job.organization_id,
                        project_id=job.project_id,
                        document_id=document_id,
                        version_number=version_number,
                        scanner=build_malware_scanner(cfg),
                        actor_user_id=actor_user_id,
                        is_retry=bool(payload.get("is_retry", False)) or job.attempt_count > 1,
                    )
                    if scanned.scan_status == "scan_failed":
                        deferred_scan_retry = True
                elif job.job_type == "sync_github_repository":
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
                    repository_id = str(payload.get("repository_id", "")).strip()
                    sync_run_id = str(payload.get("sync_run_id", "")).strip() or None
                    if not actor_user_id or not repository_id:
                        raise ValueError("GitHub sync job missing actor_user_id or repository_id.")
                    member = db.scalar(
                        select(ProjectMember).where(
                            ProjectMember.organization_id == job.organization_id,
                            ProjectMember.project_id == job.project_id,
                            ProjectMember.user_id == actor_user_id,
                        )
                    )
                    if member is None or member.role not in PROJECT_WRITE_ROLES:
                        raise PermissionError("Actor no longer holds project write access.")
                    from backend.app.services.github_sync_service import execute_repository_sync

                    cfg = settings or get_settings()
                    sync_run = execute_repository_sync(
                        db=db,
                        organization_id=job.organization_id,
                        project_id=job.project_id,
                        repository_id=repository_id,
                        actor_user_id=actor_user_id,
                        sync_run_id=sync_run_id,
                        settings=cfg,
                    )
                    if sync_run.status == "failed":
                        if sync_run.error_category in {"rate_limited", "integration_unavailable"}:
                            deferred_scan_retry = True
                        else:
                            terminal_parse_failure = True
                            terminal_parse_message = sync_run.error_message or "GitHub repository synchronization failed."
                elif job.job_type == "generate_handover_pack":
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
                    handover_id = str(payload.get("handover_id", "")).strip()
                    if not actor_user_id or not handover_id:
                        raise ValueError("Handover generation job missing actor_user_id or handover_id.")
                    member = db.scalar(
                        select(ProjectMember).where(
                            ProjectMember.organization_id == job.organization_id,
                            ProjectMember.project_id == job.project_id,
                            ProjectMember.user_id == actor_user_id,
                        )
                    )
                    if member is None or member.role not in PROJECT_WRITE_ROLES:
                        raise PermissionError("Actor no longer holds project write access.")
                    from backend.app.services.handover_service import regenerate_handover_pack

                    regenerate_handover_pack(
                        db=db,
                        organization_id=job.organization_id,
                        project_id=job.project_id,
                        handover_id=handover_id,
                        actor_user_id=actor_user_id,
                    )
                elif job.job_type == "check_expiring_handover_grants":
                    from backend.app.services.handover_service import check_and_notify_expiring_grants

                    check_and_notify_expiring_grants(
                        db=db,
                        organization_id=job.organization_id,
                        project_id=job.project_id,
                    )
                elif job.job_type == "evaluate_project_intelligence":
                    from backend.app.services.alert_engine import evaluate_proactive_alerts
                    from backend.app.services.recommendation_engine import generate_project_recommendations
                    from backend.app.services.risk_engine import evaluate_project_risks

                    if not job.project_id:
                        raise ValueError("evaluate_project_intelligence requires project_id.")
                    evaluate_project_risks(
                        db,
                        organization_id=job.organization_id,
                        project_id=job.project_id,
                    )
                    generate_project_recommendations(
                        db,
                        organization_id=job.organization_id,
                        project_id=job.project_id,
                    )
                    evaluate_proactive_alerts(
                        db,
                        organization_id=job.organization_id,
                        project_id=job.project_id,
                    )
                else:
                    raise ValueError(f"Unsupported job_type '{job.job_type}'.")

            if terminal_parse_failure:
                job.error_category = "DocumentParseError"
                job.safe_error_message = (terminal_parse_message or "Document parsing failed.")[:500]
                job.status = "failed"
                job.completed_at = utc_now()
                metrics_registry.increment("worker_jobs_failed_total")
            elif deferred_scan_retry:
                job.error_category = "MalwareScannerUnavailable"
                if job.attempt_count < job.max_attempts:
                    job.status = "retry_scheduled"
                    job.safe_error_message = "Malware scan failed closed; retry scheduled."
                else:
                    job.status = "failed"
                    job.safe_error_message = "Malware scan failed closed after maximum retry attempts."
                job.completed_at = utc_now()
                metrics_registry.increment("worker_jobs_failed_total")
            else:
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
    settings: Settings | None = None,
) -> str | None:
    """Poll queued/retryable jobs per tenant without bypassing PostgreSQL RLS."""
    with session_factory() as db:
        org_ids = list(db.scalars(select(Organization.id).order_by(Organization.created_at.asc())))

    now_dt = utc_now()
    for org_id in org_ids:
        next_job_id: str | None = None
        with tenant_transaction(session_factory, org_id) as db:
            stmt = (
                select(BackgroundJob)
                .where(
                    BackgroundJob.organization_id == org_id,
                    BackgroundJob.status.in_(("queued", "retry_scheduled")),
                    BackgroundJob.attempt_count < BackgroundJob.max_attempts,
                )
                .order_by(BackgroundJob.created_at.asc())
                .limit(10)
            )
            if db.bind is not None and db.bind.dialect.name == "postgresql":
                stmt = stmt.with_for_update(skip_locked=True)
            candidates = list(db.scalars(stmt).all())
            for candidate in candidates:
                if _is_retry_eligible(
                    candidate,
                    now_dt,
                    retry_backoff_base_seconds=retry_backoff_base_seconds,
                ):
                    next_job_id = candidate.id
                    break
        if next_job_id is not None:
            return process_single_job(session_factory, next_job_id, org_id, settings=settings)
    return None


def run_worker_loop(
    session_factory: sessionmaker[Session] | None = None,
    *,
    poll_interval_seconds: float | None = None,
    max_iterations: int | None = None,
) -> int:
    """Run the tenant-safe worker loop until SIGTERM/SIGINT or max_iterations."""
    settings = get_settings()
    configure_logging(settings.inherit_log_level)
    effective_poll_interval = (
        settings.worker_poll_interval_seconds
        if poll_interval_seconds is None
        else poll_interval_seconds
    )
    created_engine = None
    if session_factory is None:
        created_engine = create_db_engine(settings.database_url, settings=settings)
        session_factory = create_session_factory(created_engine)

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
    try:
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
            time.sleep(effective_poll_interval)
    finally:
        if created_engine is not None:
            created_engine.dispose()

    logger.info("worker_stopped", extra={"extra_fields": {"processed": processed}})
    return processed


if __name__ == "__main__":
    run_worker_loop()
