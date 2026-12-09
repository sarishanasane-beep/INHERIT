"""Comprehensive transaction lifecycle, rollback, pooled cleanup, and user/tenant context regression tests.

Note: These tests run on SQLite/SQLAlchemy in local dev to verify ORM flush order,
exception rollback, session cleanup, and pooled connection hygiene. Live PostgreSQL
FORCE ROW LEVEL SECURITY policy enforcement is tested separately in test_postgresql_rls.py.
"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.orm import Session as OrmSession

from backend.app.core.config import Settings
from backend.app.core.logging import org_id_ctx
from backend.app.db.session import clear_tenant_context, set_tenant_context, set_user_context, tenant_transaction
from backend.app.main import create_app
from backend.app.models.collaboration import Task
from backend.app.models.operations import Notification
from backend.app.models.tenancy import OrganizationMember, Project


def _make_app_and_client(tmp_path: Path):
    db_file = tmp_path / "tx_lifecycle.db"
    settings = Settings(
        inherit_env="test",
        database_url=f"sqlite:///{db_file.as_posix()}",
        auth_provider_mode="dev_jwt",
        auth_jwt_secret="tx-lifecycle-secret-key-at-least-32-bytes",
        local_storage_root=(tmp_path / "storage").as_posix(),
        ai_provider_mode="mock",
    )
    app = create_app(settings, init_sqlite_schema=True)
    return app, TestClient(app)


def _login(client: TestClient, email: str, name: str) -> tuple[dict[str, str], str]:
    resp = client.post("/api/v1/auth/dev-login", json={"email": email, "display_name": name})
    assert resp.status_code == 200
    data = resp.json()
    return {"Authorization": f"Bearer {data['access_token']}"}, data["user_id"]


def test_transaction_commit_precedes_response_and_cleanup_starts_no_tx(tmp_path: Path) -> None:
    """E & L: Commits persist before returning HTTP response, and cleanup leaves no open tx."""
    app, client = _make_app_and_client(tmp_path)
    headers, user_id = _login(client, "tx1@example.com", "TX One")

    org = client.post(
        "/api/v1/organizations",
        json={"name": "TX Org", "slug": "tx-org"},
        headers=headers,
    )
    assert org.status_code == 201
    org_id = org.json()["id"]

    # Immediately visible in an independent session without sharing caller session
    with app.state.session_factory() as verifier_db:
        member = verifier_db.scalar(
            select(OrganizationMember).where(
                OrganizationMember.organization_id == org_id,
                OrganizationMember.user_id == user_id,
            )
        )
        assert member is not None
        assert member.role == "org_owner"

    # Cleanup helper after commit must clear metadata without opening a new transaction
    with app.state.session_factory() as db:
        set_tenant_context(db, org_id)
        set_user_context(db, user_id)
        _ = db.scalar(select(OrganizationMember).limit(1))
        assert db.in_transaction() is True
        db.commit()
        assert db.in_transaction() is False
        clear_tenant_context(db)
        assert db.info.get("organization_id") is None
        assert db.info.get("user_id") is None
        assert db.in_transaction() is False


def test_failed_request_rolls_back_and_preserves_clean_pool(tmp_path: Path) -> None:
    """F, G & H: Failed route rolls back writes cleanly and does not poison subsequent requests."""
    app, client = _make_app_and_client(tmp_path)
    headers_a, _ = _login(client, "txa@example.com", "TX A")
    headers_b, _ = _login(client, "txb@example.com", "TX B")

    org_a = client.post(
        "/api/v1/organizations", json={"name": "Pool Org A", "slug": "pool-org-a"}, headers=headers_a
    ).json()
    proj_a = client.post(
        f"/api/v1/organizations/{org_a['id']}/projects",
        json={"name": "Pool Proj A", "slug": "pool-proj-a"},
        headers=headers_a,
    ).json()

    org_b = client.post(
        "/api/v1/organizations", json={"name": "Pool Org B", "slug": "pool-org-b"}, headers=headers_b
    ).json()
    proj_b = client.post(
        f"/api/v1/organizations/{org_b['id']}/projects",
        json={"name": "Pool Proj B", "slug": "pool-proj-b"},
        headers=headers_b,
    ).json()

    # Force a mid-flush error after Task object creation inside POST /tasks
    def _explode_on_task_flush(session: OrmSession, _ctx, _instances) -> None:
        for obj in session.new:
            if isinstance(obj, Task) and obj.title == "Rollback Trigger Task":
                raise RuntimeError("Simulated mid-flush failure")

    event.listen(OrmSession, "before_flush", _explode_on_task_flush)
    client_no_raise = TestClient(app, raise_server_exceptions=False)
    try:
        failed = client_no_raise.post(
            f"/api/v1/organizations/{org_a['id']}/projects/{proj_a['id']}/tasks",
            json={"title": "Rollback Trigger Task", "description": "Must roll back"},
            headers=headers_a,
        )
        assert failed.status_code == 500
    finally:
        event.remove(OrmSession, "before_flush", _explode_on_task_flush)

    # Request contextvar must be reset and rolled-back task must NOT exist
    assert org_id_ctx.get() is None
    with app.state.session_factory() as db:
        assert db.scalar(select(Task).where(Task.title == "Rollback Trigger Task")) is None

    # Reused engine/pool handles Org B cleanly immediately after Org A failure
    ok_b = client.post(
        f"/api/v1/organizations/{org_b['id']}/projects/{proj_b['id']}/tasks",
        json={"title": "Clean Org B Task", "description": "Isolated"},
        headers=headers_b,
    )
    assert ok_b.status_code == 201
    assert ok_b.json()["organization_id"] == org_b["id"]


def test_user_context_non_tenant_routes_and_notification_flush_order(tmp_path: Path) -> None:
    """J, K & M: Non-tenant routes, notification read updates, and worker context remain isolated."""
    app, client = _make_app_and_client(tmp_path)
    headers_owner, _ = _login(client, "notify_owner@example.com", "Owner")
    headers_target, target_id = _login(client, "notify_target@example.com", "Target")

    assert client.get("/api/v1/health").status_code == 200
    assert client.get("/api/v1/ready").status_code == 200
    assert client.get("/api/v1/auth/me", headers=headers_owner).status_code == 200

    org = client.post(
        "/api/v1/organizations", json={"name": "Notif Org", "slug": "notif-org"}, headers=headers_owner
    ).json()
    client.post(
        f"/api/v1/organizations/{org['id']}/members",
        json={"email": "notify_target@example.com", "role": "org_member"},
        headers=headers_owner,
    )
    proj = client.post(
        f"/api/v1/organizations/{org['id']}/projects",
        json={"name": "Notif Proj", "slug": "notif-proj"},
        headers=headers_owner,
    ).json()
    client.post(
        f"/api/v1/organizations/{org['id']}/projects/{proj['id']}/members",
        json={"user_id": target_id, "role": "member"},
        headers=headers_owner,
    )

    notifs = client.get("/api/v1/notifications", headers=headers_target).json()
    assert len(notifs) == 1
    notif_id = notifs[0]["id"]

    # Marking notification read updates Notification while user context stays active through flush
    seen_user_contexts: list[str | None] = []

    def _capture_notif_flush(session: OrmSession, _ctx, _instances) -> None:
        for obj in session.dirty:
            if isinstance(obj, Notification):
                seen_user_contexts.append(session.info.get("user_id"))

    event.listen(OrmSession, "before_flush", _capture_notif_flush)
    try:
        mark = client.post(f"/api/v1/notifications/{notif_id}/read", headers=headers_target)
        assert mark.status_code == 200
    finally:
        event.remove(OrmSession, "before_flush", _capture_notif_flush)

    assert seen_user_contexts == [target_id]

    # Worker transaction establishes and cleans up tenant context independently
    with tenant_transaction(app.state.session_factory, org["id"]) as wdb:
        assert wdb.info.get("organization_id") == org["id"]
        assert wdb.scalar(select(Project).where(Project.id == proj["id"])) is not None
    assert org_id_ctx.get() is None


def test_app_domain_error_rolls_back_and_clears_context(tmp_path: Path) -> None:
    """Domain errors (403/422) after ORM staging must roll back writes and reset context."""
    app, client = _make_app_and_client(tmp_path)
    headers_owner, _ = _login(client, "dom_owner@example.com", "Domain Owner")
    headers_mem, mem_id = _login(client, "dom_mem@example.com", "Domain Member")

    org = client.post(
        "/api/v1/organizations", json={"name": "Dom Org", "slug": "dom-org"}, headers=headers_owner
    ).json()
    client.post(
        f"/api/v1/organizations/{org['id']}/members",
        json={"email": "dom_mem@example.com", "role": "org_member"},
        headers=headers_owner,
    )
    proj = client.post(
        f"/api/v1/organizations/{org['id']}/projects",
        json={"name": "Dom Proj", "slug": "dom-proj"},
        headers=headers_owner,
    ).json()
    client.post(
        f"/api/v1/organizations/{org['id']}/projects/{proj['id']}/members",
        json={"user_id": mem_id, "role": "viewer"},
        headers=headers_owner,
    )

    # Viewer attempting write returns 403 and leaves zero tasks & clean request context
    denied = client.post(
        f"/api/v1/organizations/{org['id']}/projects/{proj['id']}/tasks",
        json={"title": "Denied Viewer Task", "description": ""},
        headers=headers_mem,
    )
    assert denied.status_code == 403
    assert org_id_ctx.get() is None
    with app.state.session_factory() as db:
        assert db.scalar(select(Task).where(Task.title == "Denied Viewer Task")) is None
