$ErrorActionPreference = "Stop"

Write-Host "==> 1. Backend Pytest Suite"
& ".\.venv\Scripts\python.exe" -m pytest -v

Write-Host "==> 2. Phase 0 Deterministic Validation Spike"
& ".\.venv\Scripts\python.exe" scripts/phase0_spike.py

Write-Host "==> 3. Alembic Migration Round-Trip (Temporary SQLite)"
$tmpDb = "sqlite:///./tmp_verify_all.db"
& ".\.venv\Scripts\python.exe" -m alembic -x url="$tmpDb" upgrade head
& ".\.venv\Scripts\python.exe" -m alembic -x url="$tmpDb" downgrade base
& ".\.venv\Scripts\python.exe" -m alembic -x url="$tmpDb" upgrade head
Remove-Item "tmp_verify_all.db" -ErrorAction SilentlyContinue

Write-Host "==> 4. Frontend Vitest & TypeScript/Vite Production Build"
Push-Location "frontend"
try {
    npm test
    npm run build
} finally {
    Pop-Location
}

Write-Host "==> Verification suite finished."
