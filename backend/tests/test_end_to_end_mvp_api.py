"""End-to-end API, document security, knowledge engine, handover, and worker tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.core.config import Settings
from backend.app.core.errors import ValidationDomainError
from backend.app.main import create_app
from backend.app.security.url_safety import validate_public_github_url
from worker.runner import enqueue_tenant_job, process_single_job


def _make_app_and_client(tmp_path: Path):
    db_file = tmp_path / "mvp_e2e.db"
    storage_dir = tmp_path / "storage"
    settings = Settings(
        inherit_env="test",
        database_url=f"sqlite:///{db_file.as_posix()}",
        auth_provider_mode="dev_jwt",
        auth_jwt_secret="test-secret-key-at-least-32-bytes-long",
        local_storage_root=storage_dir.as_posix(),
        ai_provider_mode="mock",
    )
    app = create_app(settings, init_sqlite_schema=True)
    return app, TestClient(app)


def _login(client: TestClient, email: str, name: str) -> tuple[dict[str, str], str]:
    resp = client.post("/api/v1/auth/dev-login", json={"email": email, "display_name": name})
    assert resp.status_code == 200
    data = resp.json()
    return {"Authorization": f"Bearer {data['access_token']}"}, data["user_id"]


def test_full_mvp_knowledge_and_handover_journey(tmp_path: Path) -> None:
    """Exercise full user journey from org creation through incoming member onboarding."""
    app, client = _make_app_and_client(tmp_path)

    h_owner, owner_id = _login(client, "lead@example.com", "Project Lead")
    h_departing, departing_id = _login(client, "departing@example.com", "Departing Dev")
    h_incoming, incoming_id = _login(client, "incoming@example.com", "Incoming Dev")

    # 1. Org & Project setup
    org = client.post(
        "/api/v1/organizations",
        json={"name": "Acme Eng", "slug": "acme-eng"},
        headers=h_owner,
    ).json()
    org_id = org["id"]
    client.post(
        f"/api/v1/organizations/{org_id}/members",
        json={"email": "departing@example.com", "role": "org_member"},
        headers=h_owner,
    )
    client.post(
        f"/api/v1/organizations/{org_id}/members",
        json={"email": "incoming@example.com", "role": "org_member"},
        headers=h_owner,
    )

    proj = client.post(
        f"/api/v1/organizations/{org_id}/projects",
        json={
            "name": "Telemetry Core",
            "slug": "telemetry-core",
            "description": "Edge telemetry gateway.",
            "tech_stack": "Python, FastAPI, React",
        },
        headers=h_owner,
    ).json()
    proj_id = proj["id"]

    client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/members",
        json={"user_id": departing_id, "role": "member"},
        headers=h_owner,
    )
    client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/members",
        json={"user_id": incoming_id, "role": "incoming_member"},
        headers=h_owner,
    )

    # 2. Tasks, history, decisions, open questions, Code Map
    task = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/tasks",
        json={
            "title": "Finish idempotency dedup",
            "description": "Pending sink idempotency key check.",
            "status": "in_progress",
            "priority": "high",
            "assignee_user_id": departing_id,
        },
        headers=h_departing,
    ).json()
    client.patch(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/tasks/{task['id']}",
        json={"status": "blocked"},
        headers=h_departing,
    )
    history = client.get(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/tasks/{task['id']}/history",
        headers=h_owner,
    ).json()
    assert len(history) == 2

    client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/decisions",
        json={
            "title": "ADR-1: Reject malformed batches at ingress",
            "context": "Edge devices occasionally emit truncated JSON.",
            "problem": "Downstream consumers cannot roll back partial batches.",
            "alternatives": ["Dead-letter whole batch", "Partial ingest"],
            "chosen_solution": "Return HTTP 400 at ingress.",
            "rationale": "Prevents corrupt analytics intervals.",
            "status": "accepted",
        },
        headers=h_departing,
    )
    client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/questions",
        json={"question": "Who owns overnight dead-letter alerts?"},
        headers=h_owner,
    )
    client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/code-map/components",
        json={
            "name": "IngressValidator",
            "component_type": "service",
            "repo_path": "backend/ingress.py",
            "owner_user_id": departing_id,
        },
        headers=h_departing,
    )

    # 3. Document upload safety & versioning
    bad_upload = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/documents",
        files={"file": ("malware.exe", b"MZ...", "application/octet-stream")},
        headers=h_departing,
    )
    assert bad_upload.status_code == 422

    doc_resp = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/documents",
        files={
            "file": (
                "architecture.md",
                b"IngressValidator enforces HMAC signatures and rejects malformed payloads at HTTP ingress.",
                "text/markdown",
            )
        },
        data={"title": "Gateway Architecture"},
        headers=h_departing,
    )
    assert doc_resp.status_code == 201
    doc_id = doc_resp.json()["id"]
    dl_resp = client.get(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/documents/{doc_id}/download",
        headers=h_owner,
    )
    assert dl_resp.status_code == 200
    assert dl_resp.headers["x-content-type-options"] == "nosniff"
    assert b"HMAC signatures" in dl_resp.content

    # 4. Knowledge extraction + validation + correction history
    sources = client.get(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/knowledge/sources",
        headers=h_owner,
    ).json()
    arch_source = next(s for s in sources if "Gateway Architecture" in s["title"])
    extracted = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/knowledge/extract",
        json={"source_id": arch_source["id"]},
        headers=h_owner,
    ).json()
    assert len(extracted) == 1
    assert extracted[0]["validation_status"] == "verified_against_source"

    fact_id = extracted[0]["id"]
    corr = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/knowledge/facts/{fact_id}/corrections",
        json={
            "reason": "Clarify HTTP 400 status code.",
            "suggested_correction": "IngressValidator enforces HMAC signatures and returns HTTP 400 on malformed payloads.",
        },
        headers=h_departing,
    ).json()
    res_corr = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/knowledge/corrections/{corr['id']}/resolve",
        json={"action": "accept", "resolution_notes": "Confirmed against ADR-1."},
        headers=h_owner,
    )
    assert res_corr.status_code == 200
    facts_after = client.get(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/knowledge/facts",
        headers=h_owner,
    ).json()
    assert any(f["id"] == fact_id and f["validation_status"] == "superseded" for f in facts_after)

    # 5. AI Assistant grounded answer & abstention
    grounded = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/assistant/ask",
        json={"question": "How does IngressValidator handle malformed batches?"},
        headers=h_owner,
    ).json()
    assert grounded["evidence_count"] >= 1
    assert "Grounded summary" in grounded["answer"]

    abstained = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/assistant/ask",
        json={"question": "What is the secret chocolate recipe?"},
        headers=h_owner,
    ).json()
    assert abstained["evidence_count"] == 0
    assert "Insufficient evidence" in abstained["answer"]

    # 6. Member card & Handover versioning + unavailable departing member approval + scoped onboarding
    card = client.get(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/member-cards/{departing_id}",
        headers=h_owner,
    ).json()
    assert "IngressValidator" in card["owned_components"]

    ho = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers",
        json={"departing_user_id": departing_id, "title": "Departing Dev Handover"},
        headers=h_owner,
    ).json()
    ho_id = ho["id"]

    # Incoming member CANNOT view draft handover onboarding before publish + grant
    assert (
        client.get(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers/{ho_id}/onboarding",
            headers=h_incoming,
        ).status_code
        == 403
    )

    # Create v2 with explicit needs_rework disposition (and verify invalid "completed" fails)
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers/{ho_id}/versions",
            json={
                "change_summary": "Invalid disposition test",
                "dispositions": [{"task_id": task["id"], "disposition": "completed"}],
            },
            headers=h_owner,
        ).status_code
        == 422
    )
    v2 = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers/{ho_id}/versions",
        json={
            "change_summary": "Clarified sink idempotency rework plan.",
            "notes": "Rework sink deduplication.",
            "dispositions": [
                {
                    "task_id": task["id"],
                    "disposition": "needs_rework",
                    "rationale": "Needs deterministic sink key schema.",
                }
            ],
        },
        headers=h_owner,
    ).json()

    # Unavailable departing member approval requires non-empty reason
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers/{ho_id}/approve",
            json={
                "handover_version_id": v2["id"],
                "approval_type": "approved_without_departing_member",
                "reason": "   ",
            },
            headers=h_owner,
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers/{ho_id}/approve",
            json={
                "handover_version_id": v2["id"],
                "approval_type": "approved_without_departing_member",
                "reason": "Departing developer already exited organization.",
            },
            headers=h_owner,
        ).status_code
        == 201
    )

    # Publish & grant scoped access to incoming member
    grant = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers/{ho_id}/publish-grant",
        json={
            "handover_version_id": v2["id"],
            "grantee_user_id": incoming_id,
            "expires_in_days": 14,
        },
        headers=h_owner,
    ).json()

    # Incoming member can access onboarding, cannot access normal project tasks
    onboarding = client.get(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers/{ho_id}/onboarding",
        headers=h_incoming,
    )
    assert onboarding.status_code == 200
    assert onboarding.json()["version_number"] == 2
    assert (
        client.get(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/tasks",
            headers=h_incoming,
        ).status_code
        == 403
    )

    # Acknowledge, then revoke grant and confirm immediate revocation
    ack = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers/{ho_id}/acknowledge",
        json={"handover_version_id": v2["id"], "notes": "Reviewed and understood."},
        headers=h_incoming,
    )
    assert ack.status_code == 201

    client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers/{ho_id}/grants/{grant['grant_id']}/revoke",
        headers=h_owner,
    )
    assert (
        client.get(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/handovers/{ho_id}/onboarding",
            headers=h_incoming,
        ).status_code
        == 403
    )

    # 7. Worker job idempotency & tenant execution
    sf = app.state.session_factory
    with sf() as db:
        job = enqueue_tenant_job(
            db,
            org_id,
            "extract_source_knowledge",
            {"source_id": arch_source["id"], "actor_user_id": owner_id},
            project_id=proj_id,
            idempotency_key=f"extract:{arch_source['id']}",
        )
        job_dup = enqueue_tenant_job(
            db,
            org_id,
            "extract_source_knowledge",
            {"source_id": arch_source["id"], "actor_user_id": owner_id},
            project_id=proj_id,
            idempotency_key=f"extract:{arch_source['id']}",
        )
        assert job.id == job_dup.id
        db.commit()
        job_id = job.id

    assert process_single_job(sf, job_id, org_id) == "succeeded"


def test_github_url_ssrf_validation() -> None:
    """Public GitHub validator permits only clean HTTPS github.com/<owner>/<repo> URLs."""
    assert (
        validate_public_github_url("https://github.com/octocat/Hello-World.git")
        == "https://github.com/octocat/Hello-World"
    )
    for unsafe in (
        "http://github.com/octocat/Hello-World",
        "https://127.0.0.1/octocat/Hello-World",
        "https://localhost/octocat/Hello-World",
        "https://evil.example.com/octocat/Hello-World",
        "file:///etc/passwd",
    ):
        with pytest.raises(ValidationDomainError):
            validate_public_github_url(unsafe)


def test_extended_workflow_endpoints_and_seed_idempotency(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify completed workflow CRUD/detail endpoints and idempotent demo seed."""
    app, client = _make_app_and_client(tmp_path)
    h_owner, owner_id = _login(client, "owner2@example.com", "Owner")
    h_member, member_id = _login(client, "dev2@example.com", "Member")
    h_viewer, viewer_id = _login(client, "viewer2@example.com", "Viewer")

    org = client.post(
        "/api/v1/organizations", json={"name": "Beta Org", "slug": "beta-org"}, headers=h_owner
    ).json()
    org_id = org["id"]
    for email in ("dev2@example.com", "viewer2@example.com"):
        client.post(
            f"/api/v1/organizations/{org_id}/members",
            json={"email": email, "role": "org_member"},
            headers=h_owner,
        )

    proj = client.post(
        f"/api/v1/organizations/{org_id}/projects",
        json={"name": "Gateway", "slug": "gateway"},
        headers=h_owner,
    ).json()
    proj_id = proj["id"]
    client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/members",
        json={"user_id": member_id, "role": "member"},
        headers=h_owner,
    )
    client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/members",
        json={"user_id": viewer_id, "role": "viewer"},
        headers=h_owner,
    )

    # PATCH project
    assert (
        client.patch(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}",
            json={"status": "active"},
            headers=h_viewer,
        ).status_code
        == 403
    )
    patched_proj = client.patch(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}",
        json={"name": "Gateway v2", "goals": "99.9% uptime", "status": "active"},
        headers=h_owner,
    )
    assert patched_proj.status_code == 200
    assert patched_proj.json()["name"] == "Gateway v2"
    assert patched_proj.json()["status"] == "active"

    # Task due_date + dependencies GET
    t1 = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/tasks",
        json={"title": "Upstream contract", "priority": "medium"},
        headers=h_owner,
    ).json()
    t2 = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/tasks",
        json={
            "title": "Consumer worker",
            "priority": "high",
            "due_date": "2027-01-15T12:00:00Z",
        },
        headers=h_member,
    ).json()
    assert t2["due_date"] is not None
    dep_add = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/tasks/{t2['id']}/dependencies",
        json={"depends_on_task_id": t1["id"]},
        headers=h_member,
    )
    assert dep_add.status_code == 201
    deps = client.get(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/tasks/{t2['id']}/dependencies",
        headers=h_viewer,
    )
    assert deps.status_code == 200
    assert len(deps.json()) == 1
    assert deps.json()[0]["depends_on_task_id"] == t1["id"]

    # PATCH decision
    dec = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/decisions",
        json={
            "title": "ADR-2",
            "context": "Need queue retry limit.",
            "problem": "Unbounded retries.",
            "chosen_solution": "Cap at 3 retries.",
            "rationale": "Avoid poison loop.",
            "status": "proposed",
        },
        headers=h_member,
    ).json()
    dec_patch = client.patch(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/decisions/{dec['id']}",
        json={"status": "accepted", "rationale": "Verified in load test."},
        headers=h_owner,
    )
    assert dec_patch.status_code == 200
    assert dec_patch.json()["status"] == "accepted"

    # PATCH code component
    comp = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/code-map/components",
        json={"name": "Worker", "component_type": "worker", "repo_path": "worker/main.py"},
        headers=h_member,
    ).json()
    comp_patch = client.patch(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/code-map/components/{comp['id']}",
        json={"owner_user_id": member_id, "description": "Handles queue retries."},
        headers=h_owner,
    )
    assert comp_patch.status_code == 200
    assert comp_patch.json()["owner_user_id"] == member_id

    # Document upload + delete
    doc = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/documents",
        files={"file": ("runbook.md", b"Retry cap is 3 attempts before DLQ.", "text/markdown")},
        data={"title": "Retry Runbook"},
        headers=h_member,
    ).json()
    sources = client.get(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/knowledge/sources",
        headers=h_owner,
    ).json()
    src_id = sources[-1]["id"] if "Retry Runbook" in sources[-1]["title"] else sources[0]["id"]
    facts = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/knowledge/extract",
        json={"source_id": src_id},
        headers=h_owner,
    ).json()
    fact_id = facts[0]["id"]

    filtered_facts = client.get(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/knowledge/facts",
        params={"validation_status": "verified_against_source"},
        headers=h_owner,
    )
    assert filtered_facts.status_code == 200
    assert any(f["id"] == fact_id for f in filtered_facts.json())

    fact_detail = client.get(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/knowledge/facts/{fact_id}",
        headers=h_owner,
    )
    assert fact_detail.status_code == 200
    assert len(fact_detail.json()["sources"]) >= 1

    # Private assistant conversations isolation
    ask = client.post(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/assistant/ask",
        json={"question": "What is the retry cap?"},
        headers=h_member,
    )
    assert ask.status_code == 201
    member_convos = client.get(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/assistant/conversations",
        headers=h_member,
    ).json()
    owner_convos = client.get(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/assistant/conversations",
        headers=h_owner,
    ).json()
    assert len(member_convos) == 1
    assert len(owner_convos) == 0

    # Delete document cleanly
    del_resp = client.delete(
        f"/api/v1/organizations/{org_id}/projects/{proj_id}/documents/{doc['id']}",
        headers=h_owner,
    )
    assert del_resp.status_code == 200
    assert (
        client.get(
            f"/api/v1/organizations/{org_id}/projects/{proj_id}/documents/{doc['id']}/download",
            headers=h_owner,
        ).status_code
        == 404
    )

    # Seed idempotency check in isolated temp DB
    seed_db = tmp_path / "seed_test.db"
    seed_storage = tmp_path / "seed_storage"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{seed_db.as_posix()}")
    monkeypatch.setenv("LOCAL_STORAGE_ROOT", seed_storage.as_posix())
    from backend.app.core.config import get_settings
    from scripts.seed_dev_db import seed_local_db

    get_settings.cache_clear()
    try:
        seed_local_db()
        seed_local_db()
    finally:
        get_settings.cache_clear()
