# INHERIT — Part 20.5.4: Security, Privacy & Tenant Isolation Audit

**Date:** 2026-12-20  
**Repository:** `D:\Projects\INHERIT`

## 1. Live Local PostgreSQL RLS Catalog Audit (`PostgreSQL 17.12`, Alembic `20261218_0012`)

| Catalog Check | Measured Value |
|---|---:|
| Public tables | **`43`** |
| Tables with `RLS ENABLED` | **`40`** |
| Tables with `FORCE ROW LEVEL SECURITY` | **`40`** |
| Total RLS policies (`pg_policies`) | **`46`** |

## 2. Security Controls Verified Locally

| Control | Implementation & Evidence | Status |
|---|---|---|
| Tenant-scoped session context | `set_tenant_context()` uses transaction-local `set_config('app.current_organization_id', ..., true)` (`backend/app/db/session.py`) | **PASS** |
| Non-superuser RLS test suite | `backend/tests/test_postgresql_rls.py` (enforced via `INHERIT_REQUIRE_PG_RLS=1` in CI; green on PG16 at `6afdf4e`) | **PASS (CI) / SKIPPED (local default)** |
| Cross-tenant retrieval & citations | `0` leaks in 22-question eval; cross-tenant citation IDs stripped into `rejected_ids` | **PASS** |
| Authorization fail-closed | Playwright `authorization.spec.ts` (`401` unauthenticated, `403` org-owner without project membership, `403` `incoming_member` on general assistant & full tasks) | **PASS** |
| Private conversation isolation | General/private conversations excluded from Project Intelligence retrieval | **PASS** |
| Upload & parser safety | ZIP-bomb, entry-count, compression-ratio, XXE (`defusedxml`), path traversal, timeout & char bounds (`parsers.py`) | **PASS** |
| Prompt-injection defenses | `<permitted_evidence>` / `<conversation_history>` / `<user_question>` XML fencing + `_strip_prompt_injection_lines()` (`evidence_pack.py`) | **PASS** |
| Frontend dependency audit | `npm audit`: **`0` vulnerabilities** (`critical:0, high:0, moderate:0, low:0, info:0`) | **PASS** |
| Secret & diff hygiene | `git diff --check` exit `0`; `SECRET_SCAN_COUNT=0`; `.env` untouched | **PASS** |

## 3. Remaining Security Conditions Before Public/External Beta
1. Push uncommitted Parts 20.1–20.4.x and confirm GitHub Actions `backend-and-rls` passes on PostgreSQL 16 with `NOBYPASSRLS`.
2. Configure production OIDC IdP, HTTPS/TLS, secret manager, and ClamAV daemon in staging.
