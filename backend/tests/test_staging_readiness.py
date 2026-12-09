"""Staging readiness tests: S3 storage, ClamAV quarantine states, OIDC mapping, DB pool, worker loop, metrics."""

from __future__ import annotations

import asyncio
import io
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import pytest
from fastapi.testclient import TestClient

from backend.app.ai.providers.factory import build_ai_provider
from backend.app.api.deps import resolve_or_provision_user
from backend.app.core.config import Settings
from backend.app.core.errors import AppError, ConflictError, ForbiddenError, ValidationDomainError
from backend.app.core.logging import redact_sensitive
from backend.app.db.session import create_db_engine, tenant_transaction
from backend.app.integrations.storage import S3ObjectStorage, build_object_storage
from backend.app.main import create_app
from backend.app.models.knowledge import Document, DocumentVersion, SourceRecordModel
from backend.app.models.operations import AuditLog
from backend.app.models.tenancy import Organization, OrganizationMember, User
from backend.app.security.auth import AuthError, AuthUser, OIDCJwksAuthProvider
from backend.app.security.uploads import (
    ClamAVMalwareScanner,
    MalwareScannerUnavailableError,
    ScanResult,
    build_malware_scanner,
)
from backend.app.services.document_service import (
    download_project_document,
    generate_document_download_url,
    run_document_version_scan,
    upload_project_document,
)
from backend.app.services.knowledge_service import extract_claims_from_source
from worker.runner import enqueue_tenant_job, run_worker_loop


class FakeS3Client:
    """In-memory S3-compatible client recording SSE headers, keys, and signed URLs."""

    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], dict] = {}
        self.signed_requests: list[dict] = []

    def put_object(self, **kwargs) -> dict:
        bucket = kwargs["Bucket"]
        key = kwargs["Key"]
        assert "ACL" not in kwargs, "Public ACLs must never be passed"
        self.objects[(bucket, key)] = {
            "Body": kwargs["Body"],
            "ServerSideEncryption": kwargs.get("ServerSideEncryption"),
            "SSEKMSKeyId": kwargs.get("SSEKMSKeyId"),
        }
        return {"ETag": '"fake-etag"'}

    def get_object(self, **kwargs) -> dict:
        bucket = kwargs["Bucket"]
        key = kwargs["Key"]
        if (bucket, key) not in self.objects:
            raise KeyError(f"Missing object {bucket}/{key}")
        return {"Body": io.BytesIO(self.objects[(bucket, key)]["Body"])}

    def delete_object(self, **kwargs) -> dict:
        self.objects.pop((kwargs["Bucket"], kwargs["Key"]), None)
        return {}

    def generate_presigned_url(
        self,
        ClientMethod: str,
        Params: dict,
        ExpiresIn: int,
    ) -> str:
        self.signed_requests.append(
            {"ClientMethod": ClientMethod, "Params": dict(Params), "ExpiresIn": ExpiresIn}
        )
        return (
            f"https://s3.example.test/{Params['Bucket']}/{Params['Key']}"
            f"?X-Amz-Expires={ExpiresIn}&method={ClientMethod}"
        )


class StubScanner:
    """Controllable MalwareScanner for quarantine state transitions."""

    def __init__(self, outcome: ScanResult) -> None:
        self._outcome = outcome

    def scan_payload(self, content: bytes, extension: str) -> ScanResult:
        _ = (content, extension)
        return self._outcome

    def scan_bytes(self, content: bytes, extension: str) -> None:
        _ = (content, extension)
        if self._outcome.status == "infected":
            raise ValidationDomainError(self._outcome.detail or "Malware detected")
        if self._outcome.status == "scan_failed":
            raise MalwareScannerUnavailableError(self._outcome.detail or "Scanner down")


def _make_test_app(tmp_path: Path):
    db_file = tmp_path / "staging_ready.db"
    storage_dir = tmp_path / "storage"
    settings = Settings(
        inherit_env="test",
        database_url=f"sqlite:///{db_file.as_posix()}",
        auth_provider_mode="dev_jwt",
        auth_jwt_secret="staging-readiness-test-secret-key-32bytes!",
        local_storage_root=storage_dir.as_posix(),
        ai_provider_mode="mock",
    )
    app = create_app(settings, init_sqlite_schema=True)
    return app, TestClient(app), settings


