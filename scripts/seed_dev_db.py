"""Local development seed script creating the synthetic PulseBridge Telemetry Gateway demo."""

from __future__ import annotations

import json
import sys
from datetime import timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.app.core.config import get_settings  # noqa: E402
from backend.app.db.base import Base, utc_now  # noqa: E402
from backend.app.db.session import create_db_engine, create_session_factory  # noqa: E402
from backend.app.integrations.storage import build_object_storage  # noqa: E402
from backend.app.models.collaboration import (  # noqa: E402
    Conversation,
    Message,
    Task,
    TaskDependency,
    TaskHistory,
)
from backend.app.models.knowledge import (  # noqa: E402
    CodeComponent,
    CodeRelationship,
    CorrectionRequest,
    KnowledgeFact,
    OpenQuestion,
    SourceRecordModel,
    TechnicalDecision,
)
from backend.app.models.tenancy import (  # noqa: E402
    Organization,
    OrganizationMember,
    Project,
    ProjectMember,
    User,
)
from backend.app.services.document_service import upload_project_document  # noqa: E402
from backend.app.services.handover_service import (  # noqa: E402
    build_or_refresh_member_card,
    create_handover_with_initial_version,
)


def _get_or_create_user(db, email: str, display_name: str) -> User:
    user = db.query(User).filter_by(email=email).first()
    if user is None:
        user = User(
            external_subject=f"dev:{email}",
            email=email,
            display_name=display_name,
        )
        db.add(user)
        db.flush()
    return user


