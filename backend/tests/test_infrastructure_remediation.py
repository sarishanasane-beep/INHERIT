"""Regression tests for Prompt 12.2 infrastructure remediations, ClamAV bounds, Compose, and encrypted backup/restore."""

from __future__ import annotations

import asyncio
import hashlib
import shutil
import threading
import time
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from backend.app.core.config import Settings
from backend.app.core.errors import ValidationDomainError
from backend.app.db.session import clear_tenant_context, set_tenant_context, set_user_context
from backend.app.integrations.storage import S3ObjectStorage, build_object_storage
from backend.app.main import create_app
from backend.app.models.knowledge import Document
from backend.app.security.uploads import (
    ClamAVMalwareScanner,
    MalwareScannerUnavailableError,
    ScanResult,
    build_malware_scanner,
    read_upload_bounded,
)
from backend.app.services.document_service import upload_project_document
from scripts.backup_recovery import (
    apply_db_backup_retention,
    create_encrypted_backup_bundle,
    replicate_objects_append_only,
    restore_from_backup_bundle,
)
from worker.runner import enqueue_tenant_job, process_single_job

REPO_ROOT = Path(__file__).resolve().parents[2]


def _parse_clamav_conf(path: Path) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        key, value = line.split(None, 1)
        parsed[key] = value.strip()
    return parsed


def test_clamav_conf_and_staging_compose_resource_bounds() -> None:
    """ClamAV configs and staging Compose stay bounded for 4 GB hosts and Supavisor 15-slot pools."""
    clamd = _parse_clamav_conf(REPO_ROOT / "infra" / "clamav" / "clamd.conf")
    freshclam = _parse_clamav_conf(REPO_ROOT / "infra" / "clamav" / "freshclam.conf")

    assert clamd["ConcurrentDatabaseReload"] == "no"
    assert int(clamd["MaxThreads"]) == 2
    assert int(clamd["MaxQueue"]) == 8
    assert clamd["StreamMaxLength"] == "12M"
    assert clamd["MaxFileSize"] == "12M"
    assert clamd["MaxScanSize"] == "25M"
    assert clamd["User"] == "clamav"
    assert int(clamd["TCPSocket"]) == 3310
    # Official ClamAV RLIMIT_NOFILE constraint: MaxThreads * MaxRecursion + (MaxQueue - MaxThreads) + 6 < 1024
    fd_bound = (
        int(clamd["MaxThreads"]) * int(clamd["MaxRecursion"])
        + (int(clamd["MaxQueue"]) - int(clamd["MaxThreads"]))
        + 6
    )
    assert fd_bound < 1024
    assert int(freshclam["Checks"]) == 4
    assert freshclam["TestDatabases"] == "yes"

    staging_compose = yaml.safe_load(
        (REPO_ROOT / "docker-compose.staging.yml").read_text(encoding="utf-8")
    )
    dev_compose = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    assert "backend" in dev_compose["services"]
    assert "127.0.0.1:8000:8000" in dev_compose["services"]["backend"]["ports"]

    services = staging_compose["services"]
    assert set(services.keys()) == {"clamav", "backend", "worker"}
    assert "ports" not in services["clamav"]
    assert services["backend"]["ports"] == ["127.0.0.1:8000:8000"]
    assert "--workers" in services["backend"]["command"]
    assert "1" in services["backend"]["command"]
    assert "--timeout-graceful-shutdown" in services["backend"]["command"]
    assert services["backend"]["read_only"] is True
    assert services["worker"]["read_only"] is True
    assert "ALL" in services["backend"]["cap_drop"]
    assert "ALL" in services["worker"]["cap_drop"]
    assert "no-new-privileges:true" in services["backend"]["security_opt"]
    assert "no-new-privileges:true" in services["worker"]["security_opt"]
    assert "no-new-privileges:true" in services["clamav"]["security_opt"]
    assert services["clamav"]["stop_grace_period"] == "15s"
    assert services["backend"]["stop_grace_period"] == "20s"
    assert services["worker"]["stop_grace_period"] == "20s"

    # Validate default container RAM caps & controlled-lifecycle ClamAV (freshclam daemon off)
    assert "2048m" in str(services["clamav"]["mem_limit"])
    assert "384m" in str(services["backend"]["mem_limit"])
    assert "320m" in str(services["worker"]["mem_limit"])
    assert "CLAMAV_NO_FRESHCLAMD" in services["clamav"]["environment"]

    # Validate PostgreSQL connection pool caps fit Supabase Supavisor Session Mode (15 slots)
    assert "DB_POOL_SIZE" in services["backend"]["environment"]
    assert "DB_POOL_SIZE" in services["worker"]["environment"]
    assert "WORKER_POLL_INTERVAL_SECONDS" in services["worker"]["environment"]

    caddyfile = (REPO_ROOT / "infra" / "caddy" / "Caddyfile.staging").read_text(encoding="utf-8")
    assert "reverse_proxy 127.0.0.1:8000" in caddyfile
    assert "max_size 11MB" in caddyfile
    assert "Strict-Transport-Security" in caddyfile

    backup_sh = (REPO_ROOT / "scripts" / "staging_backup.sh").read_text(encoding="utf-8")
    assert "--ignore-existing" in backup_sh
    assert 'rclone copy "${LIVE_OBJS_NORM}/" "${BACKUP_OBJS_NORM}/" --ignore-existing' in backup_sh
    assert "rclone sync" not in backup_sh
    assert 'pg_dump -h "${PGHOST}"' in backup_sh
    assert '--include "inherit_*.dump.age"' in backup_sh
    assert backup_sh.index("backup_failed_object_replication") < backup_sh.index("backup_failed_manifest_upload")
    assert "ARCHIVE_COUNT" in backup_sh
    assert "backup_failed_non_isolated_bucket" in backup_sh
    assert "backup_failed_empty_encrypted_archive" in backup_sh

    av_update_sh = (REPO_ROOT / "scripts" / "staging_clamav_update.sh").read_text(encoding="utf-8")
    assert "stop clamav" in av_update_sh
    assert "--entrypoint freshclam" in av_update_sh
    assert "up -d clamav" in av_update_sh
    assert "WAS_RUNNING" in av_update_sh
    assert "FRESHCLAM_TIMEOUT_SECONDS" in av_update_sh
    assert "trap cleanup_on_exit EXIT" in av_update_sh
    assert "trap 'on_signal INT' INT" in av_update_sh
    assert "trap 'on_signal TERM' TERM" in av_update_sh
    assert "main.cvd" in av_update_sh and "daily.cvd" in av_update_sh
    assert "clamav_was_already_stopped" in av_update_sh
    assert (REPO_ROOT / "scripts" / "target_host_clamav_benchmark.sh").is_file()