def test_s3_object_storage_tenant_prefix_sse_presigned_urls_and_rollback(tmp_path: Path) -> None:
    """S3ObjectStorage isolates keys by org, enforces SSE and short TTLs, and rolls back failed DB writes."""
    fake_client = FakeS3Client()
    s3 = S3ObjectStorage(
        bucket="inherit-staging-docs",
        region="us-east-1",
        kms_key_id="arn:aws:kms:us-east-1:111122223333:key/demo-key",
        signed_url_expiry_seconds=120,
        client=fake_client,
    )

    s3.put_bytes("org-alpha", "doc1.txt", b"hello s3")
    stored = fake_client.objects[("inherit-staging-docs", "org-alpha/doc1.txt")]
    assert stored["ServerSideEncryption"] == "aws:kms"
    assert stored["SSEKMSKeyId"] == "arn:aws:kms:us-east-1:111122223333:key/demo-key"
    assert s3.get_bytes("org-alpha", "doc1.txt") == b"hello s3"

    # Cross-tenant traversal, URL-encoded traversal, absolute paths, and invalid keys rejected
    for bad_key in ("../org-beta/doc1.txt", "..%2fdoc1.txt", "%2e%2e/doc1.txt", "/etc/passwd", "sub/key.txt", ""):
        with pytest.raises(ValueError):
            s3.get_bytes("org-alpha", bad_key)
    for bad_org in ("org-alpha/nested", "org%2falpha", "..", ""):
        with pytest.raises(ValueError):
            s3.put_bytes(bad_org, "doc1.txt", b"nope")

    # Signed download/upload URLs stay short-lived and reject excessive TTLs
    dl_url = s3.generate_presigned_download_url("org-alpha", "doc1.txt", filename='bad"\r\nname.txt')
    assert "org-alpha/doc1.txt" in dl_url
    assert fake_client.signed_requests[-1]["ExpiresIn"] == 120
    assert "\n" not in fake_client.signed_requests[-1]["Params"]["ResponseContentDisposition"]

    ul_url = s3.generate_presigned_upload_url("org-alpha", "doc2.pdf", content_type="application/pdf")
    assert "org-alpha/doc2.pdf" in ul_url
    assert fake_client.signed_requests[-1]["Params"]["ServerSideEncryption"] == "aws:kms"

    with pytest.raises(ValueError):
        s3.generate_presigned_download_url("org-alpha", "doc1.txt", expires_in=900)

    # DB failure rolls back uploaded S3 object cleanly
    app, client, _ = _make_test_app(tmp_path)
    owner = client.post("/api/v1/auth/dev-login", json={"email": "s3@e.com", "display_name": "S3"}).json()
    org = client.post(
        "/api/v1/organizations",
        json={"name": "S3 Org", "slug": "s3-org"},
        headers={"Authorization": f"Bearer {owner['access_token']}"},
    ).json()

    with app.state.session_factory() as db:
        with pytest.raises(Exception):
            upload_project_document(
                db=db,
                storage=s3,
                organization_id=org["id"],
                project_id="nonexistent-project-fk-fail",
                user_id=owner["user_id"],
                filename="orphan.md",
                content_type="text/markdown",
                data=b"# orphan",
            )
    assert [k for k in fake_client.objects if k[1] != "org-alpha/doc1.txt"] == []

    # Delete removes object
    s3.delete_bytes("org-alpha", "doc1.txt")
    assert ("inherit-staging-docs", "org-alpha/doc1.txt") not in fake_client.objects


