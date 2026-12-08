# INHERIT — Autonomous Build Report

## 1. Executive Summary
INHERIT was safely migrated out of OneDrive to `D:\Projects\INHERIT`, hardened against all Phase 0 audit findings, and built through a working local multi-tenant SaaS MVP spanning a modular FastAPI backend, Alembic schema + PostgreSQL RLS migrations, deterministic Knowledge Engine and Handover Engine, tenant-aware background worker, and React + TypeScript + Vite + Tailwind CSS frontend.

## 2. Current Repository Location
- **Active Repository:** `D:\Projects\INHERIT` (non-OneDrive local drive with 177+ GB free)
- **Original OneDrive Copy:** Preserved untouched at `C:\Users\Priya\OneDrive\Documents\HACKATHON\INHERIT--\INHERIT`
- **Specification Integrity:** `docs/product/INHERIT.docx` verified via SHA-256 (`349CF7BBF8348397885F9D2D979A20BBBBCD3AF2795CA5BABCEC37F52FCB2106`)

## 3. Architecture Implemented
- **Backend (`backend/app/`):** Modular monolith using Python 3.12.10, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, and PyJWT.
- **Worker (`worker/runner.py`):** Tenant-aware background job processor sharing domain modules and establishing transaction-local tenant context.
- **Frontend (`frontend/`):** React 18, TypeScript 5, Vite 6, Tailwind CSS 3, React Router 6, TanStack Query 5, Zod, Lucide icons, DOMPurify.

## 4. Phases Completed (Truthful Completion Table)

| Phase | Status | Notes |
|---|---|---|
| Phase 0 — AI Feasibility Spike | PARTIALLY COMPLETE | Deterministic pipeline & benchmark done; live BharatCode API test blocked on official endpoint & terms verification. |
| Phase 1 — Harden Phase 0 & Migration | COMPLETE | Migrated to `D:\Projects\INHERIT`, hardened schemas & validator, committed baseline `f6e4da5`. |
| Phase 2 — Architecture & Project Foundation | COMPLETE | System, DB, API, security, tenancy docs, 5 ADRs, and trackers created. |
| Phase 3 — Multi-Tenant Data Foundation | PARTIALLY COMPLETE | 30-table ORM, composite FKs, Alembic `0001` & `0002` (PG RLS) built; live PG RLS execution needs PG 15+. |
| Phase 4 — Authentication & Authorization | PARTIALLY COMPLETE | `AuthProvider` (`DevJwtAuthProvider` + `OIDCJwksAuthProvider`), RBAC, and privacy rules built & tested; managed auth tenant not provisioned. |
| Phase 5 — Backend Application | COMPLETE | `/api/v1` endpoints, request IDs, rate limiting, structured logging, error handling implemented & tested. |
| Phase 6 — Documents & Project Sources | PARTIALLY COMPLETE | Safe upload validation, SHA-256, versioning, local object storage, safe downloads implemented; PDF parser, ClamAV & S3 remain boundaries. |
| Phase 7 — Knowledge Engine | PARTIALLY COMPLETE | Two-pass extraction + deterministic `span_validator`, correction history, keyword search implemented. |
| Phase 8 — AI Provider Architecture | PARTIALLY COMPLETE | `AIProvider`, `EmbeddingProvider`, `MockAIProvider`, dev-only `BharatCodeDevProvider`, org token budget implemented; live BharatCode blocked. |
| Phase 9 — Project AI Assistant | COMPLETE | Grounded Q&A with citations, abstention, private-by-default history, explicit share. |
| Phase 10 — Tasks, Decisions & Open Questions | COMPLETE | Full CRUD, task dependencies, history, ADRs, 4-state open questions. |
| Phase 11 — Code Map | COMPLETE | Manual component/relationship registry with explicit scan limitations. |
| Phase 12 — Member Knowledge Cards | COMPLETE | Evidence-backed responsibility summaries without productivity scoring. |
| Phase 13 — Handover Engine | COMPLETE | Versioned handovers, independent dispositions, immutable approvals, unavailable-member override, scoped grants, onboarding. |
| Phase 14 — Notifications & Background Jobs | PARTIALLY COMPLETE | In-app notifications and tenant-aware worker built; Redis queue & email delivery remain boundaries. |
| Phase 15 — Frontend Product Experience | COMPLETE | React/TS/Vite/Tailwind SPA built, tested (`vitest`), and compiled (`tsc -b && vite build`). |
| Phase 16 — Security & Privacy | PARTIALLY COMPLETE | RBAC, composite FKs, RLS SQL, upload/SSRF/XSS/rate-limit controls implemented; live PG RLS & legal review pending. |
| Phase 17 — Testing & Quality | COMPLETE | 21 backend tests + 3 frontend tests + Phase 0 spike + Vite build passing. |
| Phase 18 — Local Dev & Staging Readiness | PARTIALLY COMPLETE | Local dev/seed/backup docs & health checks complete; live staging & restore test pending. |
| Phase 19–20 — MVP & Acceptance Checklist | PARTIALLY COMPLETE | Local E2E journey verified on SQLite + `MockAIProvider`; live PG/OIDC/BharatCode pending. |

