# INHERIT — Local Development Guide (Workstream P)

## Prerequisites
- **Python:** `3.12.10`
- **Node.js / npm:** Node 22+ (`v26.7.0` / `npm 11.19.0` verified locally)
- **Workspace:** `D:\Projects\INHERIT`

## 1. Backend Setup & Startup
```powershell
cd D:\Projects\INHERIT
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python -m alembic upgrade head
python scripts/seed_dev_db.py
python -m uvicorn backend.app.main:app --reload --port 8000
```

## 2. Frontend Setup & Startup
```powershell
cd D:\Projects\INHERIT\frontend
npm install
npm run dev
```
Open `http://localhost:5173`. Vite proxies `/api/*` requests to `http://localhost:8000` (or configure `VITE_API_BASE_URL`).

## 3. Running Verification Tests
```powershell
# Backend unit, security, knowledge, handover, and API tests
cd D:\Projects\INHERIT
.\.venv\Scripts\python.exe -m pytest -v

# Phase 0 deterministic validation spike
.\.venv\Scripts\python.exe scripts/phase0_spike.py

# Live PostgreSQL RLS test (requires external PostgreSQL 15+)
$env:TEST_DATABASE_URL="postgresql+psycopg://postgres:postgres@localhost:5432/inherit_test"
.\.venv\Scripts\python.exe -m pytest backend/tests/test_postgresql_rls.py -v

# Frontend tests & production build
cd D:\Projects\INHERIT\frontend
npm test
npm run build
```

## 4. Troubleshooting
- **Dev login returns 403:** Ensure `INHERIT_ENV=development` and `AUTH_PROVIDER_MODE=dev_jwt` in `.env` (dev login is intentionally disabled in `staging`/`production`).
- **Frontend `esbuild` error on Windows:** Run `node node_modules/esbuild/install.js` inside `frontend/`.
