"""Multi-tenancy, composite FK, RLS migration SQL, and privacy-boundary tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

from backend.app.core.config import Settings
from backend.app.db.session import create_db_engine, create_session_factory, tenant_transaction
from backend.app.main import create_app
from backend.app.models.collaboration import Task
from backend.app.models.tenancy import Organization, OrganizationMember, Project, User


def _make_client(tmp_path: Path) -> TestClient:
    db_file = tmp_path / "tenancy_test.db"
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
    return TestClient(app)


def _login(client: TestClient, email: str, name: str) -> tuple[str, str]:
    resp = client.post(
        "/api/v1/auth/dev-login",
        json={"email": email, "display_name": name},
    )
    assert resp.status_code == 200
    data = resp.json()
    return data["access_token"], data["user_id"]


def test_composite_fk_prevents_cross_org_project_link(tmp_path: Path) -> None:
    """Database composite FK rejects linking a child Task in Org A to a Project in Org B."""
    db_file = tmp_path / "fk_test.db"
    engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    from backend.app.db.base import Base

    Base.metadata.create_all(bind=engine)
    sf = create_session_factory(engine)

    with tenant_transaction(sf, "bootstrap") as db:
        user = User(external_subject="sub-1", email="u1@example.com", display_name="U1")
        db.add(user)
        db.flush()

        org_a = Organization(name="Org A", slug="org-a", owner_user_id=user.id)
        org_b = Organization(name="Org B", slug="org-b", owner_user_id=user.id)
        db.add_all([org_a, org_b])
        db.flush()

        proj_b = Project(
            organization_id=org_b.id,
            name="Project B",
            slug="proj-b",
            created_by_user_id=user.id,
        )
        db.add(proj_b)
        db.flush()
        org_a_id = org_a.id
        proj_b_id = proj_b.id
        user_id = user.id

    with pytest.raises(IntegrityError):
        with tenant_transaction(sf, org_a_id) as db:
            bad_task = Task(
                organization_id=org_a_id,
                project_id=proj_b_id,
                title="Cross-org task attempt",
                creator_user_id=user_id,
            )
            db.add(bad_task)
            db.flush()


def test_cross_tenant_isolation_and_privacy_boundaries(tmp_path: Path) -> None:
    """Verify Org A cannot touch Org B, Org Owner needs project membership, and AI chats stay private."""
    client = _make_client(tmp_path)

    token_a, user_a_id = _login(client, "owner_a@example.com", "Owner A")
    token_b, user_b_id = _login(client, "owner_b@example.com", "Owner B")
    token_mem, mem_id = _login(client, "member_a@example.com", "Member A")

    headers_a = {"Authorization": f"Bearer {token_a}"}
    headers_b = {"Authorization": f"Bearer {token_b}"}
    headers_mem = {"Authorization": f"Bearer {token_mem}"}

    org_a = client.post(
        "/api/v1/organizations",
        json={"name": "Tenant A", "slug": "tenant-a"},
        headers=headers_a,
    ).json()
    org_b = client.post(
        "/api/v1/organizations",
        json={"name": "Tenant B", "slug": "tenant-b"},
        headers=headers_b,
    ).json()

    # Add Member A to Org A and create a project where Member A is Project Owner (Owner A is NOT added)
    client.post(
        f"/api/v1/organizations/{org_a['id']}/members",
        json={"email": "member_a@example.com", "role": "org_member"},
        headers=headers_a,
    )
    proj_a = client.post(
        f"/api/v1/organizations/{org_a['id']}/projects",
        json={"name": "Alpha", "slug": "alpha"},
        headers=headers_mem,
    ).json()

    # 1. Cross-tenant isolation: Owner B cannot access Org A's project or audit logs
    assert (
        client.get(
            f"/api/v1/organizations/{org_a['id']}/projects",
            headers=headers_b,
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/v1/organizations/{org_a['id']}/projects/{proj_a['id']}/tasks",
            headers=headers_b,
        ).status_code
        == 404
    )

    # 2. Organization owner does NOT automatically get project content access
    assert (
        client.get(
            f"/api/v1/organizations/{org_a['id']}/projects/{proj_a['id']}/tasks",
            headers=headers_a,
        ).status_code
        == 403
    )

    # 3. Add Owner A to proj_a, then Member A creates a private_ai conversation via assistant
    client.post(
        f"/api/v1/organizations/{org_a['id']}/projects/{proj_a['id']}/members",
        json={"user_id": user_a_id, "role": "member"},
        headers=headers_mem,
    )
    ask_resp = client.post(
        f"/api/v1/organizations/{org_a['id']}/projects/{proj_a['id']}/assistant/ask",
        json={"question": "What is confidential in my private chat?"},
        headers=headers_mem,
    )
    assert ask_resp.status_code == 201
    convo_id = ask_resp.json()["conversation_id"]

    # Owner A cannot list or read Member A's private_ai conversation
    convos_seen_by_a = client.get(
        f"/api/v1/organizations/{org_a['id']}/projects/{proj_a['id']}/conversations",
        headers=headers_a,
    ).json()
    assert all(c["id"] != convo_id for c in convos_seen_by_a)
    assert (
        client.get(
            f"/api/v1/organizations/{org_a['id']}/projects/{proj_a['id']}/conversations/{convo_id}/messages",
            headers=headers_a,
        ).status_code
        == 403
    )


def test_rls_migration_file_covers_tenant_tables() -> None:
    """Verify PostgreSQL RLS migration explicitly protects all tenant-owned tables."""
    rls_file = Path("backend/migrations/versions/20261209_0002_postgresql_rls.py")
    content = rls_file.read_text(encoding="utf-8")
    assert "ENABLE ROW LEVEL SECURITY" in content
    assert "FORCE ROW LEVEL SECURITY" in content
    assert "current_setting('app.current_organization_id', true)" in content
    for table in ("projects", "tasks", "documents", "knowledge_facts", "handovers", "audit_logs"):
        assert f'"{table}"' in content


def test_transactional_route_preserves_tenant_context_until_commit_flush(tmp_path: Path) -> None:
    """Ensure un-flushed tenant ORM writes flush during commit BEFORE tenant context is cleared."""
    from sqlalchemy import event
    from sqlalchemy.orm import Session as OrmSession

    client = _make_client(tmp_path)
    token, _ = _login(client, "rls_flush_check@example.com", "Flush Check")

    observed_contexts: list[str | None] = []

    def _record_before_flush(session: OrmSession, _flush_context, _instances) -> None:
        for obj in session.new:
            if isinstance(obj, OrganizationMember):
                observed_contexts.append(session.info.get("organization_id"))

    event.listen(OrmSession, "before_flush", _record_before_flush)
    try:
        resp = client.post(
            "/api/v1/organizations",
            json={"name": "Flush Org", "slug": "flush-org"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.status_code == 201
        org_id = resp.json()["id"]
    finally:
        event.remove(OrmSession, "before_flush", _record_before_flush)

    assert observed_contexts == [org_id]