## 5. Features Implemented
- Multi-tenant Organizations, Projects, Org/Project RBAC, Audit Logs, Notifications.
- Tasks with dependencies and immutable `TaskHistory`.
- Project Conversations and strictly private-by-default Member-to-AI Assistant threads (`private_ai` inaccessible even to org/project owners unless shared).
- Safe multipart document upload, immutable versions, SHA-256 checksums, safe download headers (`nosniff`, `attachment`).
- Technical Decisions, 4-state Open Questions, Manual Code Map, Evidence-backed Member Knowledge Cards.
- Two-pass Knowledge Extraction + deterministic `span_validator` + non-destructive Correction Requests.
- Versioned Handovers with independent `TaskDisposition` (`continue_as_is`, `needs_rework`, `blocked`, `drop`), dual approval, `approved_without_departing_member` with mandatory reason, publication, expiring/revocable `HandoverAccessGrant`, and scoped incoming-member onboarding.
- SSRF-safe public GitHub URL validation and metadata sync boundary.

## 6. Features Partially Implemented
- PostgreSQL RLS (migration written and verified via syntax/tests; live PG execution requires PostgreSQL server).
- Managed OIDC authentication (`OIDCJwksAuthProvider` implemented; requires external JWKS tenant).
- BharatCode API integration (`BharatCodeDevProvider` dev-only boundary implemented; requires verified endpoints & commercial terms).
- Binary PDF text extraction, ClamAV malware scanner, S3 storage adapter, Redis queue, and email delivery (clean interfaces/stubs ready).
- Frontend interactive sub-forms for handover version authoring/approval (list/view/overview/tasks/docs/knowledge/assistant/questions/codemap implemented; full handover approval UI forms can be expanded cleanly on top of the working API endpoints).

## 7. Features Not Implemented (Deferred by Spec/MVP Scope)
- Billing/subscriptions, private GitHub App OAuth, vector embeddings/`pgvector`, direct user-to-user messaging, Slack/Teams integrations, public deployment.

## 8. Database Design and Migration Status
- 30-table SQLAlchemy 2 schema in `backend/app/models/` with UUID primary keys, timestamps, `organization_id` + `project_id`, and composite `(organization_id, project_id)` foreign keys.
- Alembic migrations `20261209_0001_initial_schema` and `20261209_0002_postgresql_rls` verified cleanly (`upgrade head -> downgrade base -> upgrade head` on SQLite).

## 9. Authentication Status
- `AuthProvider` boundary in `backend/app/security/auth.py` with `OIDCJwksAuthProvider` for staging/prod and `DevJwtAuthProvider` strictly locked to `development`/`test`.

## 10. Tenant Isolation Status
- Enforced at three layers: (1) backend RBAC + `scoped_select`/`get_scoped_or_404`, (2) composite FKs verified by `IntegrityError` test, (3) PostgreSQL transaction-local `set_config('app.current_organization_id', ..., true)` + RLS migration `0002`.

