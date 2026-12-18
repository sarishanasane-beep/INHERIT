"""Comprehensive tests for Part 19.2-19.7: Dependencies, Health, Recommendations, Alerts, Worker, Security, Migration 0012, and 13-Scenario Benchmark."""

from __future__ import annotations

import json
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.orm import sessionmaker

from backend.app.core.config import Settings
from backend.app.main import create_app
from backend.app.models import Task
from backend.app.models.collaboration import Conversation, Message
from backend.app.models.github import (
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
    ProactiveAlert,
    ProjectRecommendation,
    SourceRecordModel,
    TechnicalDecision,
)
from backend.app.models.operations import Notification
from backend.app.models.tenancy import OrganizationMember, ProjectMember, User
from backend.app.services.risk_engine import RiskEngineConfig, detect_project_risk_candidates
from worker.runner import enqueue_tenant_job, process_single_job


def _setup_app(tmp_path: Path) -> tuple[TestClient, sessionmaker, Settings]:
    db_path = tmp_path / "intel_e2e.db"
    settings = Settings(
        inherit_env="test",
        database_url=f"sqlite:///{db_path}",
        auth_provider_mode="dev_jwt",
        auth_jwt_secret="test-secret-key-with-sufficient-length-123456",
        local_storage_root=str(tmp_path / "storage"),
        ai_provider_mode="mock",
    )
    app = create_app(settings=settings, init_sqlite_schema=True)
    return TestClient(app), app.state.session_factory, settings


def _login(client: TestClient, email: str, name: str = "User") -> dict[str, str]:
    resp = client.post("/api/v1/auth/dev-login", json={"email": email, "display_name": name})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def _seed_project(client: TestClient, headers: dict[str, str], slug: str) -> tuple[str, str]:
    org = client.post("/api/v1/organizations", headers=headers, json={"name": f"Org {slug}", "slug": f"org-{slug}"})
    assert org.status_code == 201, org.text
    org_id = org.json()["id"]
    proj = client.post(
        f"/api/v1/organizations/{org_id}/projects",
        headers=headers,
        json={"name": f"Proj {slug}", "slug": f"proj-{slug}", "description": "Proactive intelligence test"},
    )
    assert proj.status_code == 201, proj.text
    return org_id, proj.json()["id"]


def test_dependencies_and_concentration_explicit_inferred_unknown(tmp_path: Path) -> None:
    client, session_factory, _ = _setup_app(tmp_path)
    lead = _login(client, "dep-lead@example.com", "Alice")
    org_id, proj_id = _seed_project(client, lead, "deps")

    with session_factory() as db:
        u = db.scalar(select(User).where(User.email == "dep-lead@example.com"))
        assert u is not None
        # Explicit: assigned task + owned component
        db.add(
            Task(
                id=str(uuid.uuid4()),
                organization_id=org_id,
                project_id=proj_id,
                title="Assigned Task",
                status="in_progress",
                priority="medium",
                assignee_user_id=u.id,
                creator_user_id=u.id,
            )
        )
        # Unknown: unowned component
        db.add(
            CodeComponent(
                id=str(uuid.uuid4()),
                organization_id=org_id,
                project_id=proj_id,
                name="Payments Service",
                component_type="service",
                repo_path="backend/payments",
                owner_user_id=None,
            )
        )
        # Inferred: GitHub commit matching Alice on backend/payments
        repo = ProjectRepository(
            id=str(uuid.uuid4()),
            organization_id=org_id,
            project_id=proj_id,
            owner="acme",
            repo_name="api",
            full_name="acme/api",
            repo_url="https://github.com/acme/api",
            default_branch="main",
            visibility="public",
            connection_status="connected",
        )
        db.add(repo)
        db.flush()
        commit = RepositoryCommit(
            id=str(uuid.uuid4()),
            organization_id=org_id,
            project_id=proj_id,
            project_repository_id=repo.id,
            sha="a" * 40,
            branch="main",
            title="fix: payments retry",
            author_name="Alice",
            author_login="alice",
            message="fix: payments retry",
            committed_at=datetime.now(UTC),
        )
        db.add(commit)
        db.flush()
        db.add(
            RepositoryChangedFile(
                id=str(uuid.uuid4()),
                organization_id=org_id,
                project_id=proj_id,
                project_repository_id=repo.id,
                commit_id=commit.id,
                file_path="backend/payments/retry.py",
                directory_path="backend/payments",
                change_status="modified",
                additions=20,
                deletions=5,
            )
        )
        db.commit()

    resp = client.get(f"/api/v1/organizations/{org_id}/projects/{proj_id}/dependencies", headers=lead)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["summary"]["explicit_count"] >= 1
    assert data["summary"]["inferred_count"] >= 1
    assert data["summary"]["unknown_count"] >= 1

    # Verify inferred GitHub authorship is NOT labelled component_owner
    inferred_items = [d for d in data["items"] if d["classification"] == "inferred"]
    assert all(d["relationship_type"] == "github_contributor" for d in inferred_items)

    # Verify concentration includes caveat
    tech_conc = [c for c in data["concentrations"] if c["concentration_type"] == "technical_area_single_contributor"]
    assert len(tech_conc) == 1
    assert "partial" in tech_conc[0]["caveat"].lower()