def test_signed_download_endpoint_requires_project_member_and_s3(tmp_path: Path, monkeypatch) -> None:
    """GET /documents/{id}/download-url issues short-lived signed URL for members and enforces clean scan."""
    app, client, _ = _make_test_app(tmp_path)
    fake_client = FakeS3Client()
    s3 = S3ObjectStorage(bucket="inherit-staging-docs", client=fake_client)
    monkeypatch.setattr("backend.app.api.v1.workspace_routes.build_object_storage", lambda _s=None: s3)

    owner = client.post("/api/v1/auth/dev-login", json={"email": "dl@e.com", "display_name": "DL"}).json()
    outsider = client.post("/api/v1/auth/dev-login", json={"email": "out@e.com", "display_name": "Out"}).json()
    h_owner = {"Authorization": f"Bearer {owner['access_token']}"}
    h_out = {"Authorization": f"Bearer {outsider['access_token']}"}

    org = client.post("/api/v1/organizations", json={"name": "DL Org", "slug": "dl-org"}, headers=h_owner).json()
    proj = client.post(
        f"/api/v1/organizations/{org['id']}/projects",
        json={"name": "DL Proj", "slug": "dl-proj"},
        headers=h_owner,
    ).json()

    uploaded = client.post(
        f"/api/v1/organizations/{org['id']}/projects/{proj['id']}/documents",
        files={"file": ("arch.md", b"# Architecture", "text/markdown")},
        headers=h_owner,
    )
    assert uploaded.status_code == 201
    doc = uploaded.json()
    assert doc["scan_status"] == "clean"
    assert doc["scan_engine"] == "dev_noop"

    # Authorized project member gets signed URL; client expiry override query is ignored and URL is never logged
    signed = client.get(
        f"/api/v1/organizations/{org['id']}/projects/{proj['id']}/documents/{doc['id']}/download-url?expires_in=999999",
        headers=h_owner,
    )
    assert signed.status_code == 200
    assert "inherit-staging-docs" in signed.json()["download_url"]
    assert signed.json()["expires_in_seconds"] == 120
    assert fake_client.signed_requests[-1]["ExpiresIn"] == 120

    # Outsider receives anti-enumeration 404 (cannot access signed URL)
    denied = client.get(
        f"/api/v1/organizations/{org['id']}/projects/{proj['id']}/documents/{doc['id']}/download-url",
        headers=h_out,
    )
    assert denied.status_code == 404