def test_clamav_bounded_queue_saturation_streaming_limit_and_worker_retry(
    tmp_path: Path, monkeypatch
) -> None:
    """ClamAV scanner caps concurrent scans, streams uploads safely, and worker retries failed scans."""
    scanner = ClamAVMalwareScanner(
        host="clamav.internal",
        port=3310,
        max_concurrent_scans=1,
        queue_wait_seconds=0.05,
    )
    entered = threading.Event()
    release = threading.Event()

    def _slow_scan(_data: bytes) -> str:
        entered.set()
        release.wait(timeout=2.0)
        return "stream: OK"

    monkeypatch.setattr(scanner, "_communicate_instream", _slow_scan)

    first_result: list[ScanResult] = []
    t = threading.Thread(target=lambda: first_result.append(scanner.scan_payload(b"ok", ".txt")))
    t.start()
    assert entered.wait(timeout=1.0)

    # While slot 1 is occupied past queue_wait_seconds, a second concurrent scan must fail closed
    with pytest.raises(MalwareScannerUnavailableError, match="saturated"):
        scanner.scan_bytes(b"queued", ".txt")

    release.set()
    t.join(timeout=2.0)
    assert first_result and first_result[0].status == "clean"

    # Streaming bounded upload reader stops immediately when stream exceeds max_bytes without full buffering
    class _ChunkedStream:
        def __init__(self) -> None:
            self.calls = 0

        async def read(self, size: int = -1) -> bytes:
            self.calls += 1
            return b"A" * min(size if size > 0 else 65536, 4096)

    stream = _ChunkedStream()
    with pytest.raises(ValidationDomainError, match="exceeds maximum allowed size"):
        asyncio.run(read_upload_bounded(stream, max_bytes=8192, chunk_size=4096))
    assert stream.calls == 3  # Read 3 * 4096 = 12288 > 8192 and aborted immediately

    # Worker scan_document_version job retries safely after transient outage and becomes clean on recovery
    monkeypatch.undo()
    settings = Settings(
        inherit_env="test",
        database_url=f"sqlite:///{(tmp_path / 'worker_scan.db').as_posix()}",
        local_storage_root=(tmp_path / "storage").as_posix(),
        auth_provider_mode="dev_jwt",
        auth_jwt_secret="worker-scan-secret-key-at-least-32-bytes",
        ai_provider_mode="mock",
    )
    app = create_app(settings, init_sqlite_schema=True)
    client = TestClient(app)
    owner = client.post("/api/v1/auth/dev-login", json={"email": "scan@e.com", "display_name": "Scan"}).json()
    h = {"Authorization": f"Bearer {owner['access_token']}"}
    org = client.post("/api/v1/organizations", json={"name": "Scan Org", "slug": "scan-org"}, headers=h).json()
    proj = client.post(
        f"/api/v1/organizations/{org['id']}/projects",
        json={"name": "Scan Proj", "slug": "scan-proj"},
        headers=h,
    ).json()

    with app.state.session_factory() as db:
        storage = build_object_storage(settings)
        doc, ver, _ = upload_project_document(
            db=db,
            storage=storage,
            organization_id=org["id"],
            project_id=proj["id"],
            user_id=owner["user_id"],
            filename="async_doc.txt",
            content_type="text/plain",
            data=b"Tenant-isolated document payload.",
            defer_scan_to_quarantine=True,
        )
        job = enqueue_tenant_job(
            db,
            org["id"],
            "scan_document_version",
            {
                "actor_user_id": owner["user_id"],
                "document_id": doc.id,
                "version_number": ver.version_number,
            },
            project_id=proj["id"],
        )
        db.commit()
        doc_id, job_id = doc.id, job.id

    class _DownScanner:
        def scan_payload(self, content: bytes, extension: str) -> ScanResult:
            _ = (content, extension)
            return ScanResult(status="scan_failed", engine="clamav", detail="clamd booting")

        def scan_bytes(self, content: bytes, extension: str) -> None:
            raise MalwareScannerUnavailableError("clamd booting")

    class _UpScanner:
        def scan_payload(self, content: bytes, extension: str) -> ScanResult:
            _ = (content, extension)
            return ScanResult(status="clean", engine="clamav")

        def scan_bytes(self, content: bytes, extension: str) -> None:
            return None

    monkeypatch.setattr("worker.runner.get_settings", lambda: settings)
    monkeypatch.setattr("worker.runner.build_malware_scanner", lambda _cfg=None: _DownScanner())
    assert process_single_job(app.state.session_factory, job_id, org["id"]) == "retry_scheduled"
    assert (
        client.get(f"/api/v1/organizations/{org['id']}/projects/{proj['id']}/documents/{doc_id}/download", headers=h).status_code
        == 403
    )

    monkeypatch.setattr("worker.runner.build_malware_scanner", lambda _cfg=None: _UpScanner())
    assert process_single_job(app.state.session_factory, job_id, org["id"]) == "succeeded"
    assert (
        client.get(f"/api/v1/organizations/{org['id']}/projects/{proj['id']}/documents/{doc_id}/download", headers=h).status_code
        == 200
    )


def test_tenant_context_unconditional_enforcement_and_shared_semaphore(monkeypatch) -> None:
    """PostgreSQL set_config runs unconditionally per call, and build_malware_scanner shares slots across requests."""
    executed: list[tuple[str, dict]] = []

    class _FakeDialect:
        name = "postgresql"

    class _FakeBind:
        dialect = _FakeDialect()

    class _FakeSession:
        def __init__(self) -> None:
            self.bind = _FakeBind()
            self.info: dict = {}
            self._tx = object()

        def get_transaction(self):
            return self._tx

        def in_transaction(self) -> bool:
            return self._tx is not None

        def execute(self, stmt, params=None):
            executed.append((str(stmt), dict(params or {})))

    db = _FakeSession()
    set_tenant_context(db, "org-1")
    set_tenant_context(db, "org-1")
    set_user_context(db, "user-1")
    assert len(executed) == 3  # Never skipped even within same tx (safe across savepoints/invalidations)

    clear_tenant_context(db)
    assert db.info == {}
    assert len(executed) == 5

    # Separate build_malware_scanner instances targeting same host/port MUST share one semaphore
    cfg = Settings(
        inherit_env="staging",
        database_url="postgresql+psycopg://u:p@pooler:5432/postgres?sslmode=require",
        auth_provider_mode="oidc_jwks",
        auth_jwks_url="https://idp.example/.well-known/jwks.json",
        auth_issuer="https://idp.example/",
        auth_audience="inherit-api",
        malware_scanner_mode="clamav",
        clamav_host="clamav.shared.internal",
        clamav_max_concurrent_scans=2,
        clamav_queue_wait_seconds=1.5,
        s3_bucket="r2-bucket",
        s3_kms_key_id="",
    )
    av_req1 = build_malware_scanner(cfg)
    av_req2 = build_malware_scanner(cfg)
    assert isinstance(av_req1, ClamAVMalwareScanner)
    assert isinstance(av_req2, ClamAVMalwareScanner)
    assert av_req1._scan_slots is av_req2._scan_slots
    assert av_req1._max_concurrent_scans == 2
    assert av_req1._queue_wait_seconds == 1.5
    s3 = S3ObjectStorage(bucket="r2-bucket", kms_key_id="", client=object())  # type: ignore[arg-type]
    assert s3._encryption_params() == {"ServerSideEncryption": "AES256"}

    # Pre-scanned checksum mismatch in upload_project_document MUST fail closed with ConflictError
    from backend.app.core.errors import ConflictError
    from backend.app.integrations.storage import LocalObjectStorage

    app_tmp = create_app(
        Settings(
            inherit_env="test",
            database_url="sqlite:///:memory:",
            auth_provider_mode="dev_jwt",
            auth_jwt_secret="checksum-test-secret-at-least-32-bytes!",
            ai_provider_mode="mock",
        ),
        init_sqlite_schema=True,
    )
    with app_tmp.state.session_factory() as session:
        with pytest.raises(ConflictError, match="digest does not match"):
            upload_project_document(
                db=session,
                storage=LocalObjectStorage("./local_storage"),
                organization_id="org-x",
                project_id="proj-x",
                user_id="user-x",
                filename="tamper.txt",
                content_type="text/plain",
                data=b"real bytes",
                pre_scanned_result=ScanResult(status="clean", engine="clamav"),
                pre_scanned_checksum="wrong-sha256",
            )


