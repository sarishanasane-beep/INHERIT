"""Deterministic tests, security checks, migration roundtrip, and 10-fixture benchmark for Knowledge Risk Engine."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.orm import sessionmaker

from backend.app.core.config import Settings
from backend.app.db.base import Base
from backend.app.main import create_app
from backend.app.models.collaboration import Conversation, Message
from backend.app.models.github import (
    ContributionLink,
    ProjectRepository,
    RepositoryChangedFile,
    RepositoryCommit,
)
from backend.app.models.handover import Handover
from backend.app.models.knowledge import (
    CodeComponent,
    CorrectionRequest,
    Document,
    DocumentVersion,
    KnowledgeFact,
    OpenQuestion,
    ProjectRisk,
    SourceRecordModel,
    TechnicalDecision,
)
from backend.app.models.tenancy import Organization, OrganizationMember, Project, ProjectMember, User
from backend.app.models import Task
from backend.app.services.risk_engine import (
    RiskEngineConfig,
    detect_project_risk_candidates,
    evaluate_project_risks,
)


def _setup_app(tmp_path: Path) -> tuple[TestClient, sessionmaker]:
    db_path = tmp_path / "risk_engine.db"
    settings = Settings(
        inherit_env="test",
        database_url=f"sqlite:///{db_path}",
        auth_provider_mode="dev_jwt",
        auth_jwt_secret="test-secret-key-with-sufficient-length-123456",
        local_storage_root=str(tmp_path / "storage"),
        ai_provider_mode="mock",
    )
    app = create_app(settings=settings, init_sqlite_schema=True)
    client = TestClient(app)
    session_factory = app.state.session_factory
    return client, session_factory


def _login(client: TestClient, email: str, role_label: str = "User") -> dict[str, str]:
    resp = client.post(
        "/api/v1/auth/dev-login",
        json={"email": email, "display_name": role_label},
    )
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _seed_org_and_project(
    client: TestClient,
    lead_headers: dict[str, str],
    org_slug: str = "risk-org",
    proj_slug: str = "risk-proj",
) -> tuple[str, str]:
    org_resp = client.post(
        "/api/v1/organizations",
        headers=lead_headers,
        json={"name": f"Org {org_slug}", "slug": org_slug},
    )
    assert org_resp.status_code == 201, org_resp.text
    org_id = org_resp.json()["id"]

    proj_resp = client.post(
        f"/api/v1/organizations/{org_id}/projects",
        headers=lead_headers,
        json={"name": f"Project {proj_slug}", "slug": proj_slug, "description": "Risk engine test project"},
    )
    assert proj_resp.status_code == 201, proj_resp.text
    proj_id = proj_resp.json()["id"]
    return org_id, proj_id


def test_empty_project_emits_only_insufficient_evidence(tmp_path: Path) -> None:
    client, _ = _setup_app(tmp_path)
    lead_headers = _login(client, "lead@example.com", "Lead")
    org_id, proj_id = _seed_org_and_project(client, lead_headers)

    eval_resp = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/risks/evaluate",
        headers=lead_headers,
        json={},
    )
    assert eval_resp.status_code == 200, eval_resp.text
    data = eval_resp.json()
    assert data["open_count"] == 1
    assert len(data["items"]) == 1
    item = data["items"][0]
    assert item["risk_type"] == "insufficient_evidence"
    assert item["evidence_classification"] == "insufficient"
    assert item["category"] == "knowledge_coverage"


def test_all_five_categories_and_auto_resolution(tmp_path: Path) -> None:
    client, session_factory = _setup_app(tmp_path)
    lead_headers = _login(client, "lead2@example.com", "Lead2")
    org_id, proj_id = _seed_org_and_project(client, lead_headers, "org-five", "proj-five")

    now = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
    old_ts = now - timedelta(days=120)

    with session_factory() as db:
        lead_user = db.scalar(select(User).where(User.email == "lead2@example.com"))
        assert lead_user is not None

        # 1. Documentation + Ownership via GitHub repo/commits/changed files
        repo = ProjectRepository(
            id=str(uuid.uuid4()),
            organization_id=org_id,
            project_id=proj_id,
            owner="acme",
            repo_name="core-api",
            full_name="acme/core-api",
            repo_url="https://github.com/acme/core-api",
            default_branch="main",
            visibility="public",
            connection_status="connected",
        )
        db.add(repo)
        db.flush()

        for i in range(4):
            c = RepositoryCommit(
                id=str(uuid.uuid4()),
                organization_id=org_id,
                project_id=proj_id,
                project_repository_id=repo.id,
                sha=f"abc{i:037d}",
                branch="main",
                title="feat: update auth and migration",
                author_login="alice",
                author_name="Alice",
                message="feat: update auth and migration",
                committed_at=now - timedelta(days=i + 1),
            )
            db.add(c)
            db.flush()
            db.add(
                RepositoryChangedFile(
                    id=str(uuid.uuid4()),
                    organization_id=org_id,
                    project_id=proj_id,
                    project_repository_id=repo.id,
                    commit_id=c.id,
                    file_path="backend/migrations/versions/0001_init.py" if i == 0 else "backend/app/security/auth.py",
                    directory_path="backend/migrations/versions" if i == 0 else "backend/app/security",
                    change_status="modified",
                    additions=120 if i == 0 else 60,
                    deletions=50 if i == 0 else 10,
                )
            )

        # 2. Ownership: unassigned active task + unowned CodeComponent + unclear handover ownership
        task = Task(
            id=str(uuid.uuid4()),
            organization_id=org_id,
            project_id=proj_id,
            title="Stabilize auth token rotation",
            status="blocked",
            priority="high",
            assignee_user_id=None,
            creator_user_id=lead_user.id,
        )
        db.add(task)

        comp = CodeComponent(
            id=str(uuid.uuid4()),
            organization_id=org_id,
            project_id=proj_id,
            name="Billing Engine",
            component_type="service",
            repo_path="backend/app/billing",
            owner_user_id=None,
        )
        db.add(comp)

        ho = Handover(
            id=str(uuid.uuid4()),
            organization_id=org_id,
            project_id=proj_id,
            title="Q4 Backend Handover",
            handover_reason="Role transition",
            departing_user_id=lead_user.id,
            incoming_user_id=None,
            status="draft",
            created_by_user_id=lead_user.id,
        )
        db.add(ho)

        # 3. Knowledge coverage + Freshness: decision without sources + stale decision + open question + stale doc
        dec = TechnicalDecision(
            id=str(uuid.uuid4()),
            organization_id=org_id,
            project_id=proj_id,
            title="Use PostgreSQL RLS",
            context="Multi-tenant SaaS",
            problem="Prevent cross-tenant leakage",
            chosen_solution="PostgreSQL Row-Level Security",
            rationale="Database-enforced tenant isolation",
            status="accepted",
            supporting_source_ids_json="[]",
            author_user_id=lead_user.id,
            created_at=old_ts,
            updated_at=old_ts,
        )
        db.add(dec)

        q = OpenQuestion(
            id=str(uuid.uuid4()),
            organization_id=org_id,
            project_id=proj_id,
            question="Should refresh tokens rotate on every use?",
            status="open",
            priority="high",
        )
        db.add(q)

        doc = Document(
            id=str(uuid.uuid4()),
            organization_id=org_id,
            project_id=proj_id,
            title="Architecture Overview",
            document_type="architecture",
            uploaded_by_user_id=lead_user.id,
            current_version=1,
            mime_type="text/markdown",
            file_size=128,
            checksum="a" * 64,
            scan_checksum="a" * 64,
            storage_key="docs/arch.md",
            scan_status="clean",
            created_at=old_ts,
            updated_at=old_ts,
        )
        db.add(doc)
        db.flush()
        db.add(
            DocumentVersion(
                id=str(uuid.uuid4()),
                organization_id=org_id,
                project_id=proj_id,
                document_id=doc.id,
                version_number=1,
                storage_key="docs/arch.md",
                checksum="a" * 64,
                scan_checksum="a" * 64,
                file_size=128,
                uploaded_by_user_id=lead_user.id,
                scan_status="clean",
            )
        )

        # 4. Consistency: unverified AI fact, conflicting fact, pending correction request
        fact_ai = KnowledgeFact(
            id=str(uuid.uuid4()),
            organization_id=org_id,
            project_id=proj_id,
            record_kind="claim",
            claim_type="architecture",
            claim_text="Redis cache TTL is 60 seconds.",
            origin="ai_extracted",
            validation_status="unverified",
            review_status="unreviewed",
            source_ids_json="[]",
            created_at=old_ts,
            updated_at=old_ts,
        )
        fact_invalid = KnowledgeFact(
            id=str(uuid.uuid4()),
            organization_id=org_id,
            project_id=proj_id,
            record_kind="claim",
            claim_type="architecture",
            claim_text="Sessions are stored in memory.",
            origin="human",
            validation_status="conflicting_evidence",
            review_status="flagged",
            source_ids_json="[]",
        )
        db.add_all([fact_ai, fact_invalid])
        db.flush()

        corr = CorrectionRequest(
            id=str(uuid.uuid4()),
            organization_id=org_id,
            project_id=proj_id,
            fact_id=fact_invalid.id,
            original_claim_snapshot=fact_invalid.claim_text,
            suggested_correction="Sessions are stored in PostgreSQL.",
            reason="Verified in production config",
            status="pending",
            requested_by_user_id=lead_user.id,
        )
        db.add(corr)
        db.commit()

    # Evaluate via API
    eval_resp = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/risks/evaluate",
        headers=lead_headers,
        json={},
    )
    assert eval_resp.status_code == 200, eval_resp.text
    items = eval_resp.json()["items"]
    categories = {item["category"] for item in items}
    risk_types = {item["risk_type"] for item in items}

    assert categories == {"documentation", "ownership", "knowledge_coverage", "freshness", "consistency"}
    assert "unassigned_active_task" in risk_types
    assert "single_member_concentration" in risk_types
    assert "unclear_handover_ownership" in risk_types
    assert "decision_without_supporting_sources" in risk_types
    assert "unresolved_open_question" in risk_types
    assert "stale_decision" in risk_types
    assert "stale_documentation" in risk_types
    assert "contradictory_knowledge_facts" in risk_types
    assert "pending_correction_request" in risk_types
    assert "unverified_ai_claims" in risk_types

    # Re-evaluating is idempotent (same IDs / keys, 0 new)
    eval_resp_2 = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/risks/evaluate",
        headers=lead_headers,
        json={},
    )
    assert eval_resp_2.status_code == 200
    assert eval_resp_2.json()["created_count"] == 0

    # Fix the unassigned task and verify auto-resolution
    with session_factory() as db:
        lead_user = db.scalar(select(User).where(User.email == "lead2@example.com"))
        t = db.scalar(select(Task).where(Task.project_id == proj_id))
        assert t is not None and lead_user is not None
        t.assignee_user_id = lead_user.id
        db.commit()

    eval_resp_3 = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/risks/evaluate",
        headers=lead_headers,
        json={},
    )
    assert eval_resp_3.status_code == 200
    assert eval_resp_3.json()["resolved_count"] >= 1

    resolved_list = client.get(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/risks?status=resolved",
        headers=lead_headers,
    )
    assert resolved_list.status_code == 200
    resolved_types = {r["risk_type"] for r in resolved_list.json()["items"]}
    assert "unassigned_active_task" in resolved_types


def test_security_tenant_isolation_private_ai_and_roles(tmp_path: Path) -> None:
    client, session_factory = _setup_app(tmp_path)
    lead_a = _login(client, "lead-a@example.com", "LeadA")
    lead_b = _login(client, "lead-b@example.com", "LeadB")
    viewer_a = _login(client, "viewer-a@example.com", "ViewerA")
    incoming_a = _login(client, "incoming-a@example.com", "IncomingA")

    org_a, proj_a = _seed_org_and_project(client, lead_a, "org-a", "proj-a")
    org_b, proj_b = _seed_org_and_project(client, lead_b, "org-b", "proj-b")

    with session_factory() as db:
        u_lead_a = db.scalar(select(User).where(User.email == "lead-a@example.com"))
        u_viewer = db.scalar(select(User).where(User.email == "viewer-a@example.com"))
        u_incoming = db.scalar(select(User).where(User.email == "incoming-a@example.com"))
        assert u_lead_a and u_viewer and u_incoming

        for u, role in [(u_viewer, "viewer"), (u_incoming, "incoming_member")]:
            db.add(OrganizationMember(organization_id=org_a, user_id=u.id, role=role))
            db.add(ProjectMember(organization_id=org_a, project_id=proj_a, user_id=u.id, role=role))

        # Private AI conversation containing sensitive secret/risk text must NEVER leak into ProjectRisk
        priv_conv = Conversation(
            id=str(uuid.uuid4()),
            organization_id=org_a,
            project_id=proj_a,
            title="PRIVATE_SECRET_CHAT",
            visibility="private_ai",
            mode="general",
            owner_user_id=u_lead_a.id,
        )
        db.add(priv_conv)
        db.flush()
        db.add(
            Message(
                id=str(uuid.uuid4()),
                organization_id=org_a,
                project_id=proj_a,
                conversation_id=priv_conv.id,
                role="user",
                author_user_id=u_lead_a.id,
                content="TOP_SECRET_PRIVATE_AI_CONTENT",
            )
        )
        db.add(
            OpenQuestion(
                id=str(uuid.uuid4()),
                organization_id=org_a,
                project_id=proj_a,
                question="Org A public open question",
                status="open",
                priority="medium",
            )
        )
        db.commit()

    eval_a = client.post(
        f"/api/v1/organizations/{org_a}/projects/{proj_a}/risks/evaluate",
        headers=lead_a,
        json={},
    )
    assert eval_a.status_code == 200
    serialized = json.dumps(eval_a.json())
    assert "TOP_SECRET_PRIVATE_AI_CONTENT" not in serialized
    assert "PRIVATE_SECRET_CHAT" not in serialized

    # Cross-tenant isolation: Lead B cannot read or evaluate Org A risks
    assert (
        client.get(
            f"/api/v1/organizations/{org_a}/projects/{proj_a}/risks",
            headers=lead_b,
        ).status_code
        in {403, 404}
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_a}/projects/{proj_a}/risks/evaluate",
            headers=lead_b,
            json={},
        ).status_code
        in {403, 404}
    )

    # incoming_member cannot list or evaluate risks
    assert (
        client.get(
            f"/api/v1/organizations/{org_a}/projects/{proj_a}/risks",
            headers=incoming_a,
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_a}/projects/{proj_a}/risks/evaluate",
            headers=incoming_a,
            json={},
        ).status_code
        == 403
    )

    # viewer can read risks, but cannot trigger evaluation
    assert (
        client.get(
            f"/api/v1/organizations/{org_a}/projects/{proj_a}/risks",
            headers=viewer_a,
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_a}/projects/{proj_a}/risks/evaluate",
            headers=viewer_a,
            json={},
        ).status_code
        == 403
    )


def test_migration_0011_upgrade_and_downgrade(tmp_path: Path) -> None:
    db_file = tmp_path / "mig_0011.db"
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_file}")

    command.upgrade(cfg, "20261218_0011")
    engine = create_engine(f"sqlite:///{db_file}")
    assert "project_risks" in inspect(engine).get_table_names()
    engine.dispose()

    command.downgrade(cfg, "20261218_0010")
    engine2 = create_engine(f"sqlite:///{db_file}")
    assert "project_risks" not in inspect(engine2).get_table_names()
    engine2.dispose()

    command.upgrade(cfg, "head")
    engine3 = create_engine(f"sqlite:///{db_file}")
    assert "project_risks" in inspect(engine3).get_table_names()
    engine3.dispose()


def test_ten_fixture_deterministic_benchmark(tmp_path: Path) -> None:
    """10-fixture deterministic benchmark verifying precision, zero unsupported risks, zero duplicates, zero tenant leaks."""
    client, session_factory = _setup_app(tmp_path)
    lead_headers = _login(client, "bench-lead@example.com", "BenchLead")
    other_headers = _login(client, "bench-other@example.com", "BenchOther")
    now = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
    old_ts = now - timedelta(days=120)

    fixtures = [
        ("empty_project", {"insufficient_evidence"}),
        ("unassigned_task", {"unassigned_active_task"}),
        ("unowned_component", {"unowned_critical_component", "insufficient_area_documentation"}),
        ("decision_no_sources", {"decision_without_supporting_sources"}),
        ("open_question", {"unresolved_open_question"}),
        ("stale_decision", {"stale_decision"}),
        ("stale_doc", {"stale_documentation"}),
        ("unverified_ai_fact", {"unverified_ai_claims"}),
        ("pending_correction", {"pending_correction_request"}),
        ("contradicted_fact", {"contradictory_knowledge_facts"}),
    ]

    total_detected = 0
    true_positives = 0
    unsupported_risk_count = 0
    duplicate_risk_count = 0
    tenant_isolation_failures = 0

    for idx, (slug, expected_types) in enumerate(fixtures):
        org_id, proj_id = _seed_org_and_project(client, lead_headers, f"bench-org-{idx}", f"bench-proj-{idx}")
        with session_factory() as db:
            u = db.scalar(select(User).where(User.email == "bench-lead@example.com"))
            assert u is not None
            src = SourceRecordModel(
                id=str(uuid.uuid4()),
                organization_id=org_id,
                project_id=proj_id,
                source_type="manual_note",
                title="Verified source",
                content="Verified source content",
                external_ref="note-1",
            )
            if slug != "empty_project":
                db.add(src)
                db.flush()

            if slug == "unassigned_task":
                db.add(
                    Task(
                        id=str(uuid.uuid4()),
                        organization_id=org_id,
                        project_id=proj_id,
                        title="Bench Task",
                        status="todo",
                        priority="medium",
                        assignee_user_id=None,
                        creator_user_id=u.id,
                    )
                )
            elif slug == "unowned_component":
                db.add(
                    CodeComponent(
                        id=str(uuid.uuid4()),
                        organization_id=org_id,
                        project_id=proj_id,
                        name="Auth Gateway",
                        component_type="service",
                        repo_path="backend/auth",
                        owner_user_id=None,
                    )
                )
            elif slug == "decision_no_sources":
                db.add(
                    TechnicalDecision(
                        id=str(uuid.uuid4()),
                        organization_id=org_id,
                        project_id=proj_id,
                        title="Adopt FastAPI",
                        context="Backend framework",
                        problem="Need async Python API",
                        chosen_solution="FastAPI",
                        rationale="Type-safe and fast",
                        status="accepted",
                        supporting_source_ids_json="[]",
                        author_user_id=u.id,
                    )
                )
            elif slug == "open_question":
                db.add(
                    OpenQuestion(
                        id=str(uuid.uuid4()),
                        organization_id=org_id,
                        project_id=proj_id,
                        question="What is the SLA?",
                        status="open",
                        priority="high",
                    )
                )
            elif slug == "stale_decision":
                db.add(
                    TechnicalDecision(
                        id=str(uuid.uuid4()),
                        organization_id=org_id,
                        project_id=proj_id,
                        title="Old Decision",
                        context="Legacy",
                        problem="Old problem",
                        chosen_solution="Legacy pattern",
                        rationale="Historical",
                        status="accepted",
                        supporting_source_ids_json=json.dumps([src.id]),
                        author_user_id=u.id,
                        created_at=old_ts,
                        updated_at=old_ts,
                    )
                )
            elif slug == "stale_doc":
                s_doc = Document(
                    id=str(uuid.uuid4()),
                    organization_id=org_id,
                    project_id=proj_id,
                    title="Old Runbook",
                    document_type="runbook",
                    uploaded_by_user_id=u.id,
                    current_version=1,
                    mime_type="text/markdown",
                    file_size=64,
                    checksum="b" * 64,
                    scan_checksum="b" * 64,
                    storage_key="docs/runbook.md",
                    scan_status="clean",
                    created_at=old_ts,
                    updated_at=old_ts,
                )
                db.add(s_doc)
                db.flush()
                db.add(
                    DocumentVersion(
                        id=str(uuid.uuid4()),
                        organization_id=org_id,
                        project_id=proj_id,
                        document_id=s_doc.id,
                        version_number=1,
                        storage_key="docs/runbook.md",
                        checksum="b" * 64,
                        scan_checksum="b" * 64,
                        file_size=64,
                        uploaded_by_user_id=u.id,
                        scan_status="clean",
                    )
                )
            elif slug == "unverified_ai_fact":
                db.add(
                    KnowledgeFact(
                        id=str(uuid.uuid4()),
                        organization_id=org_id,
                        project_id=proj_id,
                        record_kind="claim",
                        claim_type="behavior",
                        claim_text="API allows 100 req/min",
                        origin="ai_extracted",
                        validation_status="unverified",
                        review_status="unreviewed",
                        source_ids_json=json.dumps([src.id]),
                    )
                )
            elif slug == "pending_correction":
                f_corr = KnowledgeFact(
                    id=str(uuid.uuid4()),
                    organization_id=org_id,
                    project_id=proj_id,
                    record_kind="claim",
                    claim_type="config",
                    claim_text="Port is 8000",
                    origin="human",
                    validation_status="source_verified",
                    review_status="approved",
                    source_ids_json=json.dumps([src.id]),
                )
                db.add(f_corr)
                db.flush()
                db.add(
                    CorrectionRequest(
                        id=str(uuid.uuid4()),
                        organization_id=org_id,
                        project_id=proj_id,
                        fact_id=f_corr.id,
                        original_claim_snapshot=f_corr.claim_text,
                        suggested_correction="Update port to 8080",
                        reason="Port changed",
                        status="pending",
                        requested_by_user_id=u.id,
                    )
                )
            elif slug == "contradicted_fact":
                db.add(
                    KnowledgeFact(
                        id=str(uuid.uuid4()),
                        organization_id=org_id,
                        project_id=proj_id,
                        record_kind="claim",
                        claim_type="config",
                        claim_text="Uses SQLite in prod",
                        origin="human",
                        validation_status="conflicting_evidence",
                        review_status="flagged",
                        source_ids_json=json.dumps([src.id]),
                    )
                )
            db.commit()

            candidates = detect_project_risk_candidates(
                db,
                organization_id=org_id,
                project_id=proj_id,
                config=RiskEngineConfig(),
                now=now,
            )
            keys = [c.risk_key for c in candidates]
            duplicate_risk_count += len(keys) - len(set(keys))
            for c in candidates:
                total_detected += 1
                if not c.evidence_refs:
                    unsupported_risk_count += 1
                if c.risk_type in expected_types:
                    true_positives += 1
                else:
                    raise AssertionError(f"Unexpected risk {c.risk_type} in fixture {slug}")

            evaluate_project_risks(db, organization_id=org_id, project_id=proj_id, now=now)
            db.commit()

        # Verify tenant isolation on every fixture
        cross_resp = client.get(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/risks",
            headers=other_headers,
        )
        if cross_resp.status_code not in {403, 404}:
            tenant_isolation_failures += 1

    precision = true_positives / total_detected if total_detected else 0.0
    assert precision == 1.0
    assert unsupported_risk_count == 0
    assert duplicate_risk_count == 0
    assert tenant_isolation_failures == 0