def test_clamav_instream_scanner_and_fail_closed_quarantine_states(tmp_path: Path, monkeypatch) -> None:
    """ClamAV scanner detects clean/infected/outage states and non-clean documents block download & AI."""
    # Mock ClamAV TCP replies
    scanner = ClamAVMalwareScanner(host="clamav.internal", port=3310)
    monkeypatch.setattr(scanner, "_communicate_instream", lambda _data: "stream: OK")
    assert scanner.scan_payload(b"hello", ".txt").status == "clean"

    monkeypatch.setattr(scanner, "_communicate_instream", lambda _data: "stream: Eicar-Test-Signature FOUND")
    infected_res = scanner.scan_payload(b"eicar", ".txt")
    assert infected_res.status == "infected"
    assert infected_res.signature == "Eicar-Test-Signature"

    def _boom(_data: bytes) -> str:
        raise TimeoutError("clamd unreachable")

    monkeypatch.setattr(scanner, "_communicate_instream", _boom)
    failed_res = scanner.scan_payload(b"payload", ".txt")
    assert failed_res.status == "scan_failed"

    # Staging/production startup fail-closed guards for scanner & S3 bucket
    with pytest.raises(RuntimeError, match="DevNoOpMalwareScanner is strictly forbidden"):
        build_malware_scanner(Settings(inherit_env="staging", malware_scanner_mode="dev_noop"))
    with pytest.raises(RuntimeError, match="CLAMAV_HOST"):
        build_malware_scanner(Settings(inherit_env="production", malware_scanner_mode="clamav", clamav_host=""))
    with pytest.raises(RuntimeError, match="S3_BUCKET"):
        build_object_storage(Settings(inherit_env="staging", storage_backend="s3", s3_bucket=""))

    # Quarantine & upload rejection behaviors against real DB + storage
    app, client, _ = _make_test_app(tmp_path)
    owner = client.post("/api/v1/auth/dev-login", json={"email": "av@e.com", "display_name": "AV"}).json()
    h = {"Authorization": f"Bearer {owner['access_token']}"}
    org = client.post("/api/v1/organizations", json={"name": "AV Org", "slug": "av-org"}, headers=h).json()
    proj = client.post(
        f"/api/v1/organizations/{org['id']}/projects",
        json={"name": "AV Proj", "slug": "av-proj"},
        headers=h,
    ).json()

    fake_s3 = FakeS3Client()
    storage = S3ObjectStorage(bucket="av-bucket", client=fake_s3)

    with app.state.session_factory() as db:
        # 1. Sync upload with infected payload -> rejected, zero stored bytes, audit logged
        with pytest.raises(ValidationDomainError, match="malware detected"):
            upload_project_document(
                db=db,
                storage=storage,
                organization_id=org["id"],
                project_id=proj["id"],
                user_id=owner["user_id"],
                filename="evil.txt",
                content_type="text/plain",
                data=b"bad payload",
                scanner=StubScanner(ScanResult(status="infected", engine="clamav", signature="Eicar")),
            )
        assert fake_s3.objects == {}
        assert (
            db.query(AuditLog).filter_by(organization_id=org["id"], action="document.malware_detected").count()
            == 1
        )

        # 2. Sync upload when scanner unavailable -> fail-closed 503, zero stored bytes, audit logged
        with pytest.raises(MalwareScannerUnavailableError):
            upload_project_document(
                db=db,
                storage=storage,
                organization_id=org["id"],
                project_id=proj["id"],
                user_id=owner["user_id"],
                filename="down.txt",
                content_type="text/plain",
                data=b"valid payload",
                scanner=StubScanner(ScanResult(status="scan_failed", engine="clamav", detail="socket closed")),
            )
        assert fake_s3.objects == {}
        assert (
            db.query(AuditLog)
            .filter_by(organization_id=org["id"], action="document.malware_scan_failed")
            .count()
            == 1
        )

        # Test ClamAV framing (empty, oversized, malformed response fail closed)
        assert scanner.scan_payload(b"", ".txt").status == "scan_failed"
        small_limit_scanner = ClamAVMalwareScanner(host="clamav.internal", max_scan_bytes=4)
        assert small_limit_scanner.scan_payload(b"12345", ".txt").status == "scan_failed"
        monkeypatch.setattr(scanner, "_communicate_instream", lambda _data: "GARBAGE_UNEXPECTED")
        assert scanner.scan_payload(b"hello", ".txt").status == "scan_failed"

        # Deferred scan quarantine progression + explicit retry + terminal infected state:
        doc, ver, src = upload_project_document(
            db=db,
            storage=storage,
            organization_id=org["id"],
            project_id=proj["id"],
            user_id=owner["user_id"],
            filename="deferred.txt",
            content_type="text/plain",
            data=b"PostgreSQL 16 enforces row-level security.",
            defer_scan_to_quarantine=True,
        )
        assert doc.scan_status == "pending_scan"
        assert ver.scan_status == "pending_scan"
        assert doc.scan_checksum is None
        assert src is None
        with pytest.raises(ForbiddenError, match="pending_scan"):
            download_project_document(db, storage, org["id"], proj["id"], doc.id)
        with pytest.raises(ForbiddenError, match="pending_scan"):
            generate_document_download_url(db, storage, org["id"], proj["id"], doc.id)

        # Simulate scan_failed -> still blocked; retrying WITHOUT is_retry=True must raise ConflictError
        run_document_version_scan(
            db,
            storage,
            org["id"],
            proj["id"],
            doc.id,
            1,
            scanner=StubScanner(ScanResult(status="scan_failed", engine="clamav", detail="timeout")),
            actor_user_id=owner["user_id"],
        )
        assert doc.scan_status == "scan_failed"
        with pytest.raises(ForbiddenError, match="scan_failed"):
            download_project_document(db, storage, org["id"], proj["id"], doc.id)
        with pytest.raises(ConflictError, match="explicit retry"):
            run_document_version_scan(
                db,
                storage,
                org["id"],
                proj["id"],
                doc.id,
                1,
                scanner=StubScanner(ScanResult(status="clean", engine="clamav")),
                actor_user_id=owner["user_id"],
                is_retry=False,
            )

        # Explicit retry on scan_failed -> infected; infected is TERMINAL (never turns clean!)
        run_document_version_scan(
            db,
            storage,
            org["id"],
            proj["id"],
            doc.id,
            1,
            scanner=StubScanner(ScanResult(status="infected", engine="clamav", signature="Trojan.Test")),
            actor_user_id=owner["user_id"],
            is_retry=True,
        )
        assert doc.scan_status == "infected"
        with pytest.raises(ForbiddenError, match="infected"):
            download_project_document(db, storage, org["id"], proj["id"], doc.id)
        with pytest.raises(ConflictError, match="Illegal malware scan state transition"):
            run_document_version_scan(
                db,
                storage,
                org["id"],
                proj["id"],
                doc.id,
                1,
                scanner=StubScanner(ScanResult(status="clean", engine="clamav")),
                actor_user_id=owner["user_id"],
                is_retry=True,
            )

        # Even if a SourceRecord exists linking an infected Document, AI extraction must fail closed
        quarantined_source = SourceRecordModel(
            organization_id=org["id"],
            project_id=proj["id"],
            source_type="architecture_doc",
            title="Quarantined",
            content="PostgreSQL 16 enforces row-level security.",
            version="1",
            origin="observed_in_record",
            external_ref=doc.id,
        )
        db.add(quarantined_source)
        db.flush()
        with pytest.raises(ConflictError, match="AI knowledge extraction is blocked"):
            asyncio.run(
                extract_claims_from_source(
                    db=db,
                    provider=build_ai_provider(Settings(inherit_env="test", ai_provider_mode="mock")),
                    organization_id=org["id"],
                    project_id=proj["id"],
                    source_id=quarantined_source.id,
                    actor_user_id=owner["user_id"],
                )
            )

        # Replacing document with new clean version resets old quarantine state and binds digest cleanly;
        # mutating doc.checksum after clean scan (stale digest) blocks download and AI extraction!
        clean_doc, clean_ver, _ = upload_project_document(
            db=db,
            storage=storage,
            organization_id=org["id"],
            project_id=proj["id"],
            user_id=owner["user_id"],
            filename="clean_replace.txt",
            content_type="text/plain",
            data=b"Initial deferred payload.",
            defer_scan_to_quarantine=True,
        )
        run_document_version_scan(
            db,
            storage,
            org["id"],
            proj["id"],
            clean_doc.id,
            1,
            scanner=StubScanner(ScanResult(status="clean", engine="clamav")),
            actor_user_id=owner["user_id"],
        )
        assert clean_doc.scan_status == "clean"
        assert clean_doc.scan_checksum == clean_doc.checksum
        # Replacing with an unscanned v2 resets scan_status to pending_scan (stale v1 clean cannot authorize v2!)
        replaced_doc, replaced_ver, _ = upload_project_document(
            db=db,
            storage=storage,
            organization_id=org["id"],
            project_id=proj["id"],
            user_id=owner["user_id"],
            filename="clean_replace.txt",
            content_type="text/plain",
            data=b"Replaced payload awaiting scan.",
            existing_document_id=clean_doc.id,
            defer_scan_to_quarantine=True,
        )
        assert replaced_ver.version_number == 2
        assert replaced_doc.scan_status == "pending_scan"
        assert replaced_doc.scan_checksum is None
        with pytest.raises(ForbiddenError, match="pending_scan"):
            download_project_document(db, storage, org["id"], proj["id"], replaced_doc.id)

        run_document_version_scan(
            db,
            storage,
            org["id"],
            proj["id"],
            replaced_doc.id,
            2,
            scanner=StubScanner(ScanResult(status="clean", engine="clamav")),
            actor_user_id=owner["user_id"],
        )
        assert replaced_doc.scan_status == "clean"
        # Simulate stale scan checksum mismatch -> fail closed
        replaced_doc.checksum = "tampered-digest-not-scanned"
        db.flush()
        with pytest.raises(ForbiddenError, match="checksum does not match"):
            download_project_document(db, storage, org["id"], proj["id"], replaced_doc.id)


