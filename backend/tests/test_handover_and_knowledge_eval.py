"""Handover lifecycle edge-case tests and Knowledge Engine retrieval evaluation."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.ai.retrieval.keyword_search import search_project_knowledge
from backend.app.core.config import Settings
from backend.app.main import create_app
from backend.app.models.handover import HandoverAccessGrant
from backend.app.models.knowledge import SourceRecordModel
from backend.app.models.tenancy import Organization, OrganizationMember, Project, ProjectMember, User


def _setup_client(tmp_path: Path):
    db_file = tmp_path / "handover_eval.db"
    settings = Settings(
        inherit_env="test",
        database_url=f"sqlite:///{db_file.as_posix()}",
        auth_provider_mode="dev_jwt",
        auth_jwt_secret="super-secret-eval-jwt-key-32bytes!",
        local_storage_root=(tmp_path / "storage").as_posix(),
        ai_provider_mode="mock",
    )
    app = create_app(settings, init_sqlite_schema=True)
    return app, TestClient(app)


def test_handover_stale_version_duplicate_approval_and_expiry(tmp_path: Path) -> None:
    """Verify stale-version approval rejection, duplicate approval rejection, and grant expiry."""
    app, client = _setup_client(tmp_path)
    lead = client.post("/api/v1/auth/dev-login", json={"email": "lead@h.com", "display_name": "Lead"}).json()
    dep = client.post("/api/v1/auth/dev-login", json={"email": "dep@h.com", "display_name": "Dep"}).json()
    inc = client.post("/api/v1/auth/dev-login", json={"email": "inc@h.com", "display_name": "Inc"}).json()

    hl = {"Authorization": f"Bearer {lead['access_token']}"}
    hd = {"Authorization": f"Bearer {dep['access_token']}"}
    hi = {"Authorization": f"Bearer {inc['access_token']}"}

    org = client.post("/api/v1/organizations", json={"name": "HO Org", "slug": "ho-org"}, headers=hl).json()
    org_id = org["id"]
    client.post(f"/api/v1/organizations/{org_id}/members", json={"email": "dep@h.com"}, headers=hl)
    client.post(f"/api/v1/organizations/{org_id}/members", json={"email": "inc@h.com"}, headers=hl)
    proj = client.post(
        f"/api/v1/organizations/{org_id}/projects",
        json={"name": "HO Proj", "slug": "ho-proj"},
        headers=hl,
    ).json()
    proj_id = proj["id"]
    client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/members",
        json={"user_id": dep["user_id"], "role": "member"},
        headers=hl,
    )
    client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/members",
        json={"user_id": inc["user_id"], "role": "incoming_member"},
        headers=hl,
    )

    task = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/tasks",
        json={"title": "Legacy adapter", "assignee_user_id": dep["user_id"]},
        headers=hl,
    ).json()

    ho = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers",
        json={"departing_user_id": dep["user_id"], "title": "Transition"},
        headers=hl,
    ).json()
    ho_id = ho["id"]
    v1_id = ho["initial_version_id"]

    # Create v2 -> v1 becomes superseded
    v2 = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers/{ho_id}/versions",
        json={
            "change_summary": "Mark task drop.",
            "dispositions": [{"task_id": task["id"], "disposition": "drop", "rationale": "Replaced"}],
        },
        headers=hl,
    ).json()

    # Approving superseded v1 must fail (409)
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers/{ho_id}/approve",
            json={"handover_version_id": v1_id, "approval_type": "project_owner"},
            headers=hl,
        ).status_code
        == 409
    )

    # Dual approval on v2: departing member then project owner
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers/{ho_id}/approve",
            json={"handover_version_id": v2["id"], "approval_type": "departing_member"},
            headers=hd,
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers/{ho_id}/approve",
            json={"handover_version_id": v2["id"], "approval_type": "project_owner"},
            headers=hl,
        ).status_code
        == 201
    )

    # Duplicate approval on v2 rejected
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers/{ho_id}/approve",
            json={"handover_version_id": v2["id"], "approval_type": "project_owner"},
            headers=hl,
        ).status_code
        == 409
    )

    # Publish + grant, verify onboarding works, then expire grant -> 403
    grant = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers/{ho_id}/publish-grant",
        json={"handover_version_id": v2["id"], "grantee_user_id": inc["user_id"], "expires_in_days": 7},
        headers=hl,
    ).json()
    assert (
        client.get(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers/{ho_id}/onboarding",
            headers=hi,
        ).status_code
        == 200
    )

    with app.state.session_factory() as db:
        g = db.get(HandoverAccessGrant, grant["grant_id"])
        assert g is not None
        g.expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)
        db.commit()

    assert (
        client.get(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers/{ho_id}/onboarding",
            headers=hi,
        ).status_code
        == 403
    )


def test_knowledge_retrieval_benchmark_and_abstention(tmp_path: Path) -> None:
    """Measure keyword retrieval precision, cross-project isolation, and abstention accuracy."""
    app, _ = _setup_client(tmp_path)
    with app.state.session_factory() as db:
        u = User(external_subject="eval-u", email="eval@e.com", display_name="Eval")
        db.add(u)
        db.flush()
        org = Organization(name="Eval Org", slug="eval-org", owner_user_id=u.id)
        db.add(org)
        db.flush()
        db.add(OrganizationMember(organization_id=org.id, user_id=u.id, role="org_owner"))
        p1 = Project(organization_id=org.id, name="P1", slug="p1", created_by_user_id=u.id)
        p2 = Project(organization_id=org.id, name="P2", slug="p2", created_by_user_id=u.id)
        db.add_all([p1, p2])
        db.flush()
        db.add_all(
            [
                ProjectMember(organization_id=org.id, project_id=p1.id, user_id=u.id, role="project_owner"),
                ProjectMember(organization_id=org.id, project_id=p2.id, user_id=u.id, role="project_owner"),
            ]
        )
        s_hmac = SourceRecordModel(
            organization_id=org.id,
            project_id=p1.id,
            source_type="architecture_doc",
            title="HMAC Ingress Auth",
            content="Edge devices sign requests using HMAC-SHA256 headers verified at HTTP ingress.",
            version="1.0",
        )
        s_other_proj = SourceRecordModel(
            organization_id=org.id,
            project_id=p2.id,
            source_type="overview",
            title="Project 2 Billing Secret",
            content="Billing reconciliation runs via stripe_webhook_worker in Project 2.",
            version="1.0",
        )
        db.add_all([s_hmac, s_other_proj])
        db.commit()

        # Relevant query hits P1 source
        hits_relevant = search_project_knowledge(db, org.id, p1.id, "How does HMAC ingress work?", u.id)
        assert len(hits_relevant) == 1
        assert hits_relevant[0].record_id == s_hmac.id

        # Cross-project query inside P1 must NOT return P2's stripe_webhook_worker
        hits_cross = search_project_knowledge(db, org.id, p1.id, "stripe_webhook_worker billing", u.id)
        assert hits_cross == []

        # Irrelevant / unanswerable query returns 0 hits (abstention trigger)
        hits_absent = search_project_knowledge(db, org.id, p1.id, "What is the lunch menu?", u.id)
        assert hits_absent == []