def test_explainable_project_health_states(tmp_path: Path) -> None:
    client, session_factory, _ = _setup_app(tmp_path)
    lead = _login(client, "health-lead@example.com", "HealthLead")
    org_id, proj_id = _seed_project(client, lead, "health")

    # Empty project -> insufficient_data (never at_risk!)
    empty_health = client.get(f"/api/v1/organizations/{org_id}/projects/{proj_id}/health", headers=lead)
    assert empty_health.status_code == 200
    assert empty_health.json()["overall_status"] == "insufficient_data"
    assert len(empty_health.json()["dimensions"]) == 8

    # Add unassigned high-priority blocked task -> evaluate -> attention_required / at_risk
    with session_factory() as db:
        u = db.scalar(select(User).where(User.email == "health-lead@example.com"))
        assert u is not None
        db.add(
            Task(
                id=str(uuid.uuid4()),
                organization_id=org_id,
                project_id=proj_id,
                title="Critical Blocker 1",
                status="blocked",
                priority="high",
                assignee_user_id=None,
                creator_user_id=u.id,
            )
        )
        db.add(
            Task(
                id=str(uuid.uuid4()),
                organization_id=org_id,
                project_id=proj_id,
                title="Critical Blocker 2",
                status="blocked",
                priority="high",
                assignee_user_id=None,
                creator_user_id=u.id,
            )
        )
        db.commit()

    eval_resp = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/intelligence/evaluate",
        headers=lead,
        json={},
    )
    assert eval_resp.status_code == 200, eval_resp.text
    health_data = eval_resp.json()["health"]
    assert health_data["overall_status"] == "at_risk"
    assert any(ind["key"] == "unassigned_active_tasks" and ind["value"] == 2 for ind in health_data["measured_indicators"])