def seed_local_db() -> None:
    """Populate the synthetic PulseBridge Telemetry Gateway demo workspace idempotently."""
    settings = get_settings()
    engine = create_db_engine(settings.database_url)
    Base.metadata.create_all(bind=engine)
    sf = create_session_factory(engine)
    storage = build_object_storage()

    with sf() as db:
        existing = db.query(Organization).filter_by(slug="pulsebridge-demo").first()
        if existing is not None:
            print("Seed organization 'pulsebridge-demo' already exists.")
            return

        lead = _get_or_create_user(db, "lead@inherit.local", "Project Lead (Asha)")
        departing = _get_or_create_user(db, "departing@inherit.local", "Departing Engineer (Rohan)")
        incoming = _get_or_create_user(db, "incoming@inherit.local", "Incoming Engineer (Meera)")

        org = Organization(
            name="PulseBridge Demo Org",
            slug="pulsebridge-demo",
            owner_user_id=lead.id,
        )
        db.add(org)
        db.flush()

        db.add(OrganizationMember(organization_id=org.id, user_id=lead.id, role="org_owner"))
        db.add(OrganizationMember(organization_id=org.id, user_id=departing.id, role="org_member"))
        db.add(OrganizationMember(organization_id=org.id, user_id=incoming.id, role="org_member"))

        proj = Project(
            organization_id=org.id,
            name="PulseBridge Telemetry Gateway",
            slug="pulsebridge-gateway",
            description=(
                "Edge sensor telemetry ingestion gateway validating HMAC signatures, "
                "normalizing intervals, and flushing idempotent batches to downstream sinks."
            ),
            goals="Achieve deterministic replay recovery and zero silent drop of edge frames.",
            tech_stack="Python 3.12, FastAPI, React, TypeScript, SQLAlchemy, PostgreSQL",
            status="active",
            created_by_user_id=lead.id,
        )
        db.add(proj)
        db.flush()

        db.add(
            ProjectMember(
                organization_id=org.id,
                project_id=proj.id,
                user_id=lead.id,
                role="project_owner",
            )
        )
        db.add(
            ProjectMember(
                organization_id=org.id,
                project_id=proj.id,
                user_id=departing.id,
                role="member",
            )
        )
        db.add(
            ProjectMember(
                organization_id=org.id,
                project_id=proj.id,
                user_id=incoming.id,
                role="incoming_member",
            )
        )
        db.flush()

        # Tasks + dependency + history
        t_dep_target = Task(
            organization_id=org.id,
            project_id=proj.id,
            title="Verify downstream warehouse partition key contract",
            description="Confirm composite (device_id, bucket_utc) unique index on sink.",
            status="in_progress",
            priority="medium",
            assignee_user_id=lead.id,
            creator_user_id=lead.id,
            due_date=utc_now() + timedelta(days=4),
        )
        t_replay = Task(
            organization_id=org.id,
            project_id=proj.id,
            title="Complete dead-letter replay deduplication",
            description="Idempotency key validation against sink remains unfinished in replay worker.",
            status="in_progress",
            priority="high",
            assignee_user_id=departing.id,
            creator_user_id=lead.id,
            due_date=utc_now() + timedelta(days=7),
        )
        t_hmac = Task(
            organization_id=org.id,
            project_id=proj.id,
            title="Rotate staging HMAC signing secret after audit",
            description="Dual-key overlap window required before retiring Q3 device secret.",
            status="blocked",
            priority="urgent",
            assignee_user_id=departing.id,
            creator_user_id=departing.id,
            due_date=utc_now() + timedelta(days=2),
        )
        db.add_all([t_dep_target, t_replay, t_hmac])
        db.flush()

        db.add(
            TaskDependency(
                organization_id=org.id,
                project_id=proj.id,
                task_id=t_replay.id,
                depends_on_task_id=t_dep_target.id,
            )
        )
        db.add_all(
            [
                TaskHistory(
                    organization_id=org.id,
                    project_id=proj.id,
                    task_id=t_replay.id,
                    actor_user_id=lead.id,
                    field_name="created",
                    old_value=None,
                    new_value="to_do",
                ),
                TaskHistory(
                    organization_id=org.id,
                    project_id=proj.id,
                    task_id=t_replay.id,
                    actor_user_id=departing.id,
                    field_name="status",
                    old_value="to_do",
                    new_value="in_progress",
                ),
            ]
        )

        # Uploaded documents + SourceRecords
        arch_text = (
            "# PulseBridge Architecture Overview\n\n"
            "PulseBridge Telemetry Gateway collects edge sensor heartbeats over HTTPS, "
            "validates per-device HMAC-SHA256 signatures at the ingress layer, and "
            "forwards normalized 500-event batches to the downstream sink.\n"
        )
        runbook_text = (
            "# Dead-Letter Replay Runbook\n\n"
            "Dead-letter replay worker runs every 15 minutes with batch timeout 30 seconds. "
            "Never flush batches larger than 500 events because edge firmware retries every 60 seconds.\n"
        )
        _, _, src_arch = upload_project_document(
            db=db,
            storage=storage,
            organization_id=org.id,
            project_id=proj.id,
            user_id=departing.id,
            filename="architecture-overview.md",
            content_type="text/markdown",
            data=arch_text.encode("utf-8"),
            title="Architecture Overview",
            description="Core ingestion and HMAC validation flow.",
            document_type="overview",
        )
        _, _, src_runbook = upload_project_document(
            db=db,
            storage=storage,
            organization_id=org.id,
            project_id=proj.id,
            user_id=departing.id,
            filename="replay-runbook.md",
            content_type="text/markdown",
            data=runbook_text.encode("utf-8"),
            title="Dead-Letter Replay Runbook",
            description="Operational steps for failed batch recovery.",
            document_type="technical_doc",
        )

        # Contradictory operational note
        src_contradiction = SourceRecordModel(
            organization_id=org.id,
            project_id=proj.id,
            source_type="document",
            title="Legacy Ops Note: Replay Timeout",
            content="Outdated note claims dead-letter replay worker uses a 120 second timeout and 2000-event batches.",
            version="0.9",
            origin="observed_in_record",
        )
        db.add(src_contradiction)
        db.flush()

        # Technical decisions
        d1 = TechnicalDecision(
            organization_id=org.id,
            project_id=proj.id,
            title="ADR-001: Reject malformed payloads at HTTP ingress",
            context="Edge firmware occasionally sends truncated JSON frames during brownouts.",
            problem="Downstream analytics cannot roll back partial 15-minute intervals.",
            alternatives_json=json.dumps(["Quarantine in Kafka", "Drop silently at edge"]),
            chosen_solution="Return HTTP 400 at ingress before buffering.",
            rationale="Prevents corrupted interval state and signals firmware retry immediately.",
            consequences="Firmware must retain unacknowledged frames for one retry cycle.",
            status="accepted",
            author_user_id=departing.id,
            supporting_source_ids_json=json.dumps([src_arch.id]),
        )
        d2 = TechnicalDecision(
            organization_id=org.id,
            project_id=proj.id,
            title="ADR-002: Cap downstream batch flush at 500 events",
            context="Sink transactions time out above 500 rows per upsert.",
            problem="Large replay bursts stall queue drain.",
            alternatives_json=json.dumps(["2000-event chunks", "Single-row inserts"]),
            chosen_solution="Limit replay and live flush size to 500 events.",
            rationale="Keeps p95 sink write latency predictable under replay load.",
            consequences="Requires bounded worker concurrency during catch-up.",
            status="proposed",
            author_user_id=lead.id,
            supporting_source_ids_json=json.dumps([src_runbook.id]),
        )
        db.add_all([d1, d2])

        # Open questions
        db.add_all(
            [
                OpenQuestion(
                    organization_id=org.id,
                    project_id=proj.id,
                    question="Who owns overnight dead-letter alert triage after Rohan's handover?",
                    description="No secondary maintainer confirmed yet for 00:00-06:00 UTC alerts.",
                    status="open",
                    priority="high",
                    assigned_user_id=lead.id,
                    supporting_source_ids_json=json.dumps([src_runbook.id]),
                ),
                OpenQuestion(
                    organization_id=org.id,
                    project_id=proj.id,
                    question="Can legacy MQTT v3 bridges share the Q4 HMAC secret rotation?",
                    description="Three pilot gateways may still require single-key mode.",
                    status="in_progress",
                    priority="medium",
                    assigned_user_id=departing.id,
                    supporting_source_ids_json=json.dumps([src_arch.id]),
                ),
            ]
        )

        # Knowledge Facts: valid, contradicted, and derived
        f_valid = KnowledgeFact(
            organization_id=org.id,
            project_id=proj.id,
            record_kind="extracted",
            claim_type="architecture",
            claim_text=(
                "PulseBridge Telemetry Gateway validates per-device HMAC-SHA256 signatures "
                "at the ingress layer before forwarding normalized 500-event batches."
            ),
            origin="ai_extracted",
            validation_status="source_verified",
            review_status="verified_by_member",
            source_ids_json=json.dumps([src_arch.id]),
            supporting_text=(
                "validates per-device HMAC-SHA256 signatures at the ingress layer, and "
                "forwards normalized 500-event batches to the downstream sink."
            ),
            model_id="seed-deterministic-v1",
            semantic_support_assessed=True,
        )
        f_contradicted = KnowledgeFact(
            organization_id=org.id,
            project_id=proj.id,
            record_kind="extracted",
            claim_type="system_behavior",
            claim_text="Legacy Ops Note claims dead-letter replay worker uses a 120 second timeout and 2000-event batches.",
            origin="ai_extracted",
            validation_status="contradicted",
            review_status="flagged",
            source_ids_json=json.dumps([src_contradiction.id, src_runbook.id]),
            supporting_text="Dead-letter replay worker runs every 15 minutes with batch timeout 30 seconds.",
            model_id="seed-deterministic-v1",
            semantic_support_assessed=True,
        )
        db.add_all([f_valid, f_contradicted])
        db.flush()

        f_derived = KnowledgeFact(
            organization_id=org.id,
            project_id=proj.id,
            record_kind="derived",
            claim_type="risk",
            claim_text="Derived synthesis: Batch size configuration discrepancy must be reconciled before automated replay runs unattended.",
            origin="ai_derived",
            validation_status="model_derived_not_source_verified",
            review_status="pending",
            source_ids_json=json.dumps([src_runbook.id, src_contradiction.id]),
            supporting_fact_ids_json=json.dumps([f_valid.id, f_contradicted.id]),
            supporting_text="Dead-letter replay worker runs every 15 minutes with batch timeout 30 seconds.",
            derivation_description="Derived across Architecture Overview, Replay Runbook, and Legacy Ops Note.",
            model_id="seed-deterministic-v1",
            semantic_support_assessed=False,
        )
        db.add(f_derived)
        db.flush()

        db.add(
            CorrectionRequest(
                organization_id=org.id,
                project_id=proj.id,
                fact_id=f_contradicted.id,
                requested_by_user_id=departing.id,
                original_claim_snapshot=f_contradicted.claim_text,
                reason="Supersedes pre-v1.0 staging note; production worker uses 30s timeout and 500-event cap.",
                suggested_correction="Dead-letter replay worker runs every 15 minutes with batch timeout 30 seconds and a 500-event batch cap.",
                status="pending",
            )
        )

        # Code Map components + relationships
        c_ingress = CodeComponent(
            organization_id=org.id,
            project_id=proj.id,
            name="Ingress API",
            component_type="api_route",
            repo_path="gateway/api/ingress.py",
            description="Validates telemetry JSON schema and dispatches signature verification.",
            owner_user_id=lead.id,
            source_ref=src_arch.id,
        )
        c_hmac = CodeComponent(
            organization_id=org.id,
            project_id=proj.id,
            name="HMAC Verifier",
            component_type="module",
            repo_path="gateway/security/hmac_verifier.py",
            description="Verifies per-device HMAC-SHA256 headers with dual-key rotation support.",
            owner_user_id=departing.id,
            source_ref=src_arch.id,
        )
        c_worker = CodeComponent(
            organization_id=org.id,
            project_id=proj.id,
            name="Dead-Letter Replay Worker",
            component_type="worker",
            repo_path="gateway/workers/dlq_replay.py",
            description="Replays failed batches in 500-event chunks with pending sink deduplication.",
            owner_user_id=departing.id,
            source_ref=src_runbook.id,
        )
        c_store = CodeComponent(
            organization_id=org.id,
            project_id=proj.id,
            name="Batch Sink Store",
            component_type="model",
            repo_path="gateway/storage/batch_sink.py",
            description="Persists idempotent telemetry intervals keyed by (device_id, bucket_utc).",
            owner_user_id=lead.id,
            source_ref=src_arch.id,
        )
        db.add_all([c_ingress, c_hmac, c_worker, c_store])
        db.flush()

        db.add_all(
            [
                CodeRelationship(
                    organization_id=org.id,
                    project_id=proj.id,
                    source_component_id=c_ingress.id,
                    target_component_id=c_hmac.id,
                    relationship_type="calls",
                    evidence_source_id=src_arch.id,
                ),
                CodeRelationship(
                    organization_id=org.id,
                    project_id=proj.id,
                    source_component_id=c_worker.id,
                    target_component_id=c_store.id,
                    relationship_type="writes",
                    evidence_source_id=src_runbook.id,
                ),
            ]
        )

        # Shared continuity conversation
        convo = Conversation(
            organization_id=org.id,
            project_id=proj.id,
            title="Q4 Telemetry Handover Coordination",
            visibility="project_shared",
            owner_user_id=lead.id,
        )
        db.add(convo)
        db.flush()
        db.add(
            Message(
                organization_id=org.id,
                project_id=proj.id,
                conversation_id=convo.id,
                author_user_id=departing.id,
                role="user",
                content=(
                    "Uploaded latest Architecture Overview and Replay Runbook. "
                    "Dead-letter deduplication still awaits the warehouse composite key check."
                ),
            )
        )

        # Build Departing Member Knowledge Card and initial Draft Handover
        build_or_refresh_member_card(db, org.id, proj.id, departing.id)
        create_handover_with_initial_version(
            db=db,
            organization_id=org.id,
            project_id=proj.id,
            departing_user_id=departing.id,
            created_by_user_id=lead.id,
            title="Q4 Telemetry Gateway Continuity Handover",
        )

        db.commit()
        print(
            f"Seeded org={org.slug} project={proj.slug} "
            f"(users: lead@inherit.local, departing@inherit.local, incoming@inherit.local)"
        )


if __name__ == "__main__":
    seed_local_db()
