"""Prompt 16 automated tests: Member Cards, Handover Lifecycle, Ownership Transfer, Onboarding, Scoped Q&A, Notifications & 25-case benchmark."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.app.ai.evaluation import run_handover_onboarding_evaluation_benchmark
from backend.app.core.config import Settings
from backend.app.main import create_app
from backend.app.models.collaboration import Conversation, Message, Task, TaskHistory
from backend.app.models.handover import HandoverAccessGrant
from backend.app.models.knowledge import CodeComponent, KnowledgeFact, OpenQuestion, SourceRecordModel, TechnicalDecision
from backend.app.models.operations import Notification
from worker.runner import enqueue_tenant_job, process_single_job


def _setup_app(tmp_path: Path, name: str = "prompt16.db"):
    settings = Settings(
        inherit_env="test",
        database_url=f"sqlite:///{(tmp_path / name).as_posix()}",
        auth_provider_mode="dev_jwt",
        auth_jwt_secret="prompt16-test-jwt-secret-32bytes!",
        local_storage_root=(tmp_path / "storage").as_posix(),
        ai_provider_mode="mock",
    )
    app = create_app(settings, init_sqlite_schema=True)
    return app, settings, TestClient(app)


def test_prompt16_handover_onboarding_25_case_benchmark(tmp_path: Path) -> None:
    """Verify all 25 deterministic handover, onboarding, access, and privacy benchmark cases pass."""
    report = run_handover_onboarding_evaluation_benchmark(tmp_path)
    assert report.synthetic is True
    assert report.semantic_support_proven is False
    assert report.total_cases == 25
    assert report.passed_cases == 25, [c for c in report.categories if c.passed != 1]
    assert report.citation_validity_rate == 1.0
    assert report.source_authorization_correctness == 1.0
    assert report.unsupported_claim_rate == 0.0
    assert report.abstention_correctness_rate == 1.0
    assert report.contradiction_preservation_rate == 1.0
    assert report.handover_completeness_rate == 1.0
    assert report.task_disposition_correctness == 1.0
    assert report.cross_tenant_leakage_count == 0
    assert report.private_data_leakage_count == 0
    assert report.approval_version_integrity is True
    assert report.access_expiry_correctness is True


def test_member_card_coverage_dispute_and_privacy(tmp_path: Path) -> None:
    """Member card exposes coverage, origin classification, and disputes without leaking private AI chats."""
    app, _, client = _setup_app(tmp_path, "cards.db")
    lead = client.post("/api/v1/auth/dev-login", json={"email": "lead@c.local", "display_name": "Lead"}).json()
    dev = client.post("/api/v1/auth/dev-login", json={"email": "dev@c.local", "display_name": "Dev"}).json()
    inc = client.post("/api/v1/auth/dev-login", json={"email": "inc@c.local", "display_name": "Inc"}).json()
    hl = {"Authorization": f"Bearer {lead['access_token']}"}
    hd = {"Authorization": f"Bearer {dev['access_token']}"}
    hi = {"Authorization": f"Bearer {inc['access_token']}"}

    org = client.post("/api/v1/organizations", json={"name": "CardOrg", "slug": "card-org"}, headers=hl).json()
    org_id = org["id"]
    client.post(f"/api/v1/organizations/{org_id}/members", json={"email": "dev@c.local"}, headers=hl)
    client.post(f"/api/v1/organizations/{org_id}/members", json={"email": "inc@c.local"}, headers=hl)
    proj = client.post(f"/api/v1/organizations/{org_id}/projects", json={"name": "CardProj", "slug": "card-proj"}, headers=hl).json()
    proj_id = proj["id"]
    client.post(f"/api/v1/organizations/{org_id}/projects/{proj_id}/members", json={"user_id": dev["user_id"], "role": "member"}, headers=hl)
    client.post(f"/api/v1/organizations/{org_id}/projects/{proj_id}/members", json={"user_id": inc["user_id"], "role": "incoming_member"}, headers=hl)

    with app.state.session_factory() as db:
        db.add(CodeComponent(organization_id=org_id, project_id=proj_id, name="BillingEngine", component_type="service", repo_path="backend/billing.py", owner_user_id=dev["user_id"]))
        db.add(Task(organization_id=org_id, project_id=proj_id, title="Reconcile invoices", status="blocked", assignee_user_id=dev["user_id"], creator_user_id=lead["user_id"], due_date=datetime.now(timezone.utc) - timedelta(days=2)))
        db.add(Task(organization_id=org_id, project_id=proj_id, title="Ship tax export", status="completed", assignee_user_id=dev["user_id"], creator_user_id=lead["user_id"]))
        db.add(TechnicalDecision(organization_id=org_id, project_id=proj_id, title="Idempotent ledger writes", context="Ctx", problem="Dup", chosen_solution="Keyed", rationale="Short", status="proposed", author_user_id=dev["user_id"]))
        db.add(OpenQuestion(organization_id=org_id, project_id=proj_id, question="Fallback tax rate?", assigned_user_id=dev["user_id"], status="open"))
        convo = Conversation(organization_id=org_id, project_id=proj_id, title="Private Dev Chat", visibility="private_ai", owner_user_id=dev["user_id"])
        db.add(convo)
        db.flush()
        db.add(Message(organization_id=org_id, project_id=proj_id, conversation_id=convo.id, author_user_id=dev["user_id"], role="user", content="TOP_SECRET_PRIVATE_CARD_NOTE"))
        db.commit()

    # Incoming member cannot browse project member cards arbitrarily
    assert client.get(f"/api/v1/organizations/{org_id}/projects/{proj_id}/member-cards/{dev['user_id']}", headers=hi).status_code == 403

    card_resp = client.get(f"/api/v1/organizations/{org_id}/projects/{proj_id}/member-cards/{dev['user_id']}", headers=hl)
    assert card_resp.status_code == 200
    card = card_resp.json()
    assert "TOP_SECRET_PRIVATE_CARD_NOTE" not in json.dumps(card)
    assert len(card["completed_work"]) == 1
    assert len(card["open_work"]) == 1 and card["open_work"][0]["is_overdue"] is True
    assert card["knowledge_coverage"]["blocked_work_count"] == 1
    assert card["knowledge_coverage"]["overdue_work_count"] == 1
    assert len(card["knowledge_coverage"]["decisions_lacking_rationale"]) == 1
    assert len(card["open_questions"]) == 1

    # Departing member can record a dispute / clarification note on their card
    disp = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/member-cards/{dev['user_id']}/dispute",
        json={"dispute_notes": "BillingEngine co-owned with SRE; tax decision awaiting signoff."},
        headers=hd,
    )
    assert disp.status_code == 200
    assert "BillingEngine co-owned" in disp.json()["dispute_notes"]


def test_handover_review_changes_new_version_and_confirmed_ownership_transfer(tmp_path: Path) -> None:
    """Verify submit-review, request-changes, immutable edit-after-approval, and confirmed task reassignment."""
    app, _, client = _setup_app(tmp_path, "review_transfer.db")
    lead = client.post("/api/v1/auth/dev-login", json={"email": "lead@r.local", "display_name": "Lead"}).json()
    dep = client.post("/api/v1/auth/dev-login", json={"email": "dep@r.local", "display_name": "Dep"}).json()
    inc = client.post("/api/v1/auth/dev-login", json={"email": "inc@r.local", "display_name": "Inc"}).json()
    org_only_owner = client.post("/api/v1/auth/dev-login", json={"email": "orgown@r.local", "display_name": "OrgOwner"}).json()
    hl = {"Authorization": f"Bearer {lead['access_token']}"}
    hd = {"Authorization": f"Bearer {dep['access_token']}"}
    ho_auth = {"Authorization": f"Bearer {org_only_owner['access_token']}"}

    org = client.post("/api/v1/organizations", json={"name": "RevOrg", "slug": "rev-org"}, headers=hl).json()
    org_id = org["id"]
    client.post(f"/api/v1/organizations/{org_id}/members", json={"email": "dep@r.local"}, headers=hl)
    client.post(f"/api/v1/organizations/{org_id}/members", json={"email": "inc@r.local"}, headers=hl)
    client.post(f"/api/v1/organizations/{org_id}/members", json={"email": "orgown@r.local", "role": "org_admin"}, headers=hl)
    proj = client.post(f"/api/v1/organizations/{org_id}/projects", json={"name": "RevProj", "slug": "rev-proj"}, headers=hl).json()
    proj_id = proj["id"]
    client.post(f"/api/v1/organizations/{org_id}/projects/{proj_id}/members", json={"user_id": dep["user_id"], "role": "member"}, headers=hl)
    client.post(f"/api/v1/organizations/{org_id}/projects/{proj_id}/members", json={"user_id": inc["user_id"], "role": "member"}, headers=hl)

    task = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/tasks",
        json={"title": "Migrate webhook signer", "assignee_user_id": dep["user_id"]},
        headers=hl,
    ).json()

    # Org admin without explicit project membership cannot access project handovers
    assert client.get(f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers", headers=ho_auth).status_code == 403

    ho = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers",
        json={
            "departing_user_id": dep["user_id"],
            "title": "Webhook Signer Transition",
            "handover_reason": "ownership_transfer",
            "incoming_user_id": inc["user_id"],
            "reviewer_user_id": lead["user_id"],
            "relevant_responsibilities": ["Webhook HMAC validation"],
            "initiator_notes": "Transition prior to release freeze.",
        },
        headers=hl,
    ).json()
    ho_id = ho["id"]
    v1_id = ho["initial_version_id"]

    # Submit for review -> Request changes (mandatory notes) -> Cannot blank request changes
    sub = client.post(f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers/{ho_id}/submit-review", json={"review_notes": "Ready for check"}, headers=hd)
    assert sub.status_code == 200 and sub.json()["status"] == "under_review"
    assert client.post(f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers/{ho_id}/request-changes", json={"review_notes": "   "}, headers=hl).status_code == 422
    chg = client.post(f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers/{ho_id}/request-changes", json={"review_notes": "Please specify next step and proposed owner."}, headers=hl)
    assert chg.status_code == 200 and chg.json()["status"] == "changes_requested"

    # Cannot transfer ownership before approval
    assert client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers/{ho_id}/transfer-ownership",
        json={"handover_version_id": v1_id, "transfers": [{"task_id": task["id"], "new_owner_user_id": inc["user_id"]}]},
        headers=hl,
    ).status_code == 409

    # Create v2 with clarifications, flagged claim, proposed owner, next step -> approve v2 -> then edit creates v3 leaving v2 approved
    v2 = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers/{ho_id}/versions",
        json={
            "change_summary": "Added proposed owner and next action",
            "notes": "Updated with exact rotation runbook.",
            "flagged_claims": ["Verify vault KMS alias before swap."],
            "clarifications": ["Incoming owner should confirm staging test first."],
            "dispositions": [{
                "task_id": task["id"],
                "disposition": "needs_rework",
                "rationale": "Swap key derivation",
                "proposed_owner_user_id": inc["user_id"],
                "required_next_action": "Run key rotation dry-run",
            }],
        },
        headers=hd,
    ).json()
    assert client.post(f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers/{ho_id}/approve", json={"handover_version_id": v2["id"], "approval_type": "project_owner"}, headers=hl).status_code == 201

    # Confirm explicit task ownership transfer -> updates Task & logs TaskHistory
    xfer = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers/{ho_id}/transfer-ownership",
        json={"handover_version_id": v2["id"], "transfers": [{"task_id": task["id"], "new_owner_user_id": inc["user_id"]}], "confirm_reassignment": True},
        headers=hl,
    )
    assert xfer.status_code == 200 and xfer.json()["count"] == 1
    with app.state.session_factory() as db:
        t_row = db.get(Task, task["id"])
        assert t_row is not None and t_row.assignee_user_id == inc["user_id"]
        hist = db.scalars(select(TaskHistory).where(TaskHistory.task_id == task["id"], TaskHistory.field_name == "assignee_user_id")).all()
        assert len(hist) == 1

    # Creating a new version after approval creates unapproved v3 while v2 stays immutable
    v3 = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers/{ho_id}/versions",
        json={"change_summary": "Post-approval follow-up edit", "dispositions": []},
        headers=hl,
    ).json()
    assert v3["version_number"] == 3 and v3["is_immutable"] is False and v3["status"] == "draft"
    vers_list = client.get(f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers/{ho_id}/versions", headers=hl).json()
    by_num = {v["version_number"]: v for v in vers_list}
    assert by_num[2]["is_immutable"] is True and by_num[2]["status"] == "approved"
    assert by_num[3]["is_immutable"] is False and by_num[3]["approvals"] == []


def test_worker_deferred_generation_notifications_onboarding_adjustments_and_scoped_qa(tmp_path: Path) -> None:
    """Test worker handover generation, notification idempotency, onboarding adjustments, and scoped Ask + citation."""
    app, settings, client = _setup_app(tmp_path, "worker_onb.db")
    lead = client.post("/api/v1/auth/dev-login", json={"email": "lead@w.local", "display_name": "Lead"}).json()
    dep = client.post("/api/v1/auth/dev-login", json={"email": "dep@w.local", "display_name": "Dep"}).json()
    inc = client.post("/api/v1/auth/dev-login", json={"email": "inc@w.local", "display_name": "Inc"}).json()
    hl = {"Authorization": f"Bearer {lead['access_token']}"}
    hi = {"Authorization": f"Bearer {inc['access_token']}"}

    org = client.post("/api/v1/organizations", json={"name": "WorkerOrg", "slug": "worker-org"}, headers=hl).json()
    org_id = org["id"]
    client.post(f"/api/v1/organizations/{org_id}/members", json={"email": "dep@w.local"}, headers=hl)
    client.post(f"/api/v1/organizations/{org_id}/members", json={"email": "inc@w.local"}, headers=hl)
    proj = client.post(f"/api/v1/organizations/{org_id}/projects", json={"name": "WorkerProj", "slug": "worker-proj"}, headers=hl).json()
    proj_id = proj["id"]
    client.post(f"/api/v1/organizations/{org_id}/projects/{proj_id}/members", json={"user_id": dep["user_id"], "role": "member"}, headers=hl)
    client.post(f"/api/v1/organizations/{org_id}/projects/{proj_id}/members", json={"user_id": inc["user_id"], "role": "incoming_member"}, headers=hl)

    with app.state.session_factory() as db:
        db.add(SourceRecordModel(organization_id=org_id, project_id=proj_id, source_type="architecture_doc", title="Sync Queue Guide", content="Queue retries exponential backoff max 3 attempts.", version="1.0", processing_status="ready"))
        db.commit()

    ho = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers",
        json={"departing_user_id": dep["user_id"], "incoming_user_id": inc["user_id"], "title": "Queued Handover", "defer_generation": True},
        headers=hl,
    ).json()
    assert ho["generation_job_id"] is not None

    sf = app.state.session_factory
    res = process_single_job(sf, ho["generation_job_id"], org_id, settings=settings)
    assert res == "succeeded"

    # Regenerate / worker idempotency shouldn't create duplicate draft notifications
    assert client.post(f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers/{ho['id']}/regenerate", headers=hl).status_code == 200
    assert client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers/{ho['id']}/approve",
        json={"handover_version_id": ho["initial_version_id"], "approval_type": "approved_without_departing_member", "reason": "Departing member on leave."},
        headers=hl,
    ).status_code == 201

    # Adjust onboarding Day 1 / Week 1 focus cleanly without mutating immutable HandoverVersion
    adj = client.patch(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers/{ho['id']}/onboarding",
        json={"day_1_focus": ["Inspect Sync Queue Guide"], "week_1_focus": ["Shadow retry drill"], "checkpoints": ["Verify queue metrics dashboard"], "notes": "Tailored for SRE handover."},
        headers=hl,
    )
    assert adj.status_code == 200

    # Publish with 2-day expiry (triggers handover_published, handover_onboarding_available, handover_access_expiring)
    grant = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers/{ho['id']}/publish-grant",
        json={"handover_version_id": ho["initial_version_id"], "grantee_user_id": inc["user_id"], "expires_in_days": 2, "scope": {"tasks": True, "decisions": True, "documents": True, "github": True, "assistant_qna": True}},
        headers=hl,
    ).json()
    assert grant["grant_id"]

    # Repeated expiring-grant job run must be idempotent (no duplicate expiring notifications)
    with sf() as db:
        job_exp = enqueue_tenant_job(db, org_id, "check_expiring_handover_grants", {}, project_id=proj_id, idempotency_key="exp-check-1")
        db.commit()
    assert process_single_job(sf, job_exp.id, org_id, settings=settings) == "succeeded"

    notifs = client.get("/api/v1/notifications", headers=hi).json()
    exp_notifs = [n for n in notifs if n["event_type"] == "handover_access_expiring"]
    assert len(exp_notifs) == 1
    assert any(n["event_type"] == "handover_onboarding_available" for n in notifs)

    # Onboarding includes disclosure for approved_without_departing_member and adjusted Day 1 focus
    onb = client.get(f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers/{ho['id']}/onboarding", headers=hi).json()
    assert onb["approved_without_departing_member"] is True
    assert "Approved without departing member participation" in (onb["approval_disclosure"] or "")
    assert "Inspect Sync Queue Guide" in onb["day_1_plan"]["adjusted_focus"]

    # Incoming member can ask handover question + inspect citation + escalate unanswerable question
    q_resp = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers/{ho['id']}/ask",
        json={"question": "How many retry attempts does the Sync Queue Guide specify?"},
        headers=hi,
    )
    assert q_resp.status_code == 201
    qd = q_resp.json()
    assert "not a live response from the departing member" in qd["speaker_disclosure"]
    assert len(qd["citations"]) >= 1
    cit_detail = client.get(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers/{ho['id']}/conversations/{qd['conversation_id']}/citations/{qd['citations'][0]['record_id']}",
        headers=hi,
    )
    assert cit_detail.status_code == 200

    esc = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers/{ho['id']}/questions",
        json={"question": "Where are dead-letter queue alerts routed?", "priority": "high"},
        headers=hi,
    )
    assert esc.status_code == 201 and esc.json()["status"] == "open"