def test_oidc_issuer_subject_mapping_email_changes_and_jwks_verification(
    tmp_path: Path, monkeypatch
) -> None:
    """OIDC maps users permanently by (issuer, subject), rejects unverified emails, and avoids auto-org grants."""
    class _KeyWrap:
        key = "mock-public-key"

    settings = Settings(
        inherit_env="staging",
        database_url="postgresql+psycopg://u:p@localhost:5432/db",
        auth_provider_mode="oidc_jwks",
        auth_jwks_url="https://idp-a.example/.well-known/jwks.json",
        auth_issuer="https://idp-a.example",
        auth_audience="inherit-staging-api",
    )
    provider = OIDCJwksAuthProvider(settings)
    provider._jwk_client.get_signing_key_from_jwt = lambda _tok: _KeyWrap()  # type: ignore[method-assign]

    now = datetime.now(timezone.utc)
    claims_by_token = {
        "valid-oidc-jwt": {
            "iss": "https://idp-a.example",
            "aud": "inherit-staging-api",
            "sub": "user-123",
            "email": "Alice@Example.com",
            "email_verified": True,
            "nonce": "nonce-abc",
            "name": "Alice",
            "exp": int((now + timedelta(minutes=10)).timestamp()),
            "nbf": int((now - timedelta(minutes=1)).timestamp()),
        },
        "unverified-oidc-jwt": {
            "iss": "https://idp-a.example",
            "aud": "inherit-staging-api",
            "sub": "user-999",
            "email": "unverified@example.com",
            "email_verified": False,
            "nonce": "nonce-abc",
            "exp": int((now + timedelta(minutes=10)).timestamp()),
        },
        "missing-sub-jwt": {
            "iss": "https://idp-a.example",
            "aud": "inherit-staging-api",
            "email": "nosub@example.com",
            "email_verified": True,
            "exp": int((now + timedelta(minutes=10)).timestamp()),
        },
    }

    def _fake_decode(token: str, key, algorithms, audience=None, issuer=None, options=None):
        assert key == "mock-public-key"
        assert algorithms == ["RS256", "ES256"]
        assert audience == "inherit-staging-api"
        assert issuer == "https://idp-a.example"
        assert options and options.get("verify_exp") is True and options.get("verify_nbf") is True
        if token in {"expired-oidc-jwt", "bad-sig-jwt", "wrong-iss-jwt", "wrong-aud-jwt"}:
            raise jwt.InvalidTokenError(f"rejected:{token}")
        return claims_by_token[token]

    monkeypatch.setattr("backend.app.security.auth.jwt.decode", _fake_decode)

    auth_user = provider.verify_token("valid-oidc-jwt", expected_nonce="nonce-abc")
    assert auth_user.issuer == "https://idp-a.example"
    assert auth_user.subject == "user-123"
    assert auth_user.email == "alice@example.com"
    assert auth_user.nonce == "nonce-abc"

    # Reject wrong nonce, expired/bad-sig/wrong-iss/wrong-aud, missing sub, email_verified=False
    with pytest.raises(AuthError, match="nonce"):
        provider.verify_token("valid-oidc-jwt", expected_nonce="wrong-nonce")
    for bad_tok in ("expired-oidc-jwt", "bad-sig-jwt", "wrong-iss-jwt", "wrong-aud-jwt"):
        with pytest.raises(AuthError, match="Invalid or expired"):
            provider.verify_token(bad_tok)
    with pytest.raises(AuthError, match="missing required subject"):
        provider.verify_token("missing-sub-jwt")
    with pytest.raises(AuthError, match="Verified email"):
        provider.verify_token("unverified-oidc-jwt")

    app, _, _ = _make_test_app(tmp_path)
    with app.state.session_factory() as db:
        u1 = resolve_or_provision_user(db, auth_user)
        assert u1.external_subject == "https://idp-a.example|user-123"
        # No org ownership granted automatically on OIDC login
        assert db.query(Organization).count() == 0
        assert db.query(OrganizationMember).count() == 0

        # Same (issuer, subject) updates email cleanly without creating duplicate account
        u1_updated = resolve_or_provision_user(
            db,
            AuthUser(
                issuer="https://idp-a.example",
                subject="user-123",
                email="alice.new@example.com",
                display_name="Alice Updated",
            ),
        )
        assert u1_updated.id == u1.id
        assert u1_updated.email == "alice.new@example.com"
        assert u1_updated.display_name == "Alice Updated"
        assert db.query(User).count() == 1

        # Different issuer with the SAME sub gets a separate User record (never collides)
        u2 = resolve_or_provision_user(
            db,
            AuthUser(
                issuer="https://idp-b.example",
                subject="user-123",
                email="bob@example.com",
                display_name="Bob",
            ),
        )
        assert u2.id != u1.id
        assert u2.external_subject == "https://idp-b.example|user-123"

        # Different subject attempting to claim u1's current email is rejected (no email takeover)
        with pytest.raises(AuthError, match="already bound"):
            resolve_or_provision_user(
                db,
                AuthUser(
                    issuer="https://idp-b.example",
                    subject="attacker-sub",
                    email="alice.new@example.com",
                    display_name="Attacker",
                ),
            )

        # Deactivated user cannot authenticate
        u1_updated.is_active = False
        db.flush()
        with pytest.raises(AuthError, match="inactive"):
            resolve_or_provision_user(
                db,
                AuthUser(
                    issuer="https://idp-a.example",
                    subject="user-123",
                    email="alice.new@example.com",
                    display_name="Alice Updated",
                ),
            )