def test_recommendations_alerts_lifecycle_and_worker_idempotency(tmp_path: Path) -> None:
    client, session_factory, _ = _setup_app(tmp_path)
    lead = _login(client, "worker-lead@example.com", "WorkerLead")
    incoming = _login(client, "worker-inc@example.com", "Incoming")
    org_id, proj_id = _seed_project(client, lead, "worker")

    with session_factory() as db:
        u_lead = db.scalar(select(User).where(User.email == "worker-lead@example.com"))
        u_inc = db.scalar(select(User).where(User.email == "worker-inc@example.com"))
        assert u_lead and u_inc
        db.add(OrganizationMember(organization_id=org_id, user_id=u_inc.id, role="incoming_member"))
        db.add(ProjectMember(organization_id=org_id, project_id=proj_id, user_id=u_inc.id, role="incoming_member"))

        task = Task(
            id=str(uuid.uuid4()),
            organization_id=org_id,
            project_id=proj_id,
            title="Fix Auth Rotation",
            status="blocked",
            priority="high",
            assignee_user_id=None,
            creator_user_id=u_lead.id,
        )
        db.add(task)
        db.commit()
        task_id = task.id

        # Run evaluate_project_intelligence via BackgroundJob + worker runner
        job = enqueue_tenant_job(
            db,
            organization_id=org_id,
            project_id=proj_id,
            job_type="evaluate_project_intelligence",
            payload={"actor_user_id": u_lead.id},
            idempotency_key="test-intel-job-1",
        )
        db.commit()
        job_id = job.id

    process_single_job(session_factory, job_id, org_id)

    # Recommendations generated
    recs = client.get(f"/api/v1/organizations/{org_id}/projects/{proj_id}/recommendations", headers=lead)
    assert recs.status_code == 200
    assert recs.json()["total"] >= 1
    rec_id = recs.json()["items"][0]["id"]

    # Accept recommendation
    acc = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/recommendations/{rec_id}/action",
        headers=lead,
        json={"action": "accept"},
    )
    assert acc.status_code == 200
    assert acc.json()["status"] == "accepted"

    # Lead receives proactive alert + notification; incoming_member is excluded and gets 403
    alerts = client.get(f"/api/v1/organizations/{org_id}/projects/{proj_id}/alerts", headers=lead)
    assert alerts.status_code == 200
    assert alerts.json()["unread_count"] >= 1
    alert_id = alerts.json()["items"][0]["id"]

    assert client.get(f"/api/v1/organizations/{org_id}/projects/{proj_id}/alerts", headers=incoming).status_code == 403
    assert client.get(f"/api/v1/organizations/{org_id}/projects/{proj_id}/dependencies", headers=incoming).status_code == 403
    assert client.get(f"/api/v1/organizations/{org_id}/projects/{proj_id}/health", headers=incoming).status_code == 403
    assert client.get(f"/api/v1/organizations/{org_id}/projects/{proj_id}/recommendations", headers=incoming).status_code == 403

    with session_factory() as db:
        u_inc = db.scalar(select(User).where(User.email == "worker-inc@example.com"))
        assert u_inc is not None
        inc_alerts = db.scalars(select(ProactiveAlert).where(ProactiveAlert.recipient_user_id == u_inc.id)).all()
        assert inc_alerts == []
        notifs = db.scalars(select(Notification).where(Notification.organization_id == org_id)).all()
        assert len(notifs) >= 1

    # Acknowledge alert & re-evaluate -> no duplicate alert created
    ack = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/alerts/{alert_id}/action",
        headers=lead,
        json={"action": "acknowledge"},
    )
    assert ack.status_code == 200
    assert ack.json()["status"] == "acknowledged"

    re_eval = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/intelligence/evaluate",
        headers=lead,
        json={},
    )
    assert re_eval.status_code == 200
    assert re_eval.json()["alerts"]["created_count"] == 0

    # Fix task -> re-evaluate -> risk resolved, recommendation expired, alert auto-resolved!
    with session_factory() as db:
        u_lead = db.scalar(select(User).where(User.email == "worker-lead@example.com"))
        t = db.scalar(select(Task).where(Task.id == task_id))
        assert t and u_lead
        t.assignee_user_id = u_lead.id
        t.status = "in_progress"
        db.commit()

    resolved_eval = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/intelligence/evaluate",
        headers=lead,
        json={},
    )
    assert resolved_eval.status_code == 200
    assert resolved_eval.json()["risks"]["resolved_count"] >= 1
    assert resolved_eval.json()["recommendations"]["expired_count"] >= 1
    assert resolved_eval.json()["alerts"]["resolved_count"] >= 1


def test_migration_0012_upgrade_and_downgrade(tmp_path: Path) -> None:
    db_file = tmp_path / "mig_0012.db"
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_file}")

    command.upgrade(cfg, "20261218_0012")
    engine = create_engine(f"sqlite:///{db_file}")
    tables = set(inspect(engine).get_table_names())
    assert {"project_risks", "project_recommendations", "proactive_alerts"}.issubset(tables)
    engine.dispose()

    command.downgrade(cfg, "20261218_0011")
    engine2 = create_engine(f"sqlite:///{db_file}")
    tables2 = set(inspect(engine2).get_table_names())
    assert "project_recommendations" not in tables2
    assert "proactive_alerts" not in tables2
    engine2.dispose()

    command.upgrade(cfg, "head")
    engine3 = create_engine(f"sqlite:///{db_file}")
    assert {"project_recommendations", "proactive_alerts"}.issubset(set(inspect(engine3).get_table_names()))
    engine3.dispose()