def test_encrypted_backup_append_only_replication_and_restore_scenarios(tmp_path: Path) -> None:
    """Exercise all Section 5.4 recovery scenarios on disposable synthetic multi-org data."""
    live_db = tmp_path / "live.db"
    live_storage = tmp_path / "live_storage"
    backup_root = tmp_path / "backup_bundle"
    passphrase = "test-recovery-passphrase-at-least-32bytes"

    settings = Settings(
        inherit_env="test",
        database_url=f"sqlite:///{live_db.as_posix()}",
        local_storage_root=live_storage.as_posix(),
        auth_provider_mode="dev_jwt",
        auth_jwt_secret="restore-suite-secret-key-at-least-32bytes",
        ai_provider_mode="mock",
    )
    app = create_app(settings, init_sqlite_schema=True)
    client = TestClient(app)

    tok_a = client.post("/api/v1/auth/dev-login", json={"email": "ra@e.com", "display_name": "RA"}).json()
    tok_b = client.post("/api/v1/auth/dev-login", json={"email": "rb@e.com", "display_name": "RB"}).json()
    ha = {"Authorization": f"Bearer {tok_a['access_token']}"}
    hb = {"Authorization": f"Bearer {tok_b['access_token']}"}

    org_a = client.post("/api/v1/organizations", json={"name": "Org A", "slug": "r-org-a"}, headers=ha).json()
    proj_a = client.post(
        f"/api/v1/organizations/{org_a['id']}/projects", json={"name": "Proj A", "slug": "r-proj-a"}, headers=ha
    ).json()
    org_b = client.post("/api/v1/organizations", json={"name": "Org B", "slug": "r-org-b"}, headers=hb).json()
    proj_b = client.post(
        f"/api/v1/organizations/{org_b['id']}/projects", json={"name": "Proj B", "slug": "r-proj-b"}, headers=hb
    ).json()

    payload_a = b"Org A confidential spec"
    payload_b = b"Org B confidential spec"
    doc_a = client.post(
        f"/api/v1/organizations/{org_a['id']}/projects/{proj_a['id']}/documents",
        files={"file": ("a.md", payload_a, "text/markdown")},
        headers=ha,
    ).json()
    doc_b = client.post(
        f"/api/v1/organizations/{org_b['id']}/projects/{proj_b['id']}/documents",
        files={"file": ("b.md", payload_b, "text/markdown")},
        headers=hb,
    ).json()

    storage = build_object_storage(settings)
    with app.state.session_factory() as db:
        q_doc, _, _ = upload_project_document(
            db=db,
            storage=storage,
            organization_id=org_a["id"],
            project_id=proj_a["id"],
            user_id=tok_a["user_id"],
            filename="q.txt",
            content_type="text/plain",
            data=b"Quarantined content",
            defer_scan_to_quarantine=True,
        )
        q_doc.scan_status = "infected"
        q_doc.processing_status = "quarantined_infected"
        db.commit()
        q_doc_id = q_doc.id
    app.state.engine.dispose()

    # 1. Generate encrypted backup + verify encryption key never appears in backup files
    manifest_path, manifest = create_encrypted_backup_bundle(
        live_db=live_db,
        live_storage=live_storage,
        backup_root=backup_root,
        passphrase=passphrase,
    )
    assert manifest.object_count == 3
    assert passphrase not in manifest_path.read_text(encoding="utf-8")

    # Wrong passphrase fails decryption cleanly
    with pytest.raises(RuntimeError, match="decryption failed"):
        restore_from_backup_bundle(
            backup_root=backup_root,
            passphrase="wrong-passphrase-attempt-1234",
            target_db=tmp_path / "wrong.db",
        )

    # Duplicate backup execution is idempotent (0 newly copied objects, 3 already present)
    dup_rep = replicate_objects_append_only(live_storage, backup_root / "objects")
    assert dup_rep["copied"] == 0
    assert dup_rep["already_present"] == 3

    # Deleting a document in live storage must NEVER delete the copy in append-only backup objects
    client_del = TestClient(create_app(settings, init_sqlite_schema=False))
    assert (
        client_del.delete(
            f"/api/v1/organizations/{org_a['id']}/projects/{proj_a['id']}/documents/{doc_a['id']}",
            headers=ha,
        ).status_code
        == 200
    )
    client_del.app.state.engine.dispose()
    after_live_del = replicate_objects_append_only(live_storage, backup_root / "objects")
    assert after_live_del["copied"] == 0
    # Even after live deletion, backup_root/objects still retains all 3 object files!
    assert len(list((backup_root / "objects").rglob("*.*"))) == 3

    # 2. DB-only restore + Object-only restore + Full DB+Object restore
    db_only_path = tmp_path / "restored_db_only.db"
    res_db = restore_from_backup_bundle(
        backup_root=backup_root, passphrase=passphrase, target_db=db_only_path
    )
    assert res_db == {"restored_db": True, "restored_objects": 0, "missing_objects": [], "corrupt_objects": []}

    obj_only_dir = tmp_path / "restored_objs_only"
    res_obj = restore_from_backup_bundle(
        backup_root=backup_root, passphrase=passphrase, target_storage=obj_only_dir
    )
    assert res_obj == {"restored_db": False, "restored_objects": 3, "missing_objects": [], "corrupt_objects": []}

    full_db = tmp_path / "full_restored.db"
    full_storage = tmp_path / "full_restored_storage"
    res_full = restore_from_backup_bundle(
        backup_root=backup_root,
        passphrase=passphrase,
        target_db=full_db,
        target_storage=full_storage,
    )
    assert res_full == {"restored_db": True, "restored_objects": 3, "missing_objects": [], "corrupt_objects": []}

    # Verify restored app enforces tenant boundaries, checksums, and keeps infected doc blocked (403)
    restored_app = create_app(
        Settings(
            inherit_env="test",
            database_url=f"sqlite:///{full_db.as_posix()}",
            local_storage_root=full_storage.as_posix(),
            auth_provider_mode="dev_jwt",
            auth_jwt_secret="restore-suite-secret-key-at-least-32bytes",
            ai_provider_mode="mock",
        ),
        init_sqlite_schema=False,
    )
    rc = TestClient(restored_app)
    dl_a = rc.get(f"/api/v1/organizations/{org_a['id']}/projects/{proj_a['id']}/documents/{doc_a['id']}/download", headers=ha)
    assert dl_a.status_code == 200 and hashlib.sha256(dl_a.content).hexdigest() == hashlib.sha256(payload_a).hexdigest()
    # Cross-org isolation intact after restore
    assert (
        rc.get(f"/api/v1/organizations/{org_a['id']}/projects/{proj_a['id']}/documents/{doc_a['id']}/download", headers=hb).status_code
        == 404
    )
    assert (
        rc.get(f"/api/v1/organizations/{org_b['id']}/projects/{proj_b['id']}/documents/{doc_b['id']}/download", headers=hb).status_code
        == 200
    )
    assert (
        rc.get(f"/api/v1/organizations/{org_a['id']}/projects/{proj_a['id']}/documents/{q_doc_id}/download", headers=ha).status_code
        == 403
    )
    restored_app.state.engine.dispose()

    # 3. Interrupted replication resumes cleanly; missing & corrupt objects are detected explicitly
    partial_obj_dir = tmp_path / "partial_objects"
    with pytest.raises(IOError, match="Simulated interrupted"):
        replicate_objects_append_only(full_storage, partial_obj_dir, fail_after_count=1)
    resumed = replicate_objects_append_only(full_storage, partial_obj_dir)
    assert resumed["copied"] == 2
    assert resumed["already_present"] == 1

    # Corrupt 1 backup object and delete 1 backup object -> restore reports both without silently passing
    backed_files = sorted(p for p in (backup_root / "objects").rglob("*") if p.is_file())
    backed_files[0].write_bytes(b"CORRUPTED BYTES")
    backed_files[1].unlink()
    degraded = restore_from_backup_bundle(
        backup_root=backup_root, passphrase=passphrase, target_storage=tmp_path / "degraded_out"
    )
    assert degraded["restored_objects"] == 1
    assert len(degraded["corrupt_objects"]) == 1
    assert len(degraded["missing_objects"]) == 1

    # DB retention pruner keeps only N newest archives
    ret_dir = tmp_path / "ret"
    ret_dir.mkdir()
    for idx in range(4):
        f = ret_dir / f"snap_{idx}.enc"
        f.write_bytes(b"enc")
        import os

        os.utime(f, (1000 + idx * 10, 1000 + idx * 10))
    removed = apply_db_backup_retention(ret_dir, keep_latest=2)
    assert len(removed) == 2

    # 4. Tampered manifest (object_count mismatch & path traversal) MUST fail closed
    import json as _json

    manifest_file = backup_root / "db" / "manifest.json"
    bad_count = _json.loads(manifest_file.read_text(encoding="utf-8"))
    bad_count["object_count"] = 99
    manifest_file.write_text(_json.dumps(bad_count), encoding="utf-8")
    with pytest.raises(ValueError, match="object_count mismatch"):
        restore_from_backup_bundle(
            backup_root=backup_root, passphrase=passphrase, target_storage=tmp_path / "bad_count_out"
        )

    bad_path = _json.loads(manifest_file.read_text(encoding="utf-8"))
    bad_path["objects"] = {"../escape.txt": {"sha256": "deadbeef", "size_bytes": 4}}
    bad_path["object_count"] = 1
    manifest_file.write_text(_json.dumps(bad_path), encoding="utf-8")
    with pytest.raises(ValueError, match="Unsafe backup manifest object path"):
        restore_from_backup_bundle(
            backup_root=backup_root, passphrase=passphrase, target_storage=tmp_path / "bad_path_out"
        )

    # 5. Unsafe overwrite / restore-into-backup-root refused, and interrupted 2nd backup preserves 1st
    atomic_backup_root = tmp_path / "atomic_backup_bundle"
    create_encrypted_backup_bundle(
        live_db=full_db,
        live_storage=full_storage,
        backup_root=atomic_backup_root,
        passphrase=passphrase,
    )
    prior_manifest = (atomic_backup_root / "db" / "manifest.json").read_text(encoding="utf-8")
    # Add a 4th live object so a 2nd interrupted backup fails mid-replication
    (full_storage / org_a["id"]).mkdir(parents=True, exist_ok=True)
    (full_storage / org_a["id"] / "extra_fourth.bin").write_bytes(b"new object triggers fail_after_objects")
    with pytest.raises(IOError, match="Simulated interrupted"):
        create_encrypted_backup_bundle(
            live_db=full_db,
            live_storage=full_storage,
            backup_root=atomic_backup_root,
            passphrase=passphrase,
            fail_after_objects=1,
        )
    assert (atomic_backup_root / "db" / "manifest.json").read_text(encoding="utf-8") == prior_manifest
    with pytest.raises(ValueError, match="inside backup_root"):
        restore_from_backup_bundle(
            backup_root=atomic_backup_root,
            passphrase=passphrase,
            target_db=atomic_backup_root / "unsafe_inside.db",
        )
    with pytest.raises(FileExistsError, match="overwrite=True"):
        restore_from_backup_bundle(
            backup_root=atomic_backup_root,
            passphrase=passphrase,
            target_db=full_db,
        )
    # Reject live DB inside backup_root and overlapping storage roots
    with pytest.raises(ValueError, match="inside backup_root"):
        create_encrypted_backup_bundle(
            live_db=atomic_backup_root / "live_inside.db",
            live_storage=full_storage,
            backup_root=atomic_backup_root,
            passphrase=passphrase,
        )
    with pytest.raises(ValueError, match="isolated directories"):
        create_encrypted_backup_bundle(
            live_db=full_db,
            live_storage=atomic_backup_root,
            backup_root=atomic_backup_root,
            passphrase=passphrase,
        )
    # Refuse overwriting existing restored storage object unless overwrite=True
    with pytest.raises(FileExistsError, match="overwrite=True"):
        restore_from_backup_bundle(
            backup_root=atomic_backup_root,
            passphrase=passphrase,
            target_storage=full_storage,
        )
    res_overwrite = restore_from_backup_bundle(
        backup_root=atomic_backup_root,
        passphrase=passphrase,
        target_db=full_db,
        target_storage=full_storage,
        overwrite=True,
    )
    assert res_overwrite["restored_db"] is True and res_overwrite["restored_objects"] == 3
    # Retention skips 0-byte placeholders so the sole non-empty archive cannot be pruned
    empty_ret_dir = tmp_path / "ret_empty_guard"
    empty_ret_dir.mkdir()
    (empty_ret_dir / "valid_only.enc").write_bytes(b"VALID_BACKUP")
    (empty_ret_dir / "empty_bad.enc").write_bytes(b"")
    assert apply_db_backup_retention(empty_ret_dir, keep_latest=1) == []
    assert (empty_ret_dir / "valid_only.enc").is_file()