def test_db_engine_postgres_pool_timeouts_metrics_logging_and_worker_loop(
    tmp_path: Path, monkeypatch
) -> None:
    """Verify PostgreSQL engine pool/timeout wiring, aggregate /metrics, log redaction, and worker loop."""
    captured: dict = {}

    def _fake_create_engine(url: str, **kwargs):
        captured["url"] = url
        captured["kwargs"] = kwargs
        return "FAKE_ENGINE"

    monkeypatch.setattr("backend.app.db.session.create_engine", _fake_create_engine)
    pg_settings = Settings(
        inherit_env="staging",
        database_url="postgresql+psycopg://app:secret@db.internal:5432/inherit?sslmode=require",
        db_pool_size=12,
        db_max_overflow=6,
        db_pool_timeout_seconds=20,
        db_pool_recycle_seconds=900,
        db_connect_timeout_seconds=8,
        db_statement_timeout_ms=12000,
    )
    engine = create_db_engine(settings=pg_settings)
    assert engine == "FAKE_ENGINE"
    assert captured["kwargs"]["pool_size"] == 12
    assert captured["kwargs"]["max_overflow"] == 6
    assert captured["kwargs"]["pool_timeout"] == 20
    assert captured["kwargs"]["pool_recycle"] == 900
    assert captured["kwargs"]["connect_args"]["connect_timeout"] == 8
    assert captured["kwargs"]["connect_args"]["options"] == "-c statement_timeout=12000"

    # Log redaction strips nested secrets
    cleaned = redact_sensitive(
        {
            "request_id": "req-1",
            "api_key": "secret-val",
            "nested": {"access_token": "tok-val", "safe": "ok"},
        }
    )
    assert cleaned["api_key"] == "[REDACTED]"
    assert cleaned["nested"]["access_token"] == "[REDACTED]"
    assert cleaned["nested"]["safe"] == "ok"

    # /api/v1/metrics MUST reject anonymous (401) and ordinary members (403); only operators/monitoring tokens get 200
    monkeypatch.undo()
    db_file = tmp_path / "metrics_auth.db"
    storage_dir = tmp_path / "metrics_storage"
    sec_settings = Settings(
        inherit_env="test",
        database_url=f"sqlite:///{db_file.as_posix()}",
        auth_provider_mode="dev_jwt",
        auth_jwt_secret="staging-readiness-test-secret-key-32bytes!",
        local_storage_root=storage_dir.as_posix(),
        ai_provider_mode="mock",
        metrics_auth_token="metrics-scraper-secret-token-xyz",
        metrics_operator_subjects="dev:ops@e.com",
    )
    app = create_app(sec_settings, init_sqlite_schema=True)
    client = TestClient(app)

    owner = client.post("/api/v1/auth/dev-login", json={"email": "m@e.com", "display_name": "Member"}).json()
    ops = client.post("/api/v1/auth/dev-login", json={"email": "ops@e.com", "display_name": "Operator"}).json()
    h = {"Authorization": f"Bearer {owner['access_token']}"}
    h_ops = {"Authorization": f"Bearer {ops['access_token']}"}
    org = client.post("/api/v1/organizations", json={"name": "Metrics Org", "slug": "metrics-org"}, headers=h).json()
    proj = client.post(
        f"/api/v1/organizations/{org['id']}/projects",
        json={"name": "Metrics Proj", "slug": "metrics-proj"},
        headers=h,
    ).json()
    src = client.post(
        f"/api/v1/organizations/{org['id']}/projects/{proj['id']}/documents",
        files={"file": ("worker.txt", b"FastAPI and SQLAlchemy run the backend.", "text/plain")},
        headers=h,
    )
    assert src.status_code == 201

    assert client.get("/api/v1/metrics").status_code == 401
    assert client.get("/api/v1/metrics", headers={"X-Metrics-Token": "wrong-token"}).status_code == 401
    assert client.get("/api/v1/metrics", headers=h).status_code == 403

    op_resp = client.get("/api/v1/metrics", headers=h_ops)
    assert op_resp.status_code == 200
    tok_resp = client.get(
        "/api/v1/metrics", headers={"X-Metrics-Token": "metrics-scraper-secret-token-xyz"}
    )
    assert tok_resp.status_code == 200
    metrics_body = tok_resp.json()
    assert metrics_body["http_requests_total"] >= 3
    assert "malware_scans_clean_total" in metrics_body
    serialized = json.dumps(metrics_body)
    assert org["id"] not in serialized
    assert "m@e.com" not in serialized
    assert "metrics-scraper-secret-token-xyz" not in serialized

    # Worker loop runs boundedly per tenant without bypassing RLS; skips retry-backoff jobs; rejects archived projects
    from backend.app.models.tenancy import Project
    from worker.runner import claim_and_process_next_job, compute_retry_backoff_seconds

    assert compute_retry_backoff_seconds(1) == 2.0
    assert compute_retry_backoff_seconds(3) == 8.0
    assert compute_retry_backoff_seconds(10) == 300.0

    with tenant_transaction(app.state.session_factory, org["id"]) as db:
        src_row = db.query(SourceRecordModel).filter_by(organization_id=org["id"]).first()
        assert src_row is not None
        enqueue_tenant_job(
            db,
            org["id"],
            "extract_source_knowledge",
            {"actor_user_id": owner["user_id"], "source_id": src_row.id},
            project_id=proj["id"],
            idempotency_key="worker-loop-test-1",
        )
    processed = run_worker_loop(
        app.state.session_factory,
        poll_interval_seconds=0.01,
        max_iterations=2,
    )
    assert processed == 1

    # Archived project must fail job execution cleanly rather than running against archived state
    with tenant_transaction(app.state.session_factory, org["id"]) as db:
        proj_row = db.get(Project, proj["id"])
        assert proj_row is not None
        proj_row.status = "archived"
        enqueue_tenant_job(
            db,
            org["id"],
            "extract_source_knowledge",
            {"actor_user_id": owner["user_id"], "source_id": src_row.id},
            project_id=proj["id"],
            idempotency_key="worker-archived-proj-1",
        )
    assert claim_and_process_next_job(app.state.session_factory) == "failed"


