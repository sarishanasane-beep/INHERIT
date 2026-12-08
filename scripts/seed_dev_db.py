"""Local development seed script creating a synthetic organization, project, and records."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.app.core.config import get_settings  # noqa: E402
from backend.app.db.base import Base  # noqa: E402
from backend.app.db.session import create_db_engine, create_session_factory, tenant_transaction  # noqa: E402
from backend.app.models.collaboration import Task  # noqa: E402
from backend.app.models.knowledge import OpenQuestion, SourceRecordModel, TechnicalDecision  # noqa: E402
from backend.app.models.tenancy import (  # noqa: E402
    Organization,
    OrganizationMember,
    Project,
    ProjectMember,
    User,
)


def seed_local_db() -> None:
    """Populate a synthetic local development database idempotently."""
    settings = get_settings()
    engine = create_db_engine(settings.database_url)
    Base.metadata.create_all(bind=engine)
    sf = create_session_factory(engine)

    with sf() as db:
        existing = db.query(Organization).filter_by(slug="pulsebridge-demo").first()
        if existing is not None:
            print("Seed organization 'pulsebridge-demo' already exists.")
            return

        lead = User(
            external_subject="dev:lead@inherit.local",
            email="lead@inherit.local",
            display_name="Project Lead",
        )
        db.add(lead)
        db.flush()

        org = Organization(
            name="PulseBridge Demo Org",
            slug="pulsebridge-demo",
            owner_user_id=lead.id,
        )
        db.add(org)
        db.flush()

        db.add(OrganizationMember(organization_id=org.id, user_id=lead.id, role="org_owner"))
        proj = Project(
            organization_id=org.id,
            name="PulseBridge Telemetry Gateway",
            slug="pulsebridge-gateway",
            description="Synthetic demo project for local INHERIT continuity testing.",
            tech_stack="Python, FastAPI, React, PostgreSQL",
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
            Task(
                organization_id=org.id,
                project_id=proj.id,
                title="Complete dead-letter replay deduplication",
                description="Idempotency key validation against sink remains unfinished.",
                status="in_progress",
                priority="high",
                assignee_user_id=lead.id,
                creator_user_id=lead.id,
            )
        )
        db.add(
            TechnicalDecision(
                organization_id=org.id,
                project_id=proj.id,
                title="ADR-001: Reject malformed payloads at HTTP ingress",
                context="Edge firmware occasionally sends truncated payloads.",
                problem="Downstream analytics cannot roll back partial intervals.",
                chosen_solution="Return HTTP 400 at ingress before buffering.",
                rationale="Prevents corrupted interval state.",
                status="accepted",
                author_user_id=lead.id,
            )
        )
        db.add(
            OpenQuestion(
                organization_id=org.id,
                project_id=proj.id,
                question="Who owns overnight dead-letter alert triage?",
                description="No secondary maintainer confirmed yet.",
                status="open",
                priority="high",
            )
        )
        db.add(
            SourceRecordModel(
                organization_id=org.id,
                project_id=proj.id,
                source_type="overview",
                title="Project Overview",
                content=(
                    "PulseBridge Telemetry Gateway collects edge sensor heartbeats over HTTPS, "
                    "validates per-device HMAC signatures, and forwards normalized batches."
                ),
                version="1.0",
            )
        )
        db.commit()
        print(f"Seeded org={org.slug} project={proj.slug}")


if __name__ == "__main__":
    seed_local_db()