def test_quarantined_documents_excluded_from_search_and_assistant(tmp_path: Path) -> None:
    """Quarantined, infected, or checksum-stale documents MUST never appear in keyword search or AI assistant."""
    settings = Settings(
        inherit_env="test",
        database_url=f"sqlite:///{(tmp_path / 'q_search.db').as_posix()}",
        local_storage_root=(tmp_path / "storage").as_posix(),
        auth_provider_mode="dev_jwt",
        auth_jwt_secret="quarantine-search-secret-32-bytes-key!",
        ai_provider_mode="mock",
    )
    app = create_app(settings, init_sqlite_schema=True)
    client = TestClient(app)

    owner = client.post("/api/v1/auth/dev-login", json={"email": "qs@e.com", "display_name": "QS"}).json()
    h = {"Authorization": f"Bearer {owner['access_token']}"}
    org = client.post("/api/v1/organizations", json={"name": "QS Org", "slug": "qs-org"}, headers=h).json()
    proj = client.post(
        f"/api/v1/organizations/{org['id']}/projects",
        json={"name": "QS Proj", "slug": "qs-proj"},
        headers=h,
    ).json()
    base = f"/api/v1/organizations/{org['id']}/projects/{proj['id']}"

    up = client.post(
        f"{base}/documents",
        files={"file": ("secret_arch.md", b"QUANTUM_GUARD_TOKEN configures gateway replay.", "text/markdown")},
        headers=h,
    )
    assert up.status_code == 201
    doc_id = up.json()["id"]

    # When clean, keyword search returns the linked source record
    found = client.get(f"{base}/knowledge/search?q=QUANTUM_GUARD_TOKEN", headers=h)
    assert found.status_code == 200
    assert len(found.json()) == 1

    # Replacing with unscanned quarantined v2 must immediately hide linked sources from search & assistant
    with app.state.session_factory() as db:
        upload_project_document(
            db=db,
            storage=build_object_storage(settings),
            organization_id=org["id"],
            project_id=proj["id"],
            user_id=owner["user_id"],
            filename="secret_arch.md",
            content_type="text/markdown",
            data=b"QUANTUM_GUARD_TOKEN pending scan v2.",
            existing_document_id=doc_id,
            defer_scan_to_quarantine=True,
        )
        db.commit()

    hidden = client.get(f"{base}/knowledge/search?q=QUANTUM_GUARD_TOKEN", headers=h)
    assert hidden.status_code == 200
    assert hidden.json() == []

    # Assistant ask must also abstain (zero citations) instead of surfacing quarantined v1/v2 content
    ask = client.post(
        f"{base}/assistant/ask",
        json={"question": "What does QUANTUM_GUARD_TOKEN configure?"},
        headers=h,
    )
    assert ask.status_code == 201
    assert ask.json()["citations"] == []
    app.state.engine.dispose()