## 11. AI Provider Status
- `AIProvider` + `EmbeddingProvider` interfaces, `MockAIProvider` (active default), and dev-only `BharatCodeDevProvider`. No live BharatCode requests made.

## 12. Knowledge Engine Status
- Operational locally with two-pass extraction, `span_validator`, conservative contradiction detection, abstention on unmatched queries, and superseding corrections.

## 13. Handover Workflow Status
- End-to-end API verified: draft -> v2 rework dispositions -> unavailable-member approval with mandatory reason -> publish + grant -> incoming onboarding -> acknowledgement -> immediate access revocation (`403`).

## 14. Frontend Status
- Builds cleanly (`tsc -b && vite build`) and passes 3 Vitest tests.

## 15. Security Implementation Status
- Backend RBAC, private-AI isolation, composite FKs, upload extension/MIME/size/null-byte checks, randomized UUID storage keys, `nosniff`/`X-Frame-Options: DENY`, DOMPurify HTML sanitization, SSRF GitHub URL validation, in-memory sliding-window rate limiter, structured secret-redacting JSON logs.

## 16. Test Results
- **Backend (`pytest -v`):** `21 passed, 0 failed` (`18.15s`).
- **Phase 0 Runner (`scripts/phase0_spike.py`):** Exit code `0` (`PASSED`).
- **Frontend (`npm test`):** `3 passed, 0 failed` (`3.45s`).
- **Frontend Build (`npm run build`):** Exit code `0` (`4.71s`).

## 17. Commands Executed
- `robocopy` migration to `D:\Projects\INHERIT`, SHA-256 verification (`22` files, `0` mismatches)
- `py -3.12 -m venv .venv`, `pip install -r requirements.txt`
- `python -m alembic upgrade head / downgrade base / upgrade head`
- `.\.venv\Scripts\python.exe -m pytest -v`
- `.\.venv\Scripts\python.exe scripts/phase0_spike.py`
- `npm install --no-audit --no-fund`, `npm test`, `npm run build`

## 18. Dependencies Installed
- **Backend (`.venv`):** `fastapi 0.165.2`, `uvicorn 0.56.0`, `pydantic 2.14.4`, `pydantic-settings 2.16.4`, `sqlalchemy 2.1.10`, `alembic 1.20.1`, `psycopg 3.3.10`, `httpx 0.29.0`, `python-dotenv 1.2.4`, `python-multipart 0.0.34`, `PyJWT 2.15.1`, `pytest 9.2.0`.
- **Frontend (`frontend/node_modules`):** `react`, `react-dom`, `react-router-dom`, `@tanstack/react-query`, `zod`, `dompurify`, `lucide-react`, `vite`, `typescript`, `tailwindcss`, `vitest`, `@testing-library/react`.

## 19. Environment Configuration Required
See `.env.example` (`DATABASE_URL`, `AUTH_PROVIDER_MODE`, `AUTH_JWKS_URL`, `AI_PROVIDER_MODE`, `BHARATCODE_*`).

## 20. Known Issues
See `docs/KNOWN_ISSUES.md`.

## 21. External Blockers
1. No local PostgreSQL / Docker / Redis on host to run live PG RLS integration tests.
2. BharatCode official API docs & commercial multi-tenant licensing not yet verified.
3. Managed OIDC auth provider tenant not yet provisioned.

## 22. Human Approvals Required
- Review and push commits to GitHub (none pushed).
- Provision PostgreSQL / Redis / managed OIDC provider / S3 bucket for staging.
- Confirm BharatCode commercial terms or select an alternative commercial AI provider.
- Decide whether to archive/remove the original OneDrive copy after confirming `D:\Projects\INHERIT`.

## 23. Exact Instructions to Run Locally
See `README.md` and `infra/LOCAL_DEVELOPMENT.md`.

## 24. Recommended Next Engineering Task
Provision a PostgreSQL 15+ dev/staging instance (or Docker Desktop), run `alembic upgrade head` against PostgreSQL, execute live PostgreSQL RLS isolation tests, and expand the Frontend Handover & Onboarding UI panels to cover full interactive version diffing, approval actions, and grant management.
