# INHERIT — Part 20.6.1: PostgreSQL RLS Exception Closure

**Date:** 2026-12-20  
**Database:** `PostgreSQL 17.12 on x86_64-windows` | **Alembic:** `20261218_0012`  
**Local Role Checked:** `('postgres', rolsuper=True, rolbypassrls=True)` *(only role present locally)*

## 1. Exact Classification of All 3 Non-RLS Tables (out of 43 Public Tables)

| Table | Owner | RLS / FORCE | Policies | Rows | FKs | Classification | Why Safe / Access Boundary |
|---|---|---|---|---:|---|---|---|
| `alembic_version` | `postgres` | `False / False` | `0` | `1` | `[]` | `MIGRATION_OR_INTERNAL_METADATA` | Schema migration pointer only (`version_num`); no tenant/user data; never exposed by API. |
| `users` | `postgres` | `False / False` | `0` | `1` | `[]` | `USER_SCOPED_DATA` *(global identity directory)* | Columns: `external_subject`, `email`, `display_name`, `is_active`, `id`, timestamps. No `organization_id`/`project_id`. Required for auth/login bootstrap before any org context exists; never dumped globally. |
| `organizations` | `postgres` | `False / False` | `0` | `1` | `owner_user_id -> users.id` | `GLOBAL_SYSTEM_CONFIGURATION` *(tenant root entity)* | Root tenant table itself (`id`, `name`, `slug`, `owner_user_id`, `ai_daily_token_limit`). Has no `organization_id` column. Discovery (`GET /organizations`) joins through RLS-protected `organization_members` self-select policy (`20261209_0004`). |

## 2. All 40 Tenant-Scoped Tables (`RLS=True`, `FORCE_RLS=True`)
Total policies: **`46`** (`38 × 1` standard `tenant_isolation` policy + `organization_members × 4` + `notifications × 4`).  
Tables covered: `ai_usage_records`, `audit_logs`, `background_jobs`, `code_components`, `code_relationships`, `contribution_links`, `conversation_participants`, `conversations`, `correction_requests`, `document_versions`, `documents`, `handover_access_grants`, `handover_acknowledgements`, `handover_approvals`, `handover_items`, `handover_versions`, `handovers`, `integration_connections`, `knowledge_facts`, `member_knowledge_cards`, `messages`, `notifications`, `open_questions`, `organization_members`, `proactive_alerts`, `project_members`, `project_recommendations`, `project_repositories`, `project_risks`, `projects`, `repository_changed_files`, `repository_commits`, `repository_pull_requests`, `repository_sync_runs`, `source_chunks`, `source_records`, `task_dependencies`, `task_history`, `tasks`, `technical_decisions`.

## 3. Non-Superuser (`NOBYPASSRLS`) Verification Status
- **Local DB:** Only the default superuser role `postgres` exists; no new DB role was created (strict non-destructive DB boundary).
- **CI:** `backend/tests/test_postgresql_rls.py` runs with `INHERIT_REQUIRE_PG_RLS=1` on PostgreSQL 16 using a dedicated `NOBYPASSRLS` role (`6afdf4e` passed; **re-run pending push of uncommitted Parts 20.1–20.6**).

**Closure Verdict:** **CLOSED (catalog & classification)** — `43/43` tables classified, `0` unexplained tenant-scoped tables without RLS.