def test_upload_thread_offload_crash_rollback_duplicate_job_and_savepoints(
    tmp_path: Path, monkeypatch
) -> None:
    """Upload offloads slow scanner without stalling health checks, crashes roll back safely, and savepoints work."""
    from concurrent.futures import ThreadPoolExecutor

    settings = Settings(
        inherit_env="test",
        database_url=f"sqlite:///{(tmp_path / 'offload.db').as_posix()}",
        local_storage_root=(tmp_path / "storage").as_posix(),
        auth_provider_mode="dev_jwt",
        auth_jwt_secret="offload-test-secret-key-at-least-32-bytes",
        ai_provider_mode="mock",
    )
    app = create_app(settings, init_sqlite_schema=True)
    client = TestClient(app)

    owner = client.post("/api/v1/auth/dev-login", json={"email": "off@e.com", "display_name": "Off"}).json()
    h = {"Authorization": f"Bearer {owner['access_token']}"}
    org = client.post("/api/v1/organizations", json={"name": "Off Org", "slug": "off-org"}, headers=h).json()
    proj = client.post(
        f"/api/v1/organizations/{org['id']}/projects",
        json={"name": "Off Proj", "slug": "off-proj"},
        headers=h,
    ).json()

    entered_scan = threading.Event()
    allow_finish = threading.Event()

    class _SlowNonBlockingScanner:
        def scan_payload(self, content: bytes, extension: str) -> ScanResult:
            _ = (content, extension)
            entered_scan.set()
            allow_finish.wait(timeout=2.0)
            return ScanResult(status="clean", engine="clamav")

        def scan_bytes(self, content: bytes, extension: str) -> None:
            _ = self.scan_payload(content, extension)

    monkeypatch.setattr("backend.app.api.v1.workspace_routes.build_malware_scanner", lambda _s=None: _SlowNonBlockingScanner())

    with ThreadPoolExecutor(max_workers=2) as pool:
        up_future = pool.submit(
            client.post,
            f"/api/v1/organizations/{org['id']}/projects/{proj['id']}/documents",
            files={"file": ("slow.txt", b"Non-blocking event loop verification.", "text/plain")},
            headers=h,
        )
        assert entered_scan.wait(timeout=2.0)
        # /health executes immediately even while upload_document is blocked inside scan thread
        health_resp = client.get("/api/v1/health")
        assert health_resp.status_code == 200
        allow_finish.set()
        up_resp = up_future.result(timeout=5.0)
        assert up_resp.status_code == 201

    monkeypatch.undo()

    # Duplicate scan job idempotency & mid-scan crash rollback keep status strictly pending_scan (NEVER clean!)
    with app.state.session_factory() as db:
        storage = build_object_storage(settings)
        doc, ver, _ = upload_project_document(
            db=db,
            storage=storage,
            organization_id=org["id"],
            project_id=proj["id"],
            user_id=owner["user_id"],
            filename="crash.txt",
            content_type="text/plain",
            data=b"Must stay pending on crash.",
            defer_scan_to_quarantine=True,
        )
        j1 = enqueue_tenant_job(
            db,
            org["id"],
            "scan_document_version",
            {"actor_user_id": owner["user_id"], "document_id": doc.id, "version_number": ver.version_number},
            project_id=proj["id"],
            idempotency_key="scan-crash-dup-1",
        )
        j2 = enqueue_tenant_job(
            db,
            org["id"],
            "scan_document_version",
            {"actor_user_id": owner["user_id"], "document_id": doc.id, "version_number": ver.version_number},
            project_id=proj["id"],
            idempotency_key="scan-crash-dup-1",
        )
        assert j1.id == j2.id
        db.commit()
        crash_doc_id, crash_job_id = doc.id, j1.id

    class _ExplodingScanner:
        def scan_payload(self, content: bytes, extension: str) -> ScanResult:
            raise RuntimeError("Unexpected scanner crash")

        def scan_bytes(self, content: bytes, extension: str) -> None:
            raise RuntimeError("Unexpected scanner crash")

    monkeypatch.setattr("worker.runner.get_settings", lambda: settings)
    monkeypatch.setattr("worker.runner.build_malware_scanner", lambda _cfg=None: _ExplodingScanner())
    assert process_single_job(app.state.session_factory, crash_job_id, org["id"]) == "retry_scheduled"
    with app.state.session_factory() as db:
        refreshed = db.get(Document, crash_doc_id)
        assert refreshed is not None
        assert refreshed.scan_status == "pending_scan"
        assert refreshed.scan_checksum is None

        # Verify nested savepoint rollback does not pollute outer session context
        set_tenant_context(db, org["id"])
        try:
            with db.begin_nested():
                set_tenant_context(db, "org-inner-savepoint")
                raise ValueError("rollback inner savepoint")
        except ValueError:
            pass
        set_tenant_context(db, org["id"])
        assert db.info["organization_id"] == org["id"]
    app.state.engine.dispose()