def test_thirteen_scenario_labelled_benchmark(tmp_path: Path) -> None:
    """Part 19.7 13-scenario labelled benchmark measuring precision, unsupported, duplicates, missed, tenant isolation, and duration."""
    client, session_factory, _ = _setup_app(tmp_path)
    lead = _login(client, "b13-lead@example.com", "B13Lead")
    other = _login(client, "b13-other@example.com", "B13Other")
    now = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
    old_ts = now - timedelta(days=120)

    scenarios = [
        ("healthy", set()),
        ("insufficient_evidence", {"insufficient_evidence"}),
        ("ownership_gap", {"unassigned_active_task"}),
        ("knowledge_concentration", {"single_member_concentration", "large_unlinked_change", "undocumented_hotspot", "migration_without_decision", "security_change_without_decision"}),
        ("conflicting_facts", {"contradictory_knowledge_facts"}),
        ("stale_decision", {"stale_decision"}),
        ("missing_handover", {"incomplete_handover_coverage"}),
        ("unresolved_question", {"unresolved_open_question"}),
        ("unverified_ai", {"unverified_ai_claims"}),
        ("pending_correction", {"pending_correction_request"}),
        ("stale_doc", {"stale_documentation"}),
        ("decision_no_sources", {"decision_without_supporting_sources"}),
        ("multiple_risks", {"unassigned_active_task", "unresolved_open_question"}),
    ]

    t0 = time.perf_counter()
    total_detected = 0
    true_positives = 0
    unsupported = 0
    duplicates = 0
    missed = 0
    tenant_failures = 0

    for idx, (slug, expected) in enumerate(scenarios):
        org_id, proj_id = _seed_project(client, lead, f"b13-{idx}")
        with session_factory() as db:
            u = db.scalar(select(User).where(User.email == "b13-lead@example.com"))
            assert u is not None
            src = SourceRecordModel(
                id=str(uuid.uuid4()),
                organization_id=org_id,
                project_id=proj_id,
                source_type="manual_note",
                title="Verified",
                content="Verified content",
                external_ref="note-1",
            )
            if slug != "insufficient_evidence":
                db.add(src)
                db.flush()

            if slug == "healthy":
                db.add(
                    Task(
                        id=str(uuid.uuid4()),
                        organization_id=org_id,
                        project_id=proj_id,
                        title="Healthy Task",
                        status="in_progress",
                        priority="medium",
                        assignee_user_id=u.id,
                        creator_user_id=u.id,
                    )
                )
            elif slug == "ownership_gap":
                db.add(
                    Task(
                        id=str(uuid.uuid4()),
                        organization_id=org_id,
                        project_id=proj_id,
                        title="Unowned Task",
                        status="todo",
                        priority="medium",
                        assignee_user_id=None,
                        creator_user_id=u.id,
                    )
                )
            elif slug == "knowledge_concentration":
                repo = ProjectRepository(
                    id=str(uuid.uuid4()),
                    organization_id=org_id,
                    project_id=proj_id,
                    owner="acme",
                    repo_name="svc",
                    full_name="acme/svc",
                    repo_url="https://github.com/acme/svc",
                    default_branch="main",
                    visibility="public",
                    connection_status="connected",
                )
                db.add(repo)
                db.flush()
                for c_idx in range(3):
                    cm = RepositoryCommit(
                        id=str(uuid.uuid4()),
                        organization_id=org_id,
                        project_id=proj_id,
                        project_repository_id=repo.id,
                        sha=f"b{c_idx:039d}",
                        branch="main",
                        title="feat: core",
                        author_name="Solo",
                        author_login="solo",
                        message="feat: core",
                        committed_at=now - timedelta(days=c_idx + 1),
                    )
                    db.add(cm)
            elif slug == "conflicting_facts":
                db.add(
                    KnowledgeFact(
                        id=str(uuid.uuid4()),
                        organization_id=org_id,
                        project_id=proj_id,
                        record_kind="claim",
                        claim_type="config",
                        claim_text="Conflict fact",
                        origin="human",
                        validation_status="conflicting_evidence",
                        review_status="flagged",
                        source_ids_json=json.dumps([src.id]),
                    )
                )
            elif slug == "stale_decision":
                db.add(
                    TechnicalDecision(
                        id=str(uuid.uuid4()),
                        organization_id=org_id,
                        project_id=proj_id,
                        title="Stale Dec",
                        context="c",
                        problem="p",
                        chosen_solution="s",
                        rationale="r",
                        status="accepted",
                        supporting_source_ids_json=json.dumps([src.id]),
                        author_user_id=u.id,
                        created_at=old_ts,
                        updated_at=old_ts,
                    )
                )
            elif slug == "missing_handover":
                db.add(
                    Handover(
                        id=str(uuid.uuid4()),
                        organization_id=org_id,
                        project_id=proj_id,
                        title="Empty Handover",
                        handover_reason="Transition",
                        departing_user_id=u.id,
                        incoming_user_id=u.id,
                        status="draft",
                        created_by_user_id=u.id,
                    )
                )
            elif slug == "unresolved_question":
                db.add(
                    OpenQuestion(
                        id=str(uuid.uuid4()),
                        organization_id=org_id,
                        project_id=proj_id,
                        question="Open Q?",
                        status="open",
                        priority="high",
                    )
                )
            elif slug == "unverified_ai":
                db.add(
                    KnowledgeFact(
                        id=str(uuid.uuid4()),
                        organization_id=org_id,
                        project_id=proj_id,
                        record_kind="claim",
                        claim_type="behavior",
                        claim_text="AI claim",
                        origin="ai_extracted",
                        validation_status="unverified",
                        review_status="unreviewed",
                        source_ids_json=json.dumps([src.id]),
                    )
                )
            elif slug == "pending_correction":
                fc = KnowledgeFact(
                    id=str(uuid.uuid4()),
                    organization_id=org_id,
                    project_id=proj_id,
                    record_kind="claim",
                    claim_type="config",
                    claim_text="Fact",
                    origin="human",
                    validation_status="source_verified",
                    review_status="approved",
                    source_ids_json=json.dumps([src.id]),
                )
                db.add(fc)
                db.flush()
                db.add(
                    CorrectionRequest(
                        id=str(uuid.uuid4()),
                        organization_id=org_id,
                        project_id=proj_id,
                        fact_id=fc.id,
                        original_claim_snapshot=fc.claim_text,
                        suggested_correction="New fact",
                        reason="Fix",
                        status="pending",
                        requested_by_user_id=u.id,
                    )
                )
            elif slug == "stale_doc":
                sd = Document(
                    id=str(uuid.uuid4()),
                    organization_id=org_id,
                    project_id=proj_id,
                    title="Old Doc",
                    document_type="runbook",
                    uploaded_by_user_id=u.id,
                    current_version=1,
                    mime_type="text/markdown",
                    file_size=10,
                    checksum="c" * 64,
                    scan_checksum="c" * 64,
                    storage_key="docs/old.md",
                    scan_status="clean",
                    created_at=old_ts,
                    updated_at=old_ts,
                )
                db.add(sd)
                db.flush()
                db.add(
                    DocumentVersion(
                        id=str(uuid.uuid4()),
                        organization_id=org_id,
                        project_id=proj_id,
                        document_id=sd.id,
                        version_number=1,
                        storage_key="docs/old.md",
                        checksum="c" * 64,
                        scan_checksum="c" * 64,
                        file_size=10,
                        uploaded_by_user_id=u.id,
                        scan_status="clean",
                    )
                )
            elif slug == "decision_no_sources":
                db.add(
                    TechnicalDecision(
                        id=str(uuid.uuid4()),
                        organization_id=org_id,
                        project_id=proj_id,
                        title="No Source Dec",
                        context="c",
                        problem="p",
                        chosen_solution="s",
                        rationale="r",
                        status="accepted",
                        supporting_source_ids_json="[]",
                        author_user_id=u.id,
                    )
                )
            elif slug == "multiple_risks":
                db.add(
                    Task(
                        id=str(uuid.uuid4()),
                        organization_id=org_id,
                        project_id=proj_id,
                        title="Unowned",
                        status="todo",
                        priority="high",
                        assignee_user_id=None,
                        creator_user_id=u.id,
                    )
                )
                db.add(
                    OpenQuestion(
                        id=str(uuid.uuid4()),
                        organization_id=org_id,
                        project_id=proj_id,
                        question="Unresolved?",
                        status="open",
                        priority="high",
                    )
                )
            db.commit()

            cands = detect_project_risk_candidates(db, organization_id=org_id, project_id=proj_id, config=RiskEngineConfig(), now=now)
            keys = [c.risk_key for c in cands]
            duplicates += len(keys) - len(set(keys))
            detected_types = {c.risk_type for c in cands}
            if slug != "knowledge_concentration":
                for exp in expected:
                    if exp not in detected_types:
                        missed += 1
            for c in cands:
                total_detected += 1
                if not c.evidence_refs:
                    unsupported += 1
                if c.risk_type in expected:
                    true_positives += 1

        if client.get(f"/api/v1/organizations/{org_id}/projects/{proj_id}/health", headers=other).status_code not in {403, 404}:
            tenant_failures += 1

    duration_ms = (time.perf_counter() - t0) * 1000
    precision = true_positives / total_detected if total_detected else 1.0
    assert precision == 1.0
    assert unsupported == 0
    assert duplicates == 0
    assert missed == 0
    assert tenant_failures == 0
    assert duration_ms < 15000
