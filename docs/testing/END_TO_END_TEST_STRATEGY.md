# INHERIT End-to-End Test Strategy

## 1. Multi-Layer Test Pyramid

| Layer | Runner & Scope | Target / Files | What It Proves |
| --- | --- | --- | --- |
| **Deterministic AI & Validation Contracts** | `pytest` + `scripts/phase0_spike.py` | [test_phase0_validation.py](file:///D:/Projects/INHERIT/backend/tests/test_phase0_validation.py) | Pydantic strict schema rejection, exact substring provenance check, cross-project source rejection, `origin` vs `validation_status` separation, prompt injection immunity, unanswerable abstention |
| **Backend Integration, Tenant Isolation & Security** | `pytest` (`FastAPI TestClient` + SQLite & PG checks) | [test_end_to_end_mvp_api.py](file:///D:/Projects/INHERIT/backend/tests/test_end_to_end_mvp_api.py), [test_security_hardening.py](file:///D:/Projects/INHERIT/backend/tests/test_security_hardening.py), [test_tenancy_and_migrations.py](file:///D:/Projects/INHERIT/backend/tests/test_tenancy_and_migrations.py), [test_handover_and_knowledge_eval.py](file:///D:/Projects/INHERIT/backend/tests/test_handover_and_knowledge_eval.py) | Org/project boundaries, `private_ai` privacy, upload signature validation & rollback, SSRF IP/DNS checks, JWT fail-closed validation, handover version immutability, worker idempotency |
| **PostgreSQL RLS & Migration Parity** | `pytest` + `alembic` | [test_postgresql_rls.py](file:///D:/Projects/INHERIT/backend/tests/test_postgresql_rls.py) | Offline PostgreSQL DDL (`ENABLE` + `FORCE ROW LEVEL SECURITY` + composite FKs); live `NOSUPERUSER NOBYPASSRLS` pooled connection isolation when `TEST_DATABASE_URL` points to PostgreSQL 15/16 |
| **Frontend Component & Error Handling** | `vitest` (`jsdom` + `@testing-library/react`) | [App.test.tsx](file:///D:/Projects/INHERIT/frontend/src/App.test.tsx) | Unauthenticated guard, badge visual distinctions, HTML XSS sanitization, interactive API mocks across tabs, 403 alert handling |
| **Live Browser E2E (Journeys A–F)** | `@playwright/test` (Headless Chromium against live FastAPI + Vite dev server) | [inherit.spec.ts](file:///D:/Projects/INHERIT/frontend/e2e/inherit.spec.ts), [playwright.config.ts](file:///D:/Projects/INHERIT/frontend/playwright.config.ts) | Real browser verification of tenant onboarding, team & member cards, tasks/dependencies, decisions/open questions/code map, v1/v2 doc uploads + invalid `.exe` rejection, knowledge extraction/evidence/corrections, AI assistant citations/privacy, full handover draft -> v2 disposition -> approve -> publish & grant -> incoming onboarding & acknowledge -> grant revocation -> immediate access denial |

---

## 2. Running Locally

```powershell
# Backend suite
cd D:\Projects\INHERIT
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\python.exe scripts/phase0_spike.py

# Frontend Vitest + TypeScript/Vite Build
cd D:\Projects\INHERIT\frontend
npm test
npm run build

# Live Browser Playwright E2E Suite
npx playwright test --reporter=list
```