def test_retrieval_blocks_deleted_superseded_tampered_and_fact_provenance(tmp_path: Path) -> None:
    """Retrieval & AI extraction block deleted, superseded, checksum-tampered docs and cited KnowledgeFacts."""
    from backend.app.ai.providers.factory import build_ai_provider
    from backend.app.ai.retrieval.keyword_search import search_project_knowledge
    from backend.app.core.errors import ConflictError
    from backend.app.models.knowledge import KnowledgeFact, SourceRecordModel
    from backend.app.services.document_service import delete_project_document
    from backend.app.services.knowledge_service import extract_claims_from_source

    settings = Settings(
        inherit_env="test",
        database_url=f"sqlite:///{(tmp_path / 'ret_edge.db').as_posix()}",
        local_storage_root=(tmp_path / "storage").as_posix(),
        auth_provider_mode="dev_jwt",
        auth_jwt_secret="retrieval-edge-secret-key-at-least-32-bytes!",
        ai_provider_mode="mock",
    )
    app = create_app(settings, init_sqlite_schema=True)
    client = TestClient(app)

    owner = client.post("/api/v1/auth/dev-login", json={"email": "re@e.com", "display_name": "RE"}).json()
    h = {"Authorization": f"Bearer {owner['access_token']}"}
    org = client.post("/api/v1/organizations", json={"name": "RE Org", "slug": "re-org"}, headers=h).json()
    proj = client.post(
        f"/api/v1/organizations/{org['id']}/projects",
        json={"name": "RE Proj", "slug": "re-proj"},
        headers=h,
    ).json()
    base = f"/api/v1/organizations/{org['id']}/projects/{proj['id']}"

    # 1. Clean v1 then supersede with clean v2 -> superseded v1 token MUST vanish while v2 & non-doc stay searchable
    up_v1 = client.post(
        f"{base}/documents",
        files={"file": ("arch.md", b"LEGACY_V1_CANARY protocol draft.", "text/markdown")},
        headers=h,
    )
    assert up_v1.status_code == 201
    doc1_id = up_v1.json()["id"]

    # Create a KnowledgeFact tied to v1's SourceRecord
    with app.state.session_factory() as db:
        src_v1 = db.query(SourceRecordModel).filter_by(external_ref=doc1_id, version="1").one()
        fact_v1 = KnowledgeFact(
            organization_id=org["id"],
            project_id=proj["id"],
            record_kind="extracted",
            claim_type="architecture",
            claim_text="LEGACY_V1_FACT relies on legacy protocol draft.",
            origin="observed_in_record",
            validation_status="verified_against_source",
            source_ids_json=f'["{src_v1.id}"]',
            supporting_text="LEGACY_V1_CANARY protocol draft.",
        )
        # Non-document note (no Document link) & orphan doc-typed source with nonexistent external_ref
        note = SourceRecordModel(
            organization_id=org["id"],
            project_id=proj["id"],
            source_type="discussion",
            title="Team Sync",
            content="NON_DOC_CANARY verified team architectural alignment.",
            version="1.0",
            external_ref="msg-123",
        )
        orphan_doc = SourceRecordModel(
            organization_id=org["id"],
            project_id=proj["id"],
            source_type="architecture_doc",
            title="Orphan Missing Doc",
            content="ORPHAN_DOC_CANARY should never surface without matching Document.",
            version="1",
            external_ref="nonexistent-doc-uuid",
        )
        db.add_all([fact_v1, note, orphan_doc])
        db.commit()
        src_v1_id = src_v1.id

    up_v2 = client.post(
        f"{base}/documents",
        data={"existing_document_id": doc1_id},
        files={"file": ("arch.md", b"CURRENT_V2_CANARY zero trust protocol.", "text/markdown")},
        headers=h,
    )
    assert up_v2.status_code == 201
    assert up_v2.json()["id"] == doc1_id
    assert up_v2.json()["current_version"] == 2

    with app.state.session_factory() as db:
        # Superseded v1 & its KnowledgeFact must both be hidden
        assert search_project_knowledge(db, org["id"], proj["id"], "LEGACY_V1_CANARY", owner["user_id"]) == []
        assert search_project_knowledge(db, org["id"], proj["id"], "LEGACY_V1_FACT", owner["user_id"]) == []
        # Missing Document link excluded
        assert search_project_knowledge(db, org["id"], proj["id"], "ORPHAN_DOC_CANARY", owner["user_id"]) == []
        # Clean v2 returns exactly 1 hit and non-document discussion stays searchable
        v2_hits = search_project_knowledge(db, org["id"], proj["id"], "CURRENT_V2_CANARY", owner["user_id"])
        assert len(v2_hits) == 1
        assert len(search_project_knowledge(db, org["id"], proj["id"], "NON_DOC_CANARY", owner["user_id"])) == 1
        # AI extraction on superseded v1 source must fail closed
        with pytest.raises(ConflictError, match="superseded"):
            asyncio.run(
                extract_claims_from_source(
                    db=db,
                    provider=build_ai_provider(settings),
                    organization_id=org["id"],
                    project_id=proj["id"],
                    source_id=src_v1_id,
                    actor_user_id=owner["user_id"],
                )
            )

        # Clean document tampered via checksum mismatch MUST immediately be excluded
        doc_row = db.get(Document, doc1_id)
        assert doc_row is not None
        doc_row.checksum = "tampered-digest-mismatch"
        db.commit()
        assert search_project_knowledge(db, org["id"], proj["id"], "CURRENT_V2_CANARY", owner["user_id"]) == []

        # Deleted document MUST stay excluded (regression for Document.id IS NULL bypass)
        delete_project_document(
            db, build_object_storage(settings), org["id"], proj["id"], owner["user_id"], doc1_id
        )
        db.commit()
        assert search_project_knowledge(db, org["id"], proj["id"], "CURRENT_V2_CANARY", owner["user_id"]) == []
    app.state.engine.dispose()


def test_worker_savepoint_retries_stale_auth_cancel_and_concurrency(tmp_path: Path, monkeypatch) -> None:
    """Worker enforces bounded terminal failures, cancellation, archived-project rejection, and atomic claims."""
    from worker.runner import cancel_tenant_job

    settings = Settings(
        inherit_env="test",
        database_url=f"sqlite:///{(tmp_path / 'worker_matrix.db').as_posix()}",
        local_storage_root=(tmp_path / "storage").as_posix(),
        auth_provider_mode="dev_jwt",
        auth_jwt_secret="worker-matrix-secret-key-at-least-32bytes!",
        ai_provider_mode="mock",
    )
    app = create_app(settings, init_sqlite_schema=True)
    client = TestClient(app)

    owner = client.post("/api/v1/auth/dev-login", json={"email": "wm@e.com", "display_name": "WM"}).json()
    h = {"Authorization": f"Bearer {owner['access_token']}"}
    org = client.post("/api/v1/organizations", json={"name": "WM Org", "slug": "wm-org"}, headers=h).json()
    proj = client.post(
        f"/api/v1/organizations/{org['id']}/projects",
        json={"name": "WM Proj", "slug": "wm-proj"},
        headers=h,
    ).json()

    from backend.app.models.operations import BackgroundJob
    from backend.app.models.tenancy import Project

    with app.state.session_factory() as db:
        storage = build_object_storage(settings)
        doc, ver, _ = upload_project_document(
            db=db,
            storage=storage,
            organization_id=org["id"],
            project_id=proj["id"],
            user_id=owner["user_id"],
            filename="retry_cap.txt",
            content_type="text/plain",
            data=b"Worker retry cap payload.",
            defer_scan_to_quarantine=True,
        )
        job_fail = enqueue_tenant_job(
            db,
            org["id"],
            "scan_document_version",
            {"actor_user_id": owner["user_id"], "document_id": doc.id, "version_number": ver.version_number},
            project_id=proj["id"],
        )
        job_fail.max_attempts = 2
        job_cancel = enqueue_tenant_job(
            db,
            org["id"],
            "scan_document_version",
            {"actor_user_id": owner["user_id"], "document_id": doc.id, "version_number": ver.version_number},
            project_id=proj["id"],
        )
        job_running = enqueue_tenant_job(
            db,
            org["id"],
            "scan_document_version",
            {"actor_user_id": owner["user_id"], "document_id": doc.id, "version_number": ver.version_number},
            project_id=proj["id"],
        )
        job_running.status = "running"
        db.commit()
        fail_id, cancel_id, running_id, doc_id = job_fail.id, job_cancel.id, job_running.id, doc.id

    class _UnavailableScanner:
        def scan_payload(self, content: bytes, extension: str) -> ScanResult:
            return ScanResult(status="scan_failed", engine="clamav", detail="clamd offline")

        def scan_bytes(self, content: bytes, extension: str) -> None:
            raise MalwareScannerUnavailableError("clamd offline")

    monkeypatch.setattr("worker.runner.get_settings", lambda: settings)
    monkeypatch.setattr("worker.runner.build_malware_scanner", lambda _cfg=None: _UnavailableScanner())

    # Attempt 1 -> retry_scheduled; Attempt 2 (max_attempts=2) -> permanent failed; re-run -> failed cleanly
    assert process_single_job(app.state.session_factory, fail_id, org["id"]) == "retry_scheduled"
    assert process_single_job(app.state.session_factory, fail_id, org["id"]) == "failed"
    assert process_single_job(app.state.session_factory, fail_id, org["id"]) == "failed"

    with app.state.session_factory() as db:
        jf = db.get(BackgroundJob, fail_id)
        d = db.get(Document, doc_id)
        assert jf is not None and jf.attempt_count == 2
        assert jf.error_category == "MalwareScannerUnavailable"
        assert "maximum retry attempts" in (jf.safe_error_message or "")
        assert d is not None and d.scan_status == "scan_failed"

        # Already running job must NOT be re-executed by a second concurrent worker
        assert process_single_job(app.state.session_factory, running_id, org["id"]) == "running"

        # Cancellation prevents subsequent execution
        cancelled = cancel_tenant_job(db, org["id"], cancel_id)
        assert cancelled is not None and cancelled.status == "cancelled"

        # Archived project fails permanently without retries
        p_row = db.get(Project, proj["id"])
        assert p_row is not None
        p_row.status = "archived"
        stale_job = enqueue_tenant_job(
            db,
            org["id"],
            "scan_document_version",
            {"actor_user_id": owner["user_id"], "document_id": doc_id, "version_number": 1},
            project_id=proj["id"],
        )
        db.commit()
        stale_id = stale_job.id

    assert process_single_job(app.state.session_factory, cancel_id, org["id"]) == "cancelled"
    assert process_single_job(app.state.session_factory, stale_id, org["id"]) == "failed"
    app.state.engine.dispose()


