"""Verify non-destructive local SQLite + object storage backup and restore fidelity."""

from __future__ import annotations

import hashlib
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.app.core.config import Settings  # noqa: E402
from backend.app.main import create_app  # noqa: E402


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        live_db = tmp_path / "live.db"
        live_storage = tmp_path / "live_storage"
        backup_dir = tmp_path / "backup"
        backup_dir.mkdir(parents=True, exist_ok=True)
        restored_db = tmp_path / "restored.db"
        restored_storage = tmp_path / "restored_storage"

        # 1. Create live state with uploaded file, task, decision, and handover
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
        payload = b"Deterministic continuity document for backup verification."
        doc = client.post(
            f"{base}/documents",
            files={"file": ("continuity.md", payload, "text/markdown")},
            data={"title": "Continuity Spec"},
            headers=headers,
        ).json()
        expected_sha = hashlib.sha256(payload).hexdigest()

        app.state.engine.dispose()

        # 2. Consistent online SQLite backup API + object storage directory snapshot
        src_conn = sqlite3.connect(live_db)
        dst_conn = sqlite3.connect(backup_dir / "inherit_backup.db")
        with dst_conn:
            src_conn.backup(dst_conn)
        dst_conn.close()
        src_conn.close()
        shutil.copytree(live_storage, backup_dir / "storage_snapshot")

        # 3. Restore to clean target paths and verify API download checksum
        shutil.copy2(backup_dir / "inherit_backup.db", restored_db)
        shutil.copytree(backup_dir / "storage_snapshot", restored_storage)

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
        restored_app.state.engine.dispose()

        print(
            f"Backup and restore verified: document={doc['id']} sha256={actual_sha} "
            f"backup_bytes={(backup_dir / 'inherit_backup.db').stat().st_size}"
        )


if __name__ == "__main__":
    main()
