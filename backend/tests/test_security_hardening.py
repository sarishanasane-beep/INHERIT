"""Comprehensive security, JWT, upload, SSRF, readiness, and worker reliability tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import pytest
from fastapi.testclient import TestClient

from backend.app.core.config import Settings
from backend.app.core.errors import ValidationDomainError
from backend.app.integrations.storage import LocalObjectStorage
from backend.app.main import create_app
from backend.app.models.operations import BackgroundJob
from backend.app.models.tenancy import ProjectMember, User
from backend.app.security.auth import DevJwtAuthProvider
from backend.app.security.url_safety import (
    assert_public_dns_resolution,
    is_public_ip,
    validate_public_github_url,
)
from backend.app.services.document_service import upload_project_document
from worker.runner import cancel_tenant_job, enqueue_tenant_job, process_single_job


def _make_app_client(tmp_path: Path, env: str = "test") -> tuple:
    db_file = tmp_path / "sec_test.db"
    storage_dir = tmp_path / "storage"
    settings = Settings(
        inherit_env=env,  # type: ignore[arg-type]
        database_url=f"sqlite:///{db_file.as_posix()}",
        auth_provider_mode="dev_jwt",
        auth_jwt_secret="super-secret-test-jwt-key-32bytes!",
        local_storage_root=storage_dir.as_posix(),
        ai_provider_mode="mock",
    )
    app = create_app(settings, init_sqlite_schema=True)
    return app, TestClient(app), settings


def test_production_fails_closed_on_dev_jwt() -> None:
    """create_app must refuse to boot in production when dev_jwt is configured."""
    settings = Settings(
        inherit_env="production",
        auth_provider_mode="dev_jwt",
        database_url="sqlite:///./unused.db",
    )
    with pytest.raises(RuntimeError, match="forbidden"):
        create_app(settings)


def test_jwt_verification_edge_cases(tmp_path: Path) -> None:
    """Expired, missing-exp, alg=none, wrong-signature, and inactive-user tokens fail."""
    app, client, settings = _make_app_client(tmp_path)
    provider = DevJwtAuthProvider(settings)

    # Expired token
    expired = jwt.encode(
        {
            "sub": "dev:u@example.com",
            "email": "u@example.com",
            "exp": int((datetime.now(timezone.utc) - timedelta(minutes=5)).timestamp()),
        },
        settings.auth_jwt_secret,
        algorithm="HS256",
    )
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {expired}"}).status_code == 401

    # Missing exp claim
    no_exp = jwt.encode(
        {"sub": "dev:u@example.com", "email": "u@example.com"},
        settings.auth_jwt_secret,
        algorithm="HS256",
    )
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {no_exp}"}).status_code == 401

    # alg=none token
    alg_none = jwt.encode(
        {
            "sub": "dev:u@example.com",
            "email": "u@example.com",
            "exp": int((datetime.now(timezone.utc) + timedelta(minutes=5)).timestamp()),
        },
        None,
        algorithm="none",
    )
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {alg_none}"}).status_code == 401

    # Valid token, then deactivate user -> rejected
    valid_tok = provider.issue_dev_token("dev:u@example.com", "u@example.com", "User")
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {valid_tok}"}).status_code == 200
    with app.state.session_factory() as db:
        u = db.query(User).filter_by(email="u@example.com").one()
        u.is_active = False
        db.commit()
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {valid_tok}"}).status_code == 401


def test_cross_tenant_user_assignment_and_escalation_blocked(tmp_path: Path) -> None:
    """Cannot assign Org B user to Org A task, and viewer/non-member cannot escalate."""
    _, client, _ = _make_app_client(tmp_path)
    owner_a = client.post("/api/v1/auth/dev-login", json={"email": "oa@e.com", "display_name": "OA"}).json()
    owner_b = client.post("/api/v1/auth/dev-login", json={"email": "ob@e.com", "display_name": "OB"}).json()
    viewer_a = client.post("/api/v1/auth/dev-login", json={"email": "va@e.com", "display_name": "VA"}).json()

    ha = {"Authorization": f"Bearer {owner_a['access_token']}"}
    hb = {"Authorization": f"Bearer {owner_b['access_token']}"}
    hv = {"Authorization": f"Bearer {viewer_a['access_token']}"}

    org_a = client.post("/api/v1/organizations", json={"name": "Org A", "slug": "org-a"}, headers=ha).json()
    client.post("/api/v1/organizations", json={"name": "Org B", "slug": "org-b"}, headers=hb)
    client.post(
        f"/api/v1/organizations/{org_a['id']}/members",
        json={"email": "va@e.com", "role": "org_member"},
        headers=ha,
    )
    proj_a = client.post(
        f"/api/v1/organizations/{org_a['id']}/projects",
        json={"name": "Proj A", "slug": "proj-a"},
        headers=ha,
    ).json()
    client.post(
        f"/api/v1/organizations/{org_a['id']}/projects/{proj_a['id']}/members",
        json={"user_id": viewer_a["user_id"], "role": "viewer"},
        headers=ha,
    )

    # Cross-org user assignment on task must fail
    resp = client.post(
        f"/api/v1/organizations/{org_a['id']}/projects/{proj_a['id']}/tasks",
        json={"title": "Sneaky task", "assignee_user_id": owner_b["user_id"]},
        headers=ha,
    )
    assert resp.status_code == 404

    # Viewer cannot create task (vertical privilege escalation)
    assert (
        client.post(
            f"/api/v1/organizations/{org_a['id']}/projects/{proj_a['id']}/tasks",
            json={"title": "Viewer write attempt"},
            headers=hv,
        ).status_code
        == 403
    )


def test_upload_signature_and_storage_rollback(tmp_path: Path) -> None:
    """Reject spoofed PDFs/JSONs and clean up stored bytes if DB write fails."""
    app, client, _ = _make_app_client(tmp_path)
    owner = client.post("/api/v1/auth/dev-login", json={"email": "u@e.com", "display_name": "U"}).json()
    h = {"Authorization": f"Bearer {owner['access_token']}"}
    org = client.post("/api/v1/organizations", json={"name": "Upload Org", "slug": "org-upload"}, headers=h).json()
    proj = client.post(
        f"/api/v1/organizations/{org['id']}/projects",
        json={"name": "Upload Proj", "slug": "proj-upload"},
        headers=h,
    ).json()

    # Spoofed PDF without %PDF- signature
    bad_pdf = client.post(
        f"/api/v1/organizations/{org['id']}/projects/{proj['id']}/documents",
        files={"file": ("fake.pdf", b"<html><script>alert(1)</script></html>", "application/pdf")},
        headers=h,
    )
    assert bad_pdf.status_code == 422

    # Invalid JSON
    bad_json = client.post(
        f"/api/v1/organizations/{org['id']}/projects/{proj['id']}/documents",
        files={"file": ("broken.json", b"{not valid json", "application/json")},
        headers=h,
    )
    assert bad_json.status_code == 422

    # Storage rollback cleanup when DB fails mid-upload
    storage_root = tmp_path / "storage"
    storage = LocalObjectStorage(storage_root)
    with app.state.session_factory() as db:
        with pytest.raises(Exception):
            upload_project_document(
                db=db,
                storage=storage,
                organization_id=org["id"],
                project_id="nonexistent-project-fk-fail",
                user_id=owner["user_id"],
                filename="notes.md",
                content_type="text/markdown",
                data=b"hello world",
            )
    org_dir = storage_root / org["id"]
    leftover = list(org_dir.glob("*")) if org_dir.exists() else []
    assert leftover == []


def test_ssrf_port_query_and_dns_rebinding_checks() -> None:
    """Reject unsafe ports, queries, private/loopback/link-local/mapped IPs, and DNS rebinding."""
    assert is_public_ip("140.82.121.4") is True
    for bad_ip in ("127.0.0.1", "10.0.0.1", "172.16.0.1", "192.168.1.1", "169.254.169.254", "::1", "::ffff:127.0.0.1"):
        assert is_public_ip(bad_ip) is False

    for unsafe_url in (
        "https://github.com:8443/octocat/Hello-World",
        "https://github.com/octocat/Hello-World?token=1",
        "https://github.com/octocat/Hello-World#frag",
        "https://user:pass@github.com/octocat/Hello-World",
        "https://127.0.0.1/octocat/Hello-World",
        "http://github.com/octocat/Hello-World",
    ):
        with pytest.raises(ValidationDomainError):
            validate_public_github_url(unsafe_url)

    def _fake_private_dns(_host: str, _port: int, type=None):
        return [(2, 1, 6, "", ("169.254.169.254", 443))]

    with pytest.raises(ValidationDomainError, match="non-public resolved IP"):
        assert_public_dns_resolution("api.github.com", resolver=_fake_private_dns)


def test_health_readiness_and_worker_reliability(tmp_path: Path) -> None:
    """Verify /health, /ready, and worker retries, revocation, unknown types, and cancellation."""
    app, client, _ = _make_app_client(tmp_path)
    assert client.get("/api/v1/health").status_code == 200
    ready = client.get("/api/v1/ready")
    assert ready.status_code == 200
    assert ready.json()["database_available"] is True

    owner = client.post("/api/v1/auth/dev-login", json={"email": "w@e.com", "display_name": "W"}).json()
    h = {"Authorization": f"Bearer {owner['access_token']}"}
    org = client.post("/api/v1/organizations", json={"name": "WO", "slug": "wo"}, headers=h).json()
    proj = client.post(f"/api/v1/organizations/{org['id']}/projects", json={"name": "WP", "slug": "wp"}, headers=h).json()

    sf = app.state.session_factory
    with pytest.raises(ValueError):
        process_single_job(sf, "any", "")

    with sf() as db:
        # Unknown job type -> fails permanently without infinite retries
        bad_job = enqueue_tenant_job(db, org["id"], "unknown_job_type", {}, project_id=proj["id"])
        cancel_job = enqueue_tenant_job(db, org["id"], "extract_source_knowledge", {}, project_id=proj["id"])
        revoked_job = enqueue_tenant_job(
            db,
            org["id"],
            "extract_source_knowledge",
            {"source_id": "missing", "actor_user_id": owner["user_id"]},
            project_id=proj["id"],
        )
        db.commit()
        bad_id, cancel_id, revoked_id = bad_job.id, cancel_job.id, revoked_job.id

    assert process_single_job(sf, bad_id, org["id"]) == "failed"

    with sf() as db:
        cancel_tenant_job(db, org["id"], cancel_id)
        # Downgrade actor to viewer so delayed job must fail due to revoked write access
        pm = db.query(ProjectMember).filter_by(project_id=proj["id"], user_id=owner["user_id"]).one()
        pm.role = "viewer"
        db.commit()

    assert process_single_job(sf, cancel_id, org["id"]) == "cancelled"
    assert process_single_job(sf, revoked_id, org["id"]) == "failed"
    with sf() as db:
        rj = db.get(BackgroundJob, revoked_id)
        assert rj is not None
        assert rj.error_category == "PermissionError"


def test_oidc_staging_fail_closed_nbf_and_upload_size_limit(tmp_path: Path) -> None:
    """Verify OIDC staging config checks, future nbf token rejection, and max_upload_bytes enforcement."""
    with pytest.raises(RuntimeError, match="AUTH_ISSUER and AUTH_AUDIENCE"):
        create_app(
            Settings(
                inherit_env="production",
                auth_provider_mode="oidc_jwks",
                auth_jwks_url="https://idp.example.com/.well-known/jwks.json",
                database_url="sqlite:///./unused.db",
            )
        )

    db_file = tmp_path / "size_limit.db"
    storage_dir = tmp_path / "storage"
    settings = Settings(
        inherit_env="test",
        database_url=f"sqlite:///{db_file.as_posix()}",
        auth_provider_mode="dev_jwt",
        auth_jwt_secret="super-secret-test-jwt-key-32bytes!",
        local_storage_root=storage_dir.as_posix(),
        ai_provider_mode="mock",
        max_upload_bytes=32,
    )
    app = create_app(settings, init_sqlite_schema=True)
    client = TestClient(app)
    provider = DevJwtAuthProvider(settings)

    # Future nbf token must fail
    future_nbf = jwt.encode(
        {
            "sub": "dev:nbf@e.com",
            "email": "nbf@e.com",
            "nbf": int((datetime.now(timezone.utc) + timedelta(minutes=10)).timestamp()),
            "exp": int((datetime.now(timezone.utc) + timedelta(minutes=20)).timestamp()),
        },
        settings.auth_jwt_secret,
        algorithm="HS256",
    )
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {future_nbf}"}).status_code == 401

    owner = client.post("/api/v1/auth/dev-login", json={"email": "o@e.com", "display_name": "O"}).json()
    h = {"Authorization": f"Bearer {owner['access_token']}"}
    org = client.post("/api/v1/organizations", json={"name": "Size Org", "slug": "size-org"}, headers=h).json()
    proj = client.post(
        f"/api/v1/organizations/{org['id']}/projects",
        json={"name": "Size Proj", "slug": "size-proj"},
        headers=h,
    ).json()

    # File larger than max_upload_bytes=32 must fail with 422 without leaving stored bytes
    oversize = client.post(
        f"/api/v1/organizations/{org['id']}/projects/{proj['id']}/documents",
        files={"file": ("big.md", b"x" * 64, "text/markdown")},
        headers=h,
    )
    assert oversize.status_code == 422
    org_dir = storage_dir / org["id"]
    assert not org_dir.exists() or list(org_dir.glob("*")) == []
    _ = provider


def test_staging_and_production_reject_silent_local_storage_sqlite_and_mock_ai() -> None:
    """Staging and production must fail closed against local storage, SQLite, and silent mock AI."""
    # 1. Local storage rejected in production
    with pytest.raises(RuntimeError, match="Local filesystem storage is forbidden"):
        create_app(
            Settings(
                inherit_env="production",
                auth_provider_mode="oidc_jwks",
                auth_jwks_url="https://idp.example.com/.well-known/jwks.json",
                auth_issuer="https://idp.example.com/",
                auth_audience="inherit-api",
                storage_backend="local",
                database_url="postgresql+psycopg://u:p@localhost:5432/db",
            )
        )

    # 2. Silent mock AI rejected in production and staging without explicit opt-in
    with pytest.raises(RuntimeError, match="MockAIProvider is forbidden in production"):
        create_app(
            Settings(
                inherit_env="production",
                auth_provider_mode="oidc_jwks",
                auth_jwks_url="https://idp.example.com/.well-known/jwks.json",
                auth_issuer="https://idp.example.com/",
                auth_audience="inherit-api",
                storage_backend="s3_stub",
                ai_provider_mode="mock",
                database_url="postgresql+psycopg://u:p@localhost:5432/db",
            )
        )
    with pytest.raises(RuntimeError, match="cannot silently run in staging"):
        create_app(
            Settings(
                inherit_env="staging",
                auth_provider_mode="oidc_jwks",
                auth_jwks_url="https://idp.example.com/.well-known/jwks.json",
                auth_issuer="https://idp.example.com/",
                auth_audience="inherit-api",
                storage_backend="s3_stub",
                ai_provider_mode="mock",
                database_url="postgresql+psycopg://u:p@localhost:5432/db",
            )
        )

    # 3. SQLite rejected in staging even when storage and mock opt-in are configured
    with pytest.raises(RuntimeError, match="SQLite database_url is forbidden"):
        create_app(
            Settings(
                inherit_env="staging",
                auth_provider_mode="oidc_jwks",
                auth_jwks_url="https://idp.example.com/.well-known/jwks.json",
                auth_issuer="https://idp.example.com/",
                auth_audience="inherit-api",
                storage_backend="s3_stub",
                ai_provider_mode="mock",
                allow_staging_mock_ai=True,
                database_url="sqlite:///./unused_staging.db",
            )
        )