def test_concurrent_workers_cannot_double_execute_and_clamav_update_signals(
    tmp_path: Path, monkeypatch
) -> None:
    """Prove 2 concurrent worker threads never double-execute 1 job, and exercise staging_clamav_update.sh."""
    from concurrent.futures import ThreadPoolExecutor
    import os
    import signal
    import subprocess
    from backend.app.models.operations import BackgroundJob

    # 1. Real two-thread race on a single queued scan_document_version job
    settings = Settings(
        inherit_env="test",
        database_url=f"sqlite:///{(tmp_path / 'race.db').as_posix()}",
        local_storage_root=(tmp_path / "storage").as_posix(),
        auth_provider_mode="dev_jwt",
        auth_jwt_secret="race-secret-key-at-least-32-bytes-long!!",
        ai_provider_mode="mock",
    )
    app = create_app(settings, init_sqlite_schema=True)
    client = TestClient(app)
    owner = client.post("/api/v1/auth/dev-login", json={"email": "race@e.com", "display_name": "Race"}).json()
    h = {"Authorization": f"Bearer {owner['access_token']}"}
    org = client.post("/api/v1/organizations", json={"name": "Race Org", "slug": "race-org"}, headers=h).json()
    proj = client.post(
        f"/api/v1/organizations/{org['id']}/projects",
        json={"name": "Race Proj", "slug": "race-proj"},
        headers=h,
    ).json()

    with app.state.session_factory() as db:
        storage = build_object_storage(settings)
        doc, ver, _ = upload_project_document(
            db=db,
            storage=storage,
            organization_id=org["id"],
            project_id=proj["id"],
            user_id=owner["user_id"],
            filename="race.txt",
            content_type="text/plain",
            data=b"Single execution lock test.",
            defer_scan_to_quarantine=True,
        )
        job = enqueue_tenant_job(
            db,
            org["id"],
            "scan_document_version",
            {"actor_user_id": owner["user_id"], "document_id": doc.id, "version_number": ver.version_number},
            project_id=proj["id"],
        )
        db.commit()
        race_job_id, race_doc_id = job.id, doc.id

    scan_counter_lock = threading.Lock()
    scan_calls = 0

    class _CountingScanner:
        def scan_payload(self, content: bytes, extension: str) -> ScanResult:
            nonlocal scan_calls
            time.sleep(0.08)
            with scan_counter_lock:
                scan_calls += 1
            return ScanResult(status="clean", engine="clamav")

        def scan_bytes(self, content: bytes, extension: str) -> None:
            _ = self.scan_payload(content, extension)

    monkeypatch.setattr("worker.runner.get_settings", lambda: settings)
    monkeypatch.setattr("worker.runner.build_malware_scanner", lambda _cfg=None: _CountingScanner())

    barrier = threading.Barrier(2)

    def _race_worker() -> str:
        barrier.wait(timeout=3.0)
        return process_single_job(app.state.session_factory, race_job_id, org["id"])

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_race_worker)
        f2 = pool.submit(_race_worker)
        r1 = f1.result(timeout=10.0)
        r2 = f2.result(timeout=10.0)

    assert r1 == "succeeded" and r2 == "succeeded"
    assert scan_calls == 1
    with app.state.session_factory() as db:
        job_row = db.get(BackgroundJob, race_job_id)
        doc_row = db.get(Document, race_doc_id)
        assert job_row is not None and job_row.attempt_count == 1
        assert doc_row is not None and doc_row.scan_status == "clean"
    app.state.engine.dispose()

    # 2. Behavioral verification of scripts/staging_clamav_update.sh using Git Bash + mock docker binary
    bash_path = next(
        (
            cand
            for cand in (
                shutil.which("bash"),
                r"C:\Program Files\Git\bin\bash.exe",
                r"C:\Program Files\Git\usr\bin\bash.exe",
            )
            if cand and Path(cand).is_file()
        ),
        None,
    )
    if bash_path is None:
        return

    mock_bin = tmp_path / "mock_bin"
    mock_bin.mkdir()
    compose_stub = tmp_path / "compose.yml"
    compose_stub.write_text("services:\n  clamav:\n    image: clamav/clamav:1.4\n", encoding="utf-8")
    env_stub = tmp_path / ".env.staging"
    env_stub.write_text("INHERIT_ENV=staging\n", encoding="utf-8")
    state_log = tmp_path / "docker_calls.log"

    docker_script = mock_bin / "docker"
    docker_script_body = """#!/usr/bin/env bash
set -euo pipefail
echo "MOCK_DOCKER_CALL: $*" >> "${MOCK_DOCKER_LOG}"
if [[ "${1:-}" == "inspect" ]]; then
  fmt="${2:-}"
  if [[ "${fmt}" == *"State.Health"* ]]; then
    echo "${MOCK_HEALTH_STATUS:-healthy}"
  else
    echo "${MOCK_WAS_RUNNING:-true}"
  fi
  exit 0
fi
if [[ "${1:-}" == "compose" ]]; then
  shift
  while [[ "${1:-}" == "--env-file" || "${1:-}" == "-f" ]]; do
    shift 2
  done
  sub="${1:-}"
  case "${sub}" in
    ps)
      echo "${MOCK_CLAMAV_CID:-cid_clamav_1}"
      ;;
    stop|up)
      ;;
    run)
      if [[ "$*" == *"--entrypoint freshclam"* ]]; then
        if [[ -n "${MOCK_READY_FILE:-}" ]]; then
          printf 'ready\\n' > "${MOCK_READY_FILE}"
        fi
        if [[ "${MOCK_FRESHCLAM_SLEEP:-0}" != "0" ]]; then
          sleep "${MOCK_FRESHCLAM_SLEEP}" &
          SPID=$!
          if [[ -n "${MOCK_SLEEP_PID_FILE:-}" ]]; then
            printf '%s\\n' "${SPID}" > "${MOCK_SLEEP_PID_FILE}"
          fi
          trap 'kill -TERM "${SPID}" 2>/dev/null || true; wait "${SPID}" 2>/dev/null || true; exit 143' TERM
          trap 'kill -INT "${SPID}" 2>/dev/null || true; wait "${SPID}" 2>/dev/null || true; exit 130' INT
          wait "${SPID}"
        fi
        exit "${MOCK_FRESHCLAM_EXIT:-0}"
      fi
      exit "${MOCK_DB_CHECK_EXIT:-0}"
      ;;
  esac
fi
exit 0
"""
    docker_script.write_bytes(docker_script_body.replace("\r\n", "\n").encode("utf-8"))
    docker_script.chmod(0o755)
    assert os.access(docker_script, os.X_OK)

    def _assert_no_orphan_pid(pid_file: Path) -> None:
        if not pid_file.is_file():
            return
        orphan_pid = int(pid_file.read_text(encoding="utf-8").strip())
        probe = subprocess.run([bash_path, "-c", f"kill -0 {orphan_pid} 2>/dev/null"], check=False)
        assert probe.returncode != 0, f"Orphan sleep process {orphan_pid} still alive!"

    def _run_update(extra_env: dict[str, str]) -> tuple[int, str, str, Path]:
        state_log.write_text("", encoding="utf-8")
        sleep_pid_file = tmp_path / "freshclam_sleep.pid"
        sleep_pid_file.unlink(missing_ok=True)
        env = dict(os.environ)
        env["PATH"] = os.pathsep.join(
            [str(mock_bin), str(Path(bash_path).parent), env.get("PATH", "")]
        )
        env.update(
            {
                "COMPOSE_FILE": compose_stub.as_posix(),
                "ENV_FILE": env_stub.as_posix(),
                "MOCK_DOCKER_LOG": state_log.as_posix(),
                "MOCK_SLEEP_PID_FILE": sleep_pid_file.as_posix(),
                "HEALTH_WAIT_ITERATIONS": "1",
                "FRESHCLAM_KILL_AFTER_SECONDS": "1",
            }
        )
        env.update(extra_env)
        cmd = [bash_path, (REPO_ROOT / "scripts" / "staging_clamav_update.sh").as_posix()]
        proc = subprocess.run(cmd, env=env, capture_output=True, text=True, check=False, timeout=15)
        calls_log = state_log.read_text(encoding="utf-8")
        assert "MOCK_DOCKER_CALL:" in calls_log, "Mock docker CLI was shadowed by system docker!"
        return proc.returncode, proc.stdout + proc.stderr, calls_log, sleep_pid_file

    def _run_update_with_signal(sig_name: str, extra_env: dict[str, str]) -> tuple[int, str, str, Path]:
        state_log.write_text("", encoding="utf-8")
        ready_file = tmp_path / "freshclam_ready.marker"
        sleep_pid_file = tmp_path / "freshclam_sleep.pid"
        ready_file.unlink(missing_ok=True)
        sleep_pid_file.unlink(missing_ok=True)

        env = dict(os.environ)
        env["PATH"] = os.pathsep.join(
            [str(mock_bin), str(Path(bash_path).parent), env.get("PATH", "")]
        )
        env.update(
            {
                "COMPOSE_FILE": compose_stub.as_posix(),
                "ENV_FILE": env_stub.as_posix(),
                "MOCK_DOCKER_LOG": state_log.as_posix(),
                "MOCK_READY_FILE": ready_file.as_posix(),
                "MOCK_SLEEP_PID_FILE": sleep_pid_file.as_posix(),
                "HEALTH_WAIT_ITERATIONS": "1",
                "FRESHCLAM_KILL_AFTER_SECONDS": "1",
            }
        )
        env.update(extra_env)
        script_posix = (REPO_ROOT / "scripts" / "staging_clamav_update.sh").as_posix()

        if os.name == "posix":
            # Native POSIX (Ubuntu CI): spawn directly in a separate session so neither
            # the parent test runner group is signaled nor bash '&' ignores SIGINT.
            proc = subprocess.Popen(
                [bash_path, script_posix],
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                start_new_session=True,
            )
            try:
                deadline = time.monotonic() + 5.0
                while time.monotonic() < deadline and not ready_file.is_file():
                    if proc.poll() is not None:
                        break
                    time.sleep(0.05)
                assert ready_file.is_file(), f"FreshClam readiness marker never created before {sig_name}!"
                sig_num = signal.SIGINT if sig_name == "INT" else signal.SIGTERM
                proc.send_signal(sig_num)
                out, _ = proc.communicate(timeout=10)
                rc = proc.returncode
            except Exception:
                proc.kill()
                proc.communicate(timeout=5)
                raise
        else:
            # Windows Git Bash POSIX SIGTERM wrapper (SIGINT on background '&' lacks console signal).
            wrapper = (
                f'"{bash_path}" "{script_posix}" & '
                f'TARGET_PID=$!; '
                f'for _ in $(seq 1 100); do test -f "{ready_file.as_posix()}" && break; sleep 0.05; done; '
                f'if ! test -f "{ready_file.as_posix()}"; then kill -KILL "$TARGET_PID" 2>/dev/null || true; exit 99; fi; '
                f'kill -{sig_name} "$TARGET_PID" 2>/dev/null || true; '
                f'wait "$TARGET_PID"'
            )
            proc_res = subprocess.run(
                [bash_path, "-c", wrapper],
                env=env,
                capture_output=True,
                text=True,
                check=False,
                timeout=15,
            )
            rc = proc_res.returncode
            out = proc_res.stdout + proc_res.stderr

        calls_log = state_log.read_text(encoding="utf-8")
        assert "MOCK_DOCKER_CALL:" in calls_log, "Mock docker CLI was shadowed by system docker!"
        return rc, out, calls_log, sleep_pid_file

    # Case E: Stopped scanner stays stopped (never blindly started)
    rc_e, out_e, calls_e, _ = _run_update({"MOCK_WAS_RUNNING": "false", "MOCK_FRESHCLAM_EXIT": "0"})
    assert rc_e == 0, out_e
    assert "clamav_was_already_stopped" in out_e
    assert " up -d clamav" not in calls_e

    # Case C: Running scanner + freshclam failure -> recovers prior DB, logs warning, exits 2
    rc_c, out_c, calls_c, _ = _run_update({"MOCK_WAS_RUNNING": "true", "MOCK_FRESHCLAM_EXIT": "2"})
    assert rc_c == 2, out_c
    assert "clamav_freshclam_failed" in out_c
    assert "clamav_recovered_with_prior_db" in out_c
    assert "stop clamav" in calls_c and "up -d clamav" in calls_c

    # Bounded timeout: FreshClam timeout -> recovers running scanner, kills child sleep, exits 124
    rc_to, out_to, calls_to, pid_to = _run_update(
        {"MOCK_WAS_RUNNING": "true", "MOCK_FRESHCLAM_SLEEP": "10", "FRESHCLAM_TIMEOUT_SECONDS": "1"}
    )
    assert rc_to == 124, out_to
    assert "clamav_freshclam_timed_out" in out_to
    assert "up -d clamav" in calls_to
    _assert_no_orphan_pid(pid_to)

    # Case D: Failed freshclam + unhealthy recovery -> fails recovery healthcheck with exit 1
    rc_d, out_d, _, _ = _run_update(
        {"MOCK_WAS_RUNNING": "true", "MOCK_FRESHCLAM_EXIT": "2", "MOCK_HEALTH_STATUS": "unhealthy"}
    )
    assert rc_d == 1, out_d
    assert "clamav_recovery_health_failed" in out_d

    # Case A: SIGTERM during active freshclam -> interrupts deterministically, zero orphans, recovers scanner (143)
    rc_term, out_term, calls_term, pid_term = _run_update_with_signal(
        "TERM",
        {"MOCK_WAS_RUNNING": "true", "MOCK_FRESHCLAM_SLEEP": "15", "FRESHCLAM_TIMEOUT_SECONDS": "30"},
    )
    assert rc_term == 143, out_term
    assert "clamav_update_interrupted_by_signal" in out_term
    assert "clamav_attempting_recovery_start" in out_term
    assert "clamav_recovered_with_prior_db" in out_term
    assert "up -d clamav" in calls_term
    _assert_no_orphan_pid(pid_term)

    # Case B: SIGINT during active freshclam (deterministic POSIX session delivery on Linux CI; Windows lacks POSIX SIGINT)
    if os.name == "posix":
        rc_int, out_int, calls_int, pid_int = _run_update_with_signal(
            "INT",
            {"MOCK_WAS_RUNNING": "true", "MOCK_FRESHCLAM_SLEEP": "15", "FRESHCLAM_TIMEOUT_SECONDS": "30"},
        )
        assert rc_int == 130, out_int
        assert "clamav_update_interrupted_by_signal" in out_int
        assert "clamav_attempting_recovery_start" in out_int
        assert "clamav_recovered_with_prior_db" in out_int
        assert "up -d clamav" in calls_int
        _assert_no_orphan_pid(pid_int)
