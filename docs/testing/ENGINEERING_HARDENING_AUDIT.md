# INHERIT — Engineering Hardening Audit (Workstream A)

**Repository Audited:** `D:\Projects\INHERIT`  
**Baseline Commits:** `f6e4da5`, `57e23c5`  
**Audit Method:** Direct line-by-line inspection of `backend/app/`, `backend/migrations/`, `worker/`, and `frontend/src/`.

---

## 1. Executive Audit Summary

The baseline (`57e23c5`) provides a clean modular structure, solid Phase 0 validation rules, and working SQLite end-to-end tests, **but is NOT yet ready for private beta** due to several concrete backend, security, database, worker, and frontend completeness gaps identified below.

---

## 2. Frontend Feature Reality Classification

| Feature (`frontend/src/pages/WorkspacePage.tsx`) | Classification | Details |
|---|---|---|
| Dev Login & Auth State (`AuthContext.tsx`, `LoginPage.tsx`) | **Partially functional** | Works with `/auth/dev-login`; lacks automatic logout on `401` responses and lacks React Error Boundary. |
| Organization Selection & Creation | **Fully functional** | Wired to `GET /organizations` and `POST /organizations`. |
| Project Selection & Creation | **Fully functional** | Wired to `GET /projects` and `POST /projects`. |
| Project Overview | **Fully functional** | Wired to `GET /overview`; displays real DB counts. |
| Tasks (`Tasks` tab) | **Partially functional** | Supports create & list; **missing task status edit/update (`PATCH /tasks/{id}`)**. |
| Documents (`Documents` tab) | **Partially functional** | Supports upload & source listing; **missing document list, versions view, and download button**. |
| Knowledge (`Knowledge` tab) | **Partially functional** | Supports extraction & fact list; **missing keyword search and correction request/resolve UI**. |
| AI Assistant (`AI Assistant` tab) | **Partially functional** | Supports asking & viewing citations/uncertainty; **missing conversation history & explicit share-to-project action**. |
| Technical Decisions (`Decisions` tab) | **Partially functional** | List only; **missing decision creation form (`POST /decisions`)**. |
| Open Questions (`Open Questions` tab) | **Partially functional** | Create & list only; **missing status/resolution update (`PATCH /questions/{id}`)**. |
| Code Map (`Code Map` tab) | **Partially functional** | List only; **missing component & relationship creation forms**. |
| Handovers (`Handovers` tab) | **Partially functional** | List only; **missing handover creation, version review, task dispositions, approval (`project_owner` / `approved_without_departing_member`), publish/grant, and incoming onboarding view**. |
| Conversations (`project_shared`) | **Not implemented in UI** | Backend routes exist; no UI tab wired yet. |
| Notifications | **Partially functional** | Displays top 3 notifications in sidebar; lacks mark-as-read interaction. |

---

## 3. Code Audit Findings (Prioritized)

### [A-1] High — Cross-tenant user ID assignment not validated on task, question, and Code Map endpoints
- **File / Symbol:** `backend/app/api/v1/workspace_routes.py` (`create_task`, `update_task`, `create_open_question`, `update_open_question`, `create_code_component`)
- **Description:** Optional user ID fields (`assignee_user_id`, `assigned_user_id`, `owner_user_id`) are persisted without checking that the target user is a member of the organization/project.
- **Impact:** Allows cross-tenant user ID linkage or probing of user existence across organizations.
- **Recommended Fix:** Validate that any non-null target user ID holds an `OrganizationMember` (and/or `ProjectMember`) record in the same `organization_id` before persisting.
- **Verification:** Cross-tenant assignment rejection tests returning `404`/`422`.

### [A-2] High — `IntegrationConnection` missing composite `(organization_id, project_id)` foreign key
- **File / Symbol:** `backend/app/models/operations.py` (`IntegrationConnection`) and `backend/migrations/versions/20261209_0001_initial_schema.py`
- **Description:** `IntegrationConnection` has `organization_id` and `project_id` but omits `ForeignKeyConstraint(["organization_id", "project_id"], ["projects.organization_id", "projects.id"], ondelete="CASCADE")`.
- **Impact:** Database schema does not structurally prevent linking an integration in Org A to a project in Org B.
- **Recommended Fix:** Add a new Alembic migration (`20261209_0003_hardening_constraints_and_indexes.py`) adding the missing composite FK and query indexes.
- **Verification:** SQLite FK `IntegrityError` test + Alembic upgrade/downgrade test.

### [A-3] High — `create_app` does not fail closed at startup for unsafe production auth/AI config and triggers side effects on import
- **File / Symbol:** `backend/app/main.py` (`create_app`, module-level `app = create_app(init_sqlite_schema=True)`)
- **Description:** `build_auth_provider(cfg)` is only evaluated per-request in `get_current_user`, so a production process misconfigured with `AUTH_PROVIDER_MODE=dev_jwt` boots successfully and only crashes on first authenticated request. Also `request_id_ctx.set(None)` lacks a `try/finally` wrapper in middleware.
- **Impact:** Weak startup fail-closed guarantee and potential `request_id` context leakage on unhandled middleware exceptions.
- **Recommended Fix:** Validate auth/AI environment safety at `create_app` startup, wrap `request_id_ctx` in `try/finally`, and separate `/health` (liveness) from `/ready` (DB/worker/AI readiness).
- **Verification:** Startup unit test asserting `RuntimeError` when `inherit_env="production"` and `auth_provider_mode="dev_jwt"`.

