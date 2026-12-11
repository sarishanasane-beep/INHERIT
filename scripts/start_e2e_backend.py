"""Start a clean isolated FastAPI server for Playwright E2E browser tests."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

import uvicorn

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def main() -> None:
    tmp_dir = REPO_ROOT / ".e2e_tmp"
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir, ignore_errors=True)
    tmp_dir.mkdir(parents=True, exist_ok=True)
    db_path = tmp_dir / "e2e.db"
    storage_dir = tmp_dir / "storage"
    storage_dir.mkdir(parents=True, exist_ok=True)

    os.environ["INHERIT_ENV"] = "test"
    os.environ["DATABASE_URL"] = f"sqlite:///{db_path.as_posix()}"
    os.environ["LOCAL_STORAGE_ROOT"] = storage_dir.as_posix()
    os.environ["AI_PROVIDER_MODE"] = "mock"
    os.environ["AUTH_PROVIDER_MODE"] = "dev_jwt"
    os.environ["AUTH_JWT_SECRET"] = "e2e-playwright-local-secret-key-32-bytes"
    os.environ["INHERIT_E2E_GITHUB_FIXTURE"] = "1"

    from backend.app.core.config import get_settings

    port = int(os.environ.get("E2E_BACKEND_PORT", "8111"))
    get_settings.cache_clear()
    uvicorn.run("backend.app.main:app", host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