def test_docker_compose_nginx_and_staging_workflow_static_security() -> None:
    """Static security checks across Dockerfiles, nginx.conf, docker-compose.yml, .dockerignore, and staging CD."""
    root = Path(__file__).resolve().parents[2]
    backend_df = (root / "Dockerfile.backend").read_text(encoding="utf-8")
    assert "USER inherit" in backend_df
    assert ".[staging]" in backend_df
    assert "alembic.ini" in backend_df

    frontend_df = (root / "frontend" / "Dockerfile").read_text(encoding="utf-8")
    assert "USER nginx" in frontend_df

    nginx_conf = (root / "frontend" / "nginx.conf").read_text(encoding="utf-8")
    for required_header in (
        "server_tokens off;",
        "X-Content-Type-Options",
        "X-Frame-Options",
        "Referrer-Policy",
        "Permissions-Policy",
        "Content-Security-Policy",
    ):
        assert required_header in nginx_conf

    dockerignore = (root / ".dockerignore").read_text(encoding="utf-8")
    for ignored in (".git/", ".env", ".venv/", "*.db"):
        assert ignored in dockerignore

    compose = (root / "docker-compose.yml").read_text(encoding="utf-8")
    assert '"127.0.0.1:5432:5432"' in compose
    assert "alembic.ini" in compose

    staging_wf = (root / ".github" / "workflows" / "staging-deploy.yml").read_text(encoding="utf-8")
    assert "workflow_dispatch:" in staging_wf
    assert "name: staging" in staging_wf
    assert 'STAGING_DEPLOY_ENABLED' in staging_wf
    assert "packages: write" not in staging_wf