### [A-4] High — JWT verification omits explicit `require` claims (`exp`, `sub`) and `get_current_user` ignores `user.is_active`
- **File / Symbol:** `backend/app/security/auth.py` (`DevJwtAuthProvider.verify_token`, `OIDCJwksAuthProvider.verify_token`), `backend/app/api/deps.py` (`get_current_user`)
- **Description:** `verify_token` does not pass `options={"require": ["exp", "sub"], "verify_nbf": True}`, and `get_current_user` does not reject deactivated users (`user.is_active is False`).
- **Impact:** Tokens without `exp` or disabled users could remain accepted.
- **Recommended Fix:** Enforce `require: ["exp", "sub"]`, `verify_exp`, `verify_nbf`, and reject inactive users in `get_current_user`.
- **Verification:** JWT security test matrix (expired, missing `exp`, `alg=none`, wrong sig, wrong aud/iss, inactive user).

### [A-5] High — Handover version/handover cross-binding and stale-version approval gaps
- **File / Symbol:** `backend/app/api/v1/knowledge_handover_routes.py` (`acknowledge_handover`, `revoke_handover_grant`), `backend/app/services/handover_service.py` (`publish_and_grant_handover`, `approve_handover_version`)
- **Description:** `acknowledge_handover` and `revoke_handover_grant` do not verify that `handover_version_id` / `grant.handover_id` matches the path `handover_id`. `approve_handover_version` does not block approving an older superseded version (`version.version_number < handover.current_version_number`).
- **Impact:** A caller could acknowledge or revoke across handover IDs within the same project or approve an outdated version.
- **Recommended Fix:** Enforce `version.handover_id == handover_id`, `grant.handover_id == handover_id`, and reject approvals on non-current/superseded versions.
- **Verification:** Handover negative workflow tests.

### [A-6] High — Upload signature validation & orphan storage cleanup missing
- **File / Symbol:** `backend/app/security/uploads.py` (`validate_upload`), `backend/app/services/document_service.py` (`upload_project_document`)
- **Description:** `.pdf` uploads are accepted without checking `%PDF-` magic bytes, `.json` is not verified as valid JSON, and `storage.put_bytes` runs before DB flush without deleting the stored object if DB persistence fails.
- **Impact:** Spoofed binaries renamed `.pdf` can be stored, and failed uploads leave orphan files on disk.
- **Recommended Fix:** Check magic bytes for `.pdf` (`%PDF-`) and UTF-8 JSON validity for `.json`, add `ObjectStorage.delete_bytes`, and clean up on DB error.
- **Verification:** Malformed PDF/JSON upload tests and rollback cleanup test.

### [A-7] High — SSRF validator omits port/query/fragment checks and DNS private-IP resolution validation
- **File / Symbol:** `backend/app/security/url_safety.py` (`validate_public_github_url`), `backend/app/integrations/github_public.py` (`fetch_public_github_metadata`)
- **Description:** `https://github.com:8443/org/repo` or query/fragment payloads pass `validate_public_github_url`, and outbound requests do not check resolved DNS IPs against private/loopback/link-local ranges.
- **Impact:** Unexpected ports or DNS-rebinding targets are not explicitly blocked before outbound connections.
- **Recommended Fix:** Reject non-443 ports, queries, and fragments; add `validate_resolved_public_ips` checking `socket.getaddrinfo` results against `ip.is_private | is_loopback | is_link_local | is_multicast | is_reserved`.
- **Verification:** SSRF test suite covering ports, IPv4/IPv6 loopback, private CIDRs, link-local, credentials, and mocked DNS rebinding.

### [A-8] High — Frontend tabs lack end-to-end mutation workflows (tasks edit, decisions, questions update, handover authoring/approvals/onboarding)
- **File / Symbol:** `frontend/src/pages/WorkspacePage.tsx`
- **Description:** Several tabs currently render read-only lists despite full backend API support.
- **Impact:** User cannot complete the full E2E continuity journey from the UI without calling the API directly.
- **Recommended Fix:** Modularize `frontend/src/features/` components and wire full create/update/approve/publish/onboarding interactions to the live `/api/v1` API.
- **Verification:** Vitest + React Testing Library integration tests with mocked `fetch` covering every journey step plus `tsc -b && vite build`.

### [A-9] Medium — Worker does not verify active project access at execution time or emit correlation logs
- **File / Symbol:** `worker/runner.py` (`process_single_job`)
- **Description:** Delayed `extract_source_knowledge` jobs do not re-verify that `actor_user_id` still holds project membership when the job executes, and job runs lack structured `job_id` correlation logs and `cancel_job` support.
- **Recommended Fix:** Check active project membership before execution, add structured correlation logging (no sensitive payloads), and add cancellation + worker reliability tests.

### [A-10] Medium — Unbounded list queries on workspace endpoints
- **File / Symbol:** `backend/app/api/v1/workspace_routes.py`, `knowledge_handover_routes.py`
- **Description:** List endpoints (`tasks`, `documents`, `decisions`, `questions`, `knowledge/facts`, `handovers`) return unbounded `.all()` lists without `limit`/`offset`.
- **Recommended Fix:** Support bounded `limit` (default 100, max 200) and `offset` query parameters while preserving list/paginated compatibility cleanly.

### [A-11] Informational — PostgreSQL RLS live execution remains blocked on host infrastructure
- **File / Symbol:** `backend/migrations/versions/20261209_0002_postgresql_rls.py`
- **Description:** Neither `psql`, PostgreSQL, nor `docker` is installed on the host. SQLite does not support PostgreSQL RLS.
- **Recommended Fix:** Add a dedicated `TEST_DATABASE_URL`-gated PostgreSQL RLS test suite (testing with a non-superuser role `NOBYPASSRLS`) and CI/local setup documentation.
