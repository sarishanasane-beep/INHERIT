"""Verify non-destructive encrypted SQLite + object storage backup, append-only replication, and restore fidelity."""

from __future__ import annotations

import hashlib
import shutil
import sys
import tempfile
import time
from pathlib import Path

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.app.core.config import Settings  # noqa: E402
from backend.app.main import create_app  # noqa: E402
from backend.app.security.uploads import ScanResult  # noqa: E402
from backend.app.services.document_service import upload_project_document  # noqa: E402
from scripts.backup_recovery import (  # noqa: E402
    create_encrypted_backup_bundle,
    restore_from_backup_bundle,
)


def main() -> None:
    started = time.perf_counter()
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        live_db = tmp_path / "live.db"
        live_storage = tmp_path / "live_storage"
        backup_dir = tmp_path / "backup"
        passphrase = "inherit-disposable-backup-test-passphrase-32bytes!"

        settings = Settings(
            inherit_env="test",
            database_url=f"sqlite:///{live_db.as_posix()}",
            local_storage_root=live_storage.as_posix(),
            auth_provider_mode="dev_jwt",
            auth_jwt_secret="backup-test-secret-key-at-least-32-bytes",
            ai_provider_mode="mock",
        )
        app = create_app(settings, init_sqlite_schema=True)
        client = TestClient(app)

        login = client.post(
            "/api/v1/auth/dev-login",
            json={"email": "backup@inherit.local", "display_name": "Backup Tester"},
        ).json()
        headers = {"Authorization": f"Bearer {login['access_token']}"}
        org = client.post(
            "/api/v1/organizations",
            json={"name": "Backup Org", "slug": "backup-org"},
            headers=headers,
        ).json()
        proj = client.post(
            f"/api/v1/organizations/{org['id']}/projects",
            json={"name": "Backup Proj", "slug": "backup-proj"},
            headers=headers,
        ).json()
        base = f"/api/v1/organizations/{org['id']}/projects/{proj['id']}"
        payload = b"Deterministic continuity document for encrypted backup verification."
        doc = client.post(
            f"{base}/documents",
            files={"file": ("continuity.md", payload, "text/markdown")},
            data={"title": "Continuity Spec"},
            headers=headers,
        ).json()
        expected_sha = hashlib.sha256(payload).hexdigest()

        # Also persist a quarantined pending_scan document that must remain blocked after restore
        from backend.app.integrations.storage import build_object_storage

        with app.state.session_factory() as db:
            q_doc, _, _ = upload_project_document(
                db=db,
                storage=build_object_storage(settings),
                organization_id=org["id"],
                project_id=proj["id"],
                user_id=login["user_id"],
                filename="quarantined.txt",
                content_type="text/plain",
                data=b"Unverified deferred upload",
                defer_scan_to_quarantine=True,
            )
            db.commit()
            q_doc_id = q_doc.id
            _ = ScanResult  # keep import validated

        app.state.engine.dispose()

        # 1. Create encrypted backup + append-only object mirror
        _, manifest = create_encrypted_backup_bundle(
            live_db=live_db,
            live_storage=live_storage,
            backup_root=backup_dir,
            passphrase=passphrase,
        )
        assert manifest.object_count == 2

        # 2. Simulate catastrophic loss of live DB and live objects
        live_db.unlink()
        shutil.rmtree(live_storage)

        # 3. Restore to clean target paths and verify API download + quarantine lock
        restored_db = tmp_path / "restored.db"
        restored_storage = tmp_path / "restored_storage"
        result = restore_from_backup_bundle(
            backup_root=backup_dir,
            passphrase=passphrase,
            target_db=restored_db,
            target_storage=restored_storage,
        )
        assert result["restored_db"] is True
        assert result["restored_objects"] == 2
        assert result["missing_objects"] == []
        assert result["corrupt_objects"] == []

        restored_settings = Settings(
            inherit_env="test",
            database_url=f"sqlite:///{restored_db.as_posix()}",
            local_storage_root=restored_storage.as_posix(),
            auth_provider_mode="dev_jwt",
            auth_jwt_secret="backup-test-secret-key-at-least-32-bytes",
            ai_provider_mode="mock",
        )
        restored_app = create_app(restored_settings, init_sqlite_schema=False)
        restored_client = TestClient(restored_app)
        dl = restored_client.get(f"{base}/documents/{doc['id']}/download", headers=headers)
        assert dl.status_code == 200, f"Download after restore failed: {dl.status_code}"
        actual_sha = hashlib.sha256(dl.content).hexdigest()
        assert actual_sha == expected_sha, f"Checksum mismatch: {actual_sha} != {expected_sha}"

        q_dl = restored_client.get(f"{base}/documents/{q_doc_id}/download", headers=headers)
        assert q_dl.status_code == 403, f"Quarantined doc leaked after restore: {q_dl.status_code}"
        restored_app.state.engine.dispose()

        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
        print(
            f"Encrypted backup & restore verified: document={doc['id']} sha256={actual_sha} "
            f"objects={result['restored_objects']} duration_ms={elapsed_ms}"
        )


if __name__ == "__main__":
    main()
