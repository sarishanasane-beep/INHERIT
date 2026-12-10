# INHERIT — Post-Prompt 12.4 Final Engineering & Architecture Audit

**Date:** 2026-12-10  
**Repository:** `D:\Projects\INHERIT`  
**Branch / Remote Sync:** `master` == `origin/master` @ `7eef914fcd20d84c10daab3410b4b807a15e2f75` (uncommitted local working tree changes only)  
**Authorization Status:** **NO cloud accounts created. NO infrastructure provisioned. NO deployments executed. NO money spent. NO Git commit. NO Git push.**  

---

## Final Engineering Verdict

### **`CONDITIONALLY APPROVED — EXTERNAL VALIDATION REQUIRED`**

INHERIT's codebase, database context architecture, malware-scanning lifecycle, quarantine isolation across retrieval/assistant paths, SQL query efficiency, Compose configuration, and local backup/recovery tooling are ready for a **single controlled staging pilot**. Deployment outside the local machine remains **strictly gated** on executing live external validations that cannot run on this Windows developer workstation (`Docker` + `clamd` physical RSS under `target_host_clamav_benchmark.sh`, live `PostgreSQL 16` / Supavisor `5432` `NOBYPASSRLS` test run, live `age` + `rclone` bucket restore drill, OIDC live PKCE login, and verified AI provider commercial/DPA terms).

---

## 1. Selected Staging Architecture & Immediate Fallback

| Role | Provider / Choice | Monthly Cost (Estimated INR w/ 18% IGST + ~2.5% FX) | Key Design Justification |
|---|---|---:|---|
| **Primary Compute (`Architecture C`)** | **Hetzner `CX23`** (`EU` Falkenstein/Helsinki + IPv4: `2 vCPU, 4 GB RAM, 40 GB NVMe`) | **`~₹729/mo`** (`€5.99/mo`; `~₹8,748/yr`) | **Controlled-Lifecycle ClamAV:** `CLAMAV_NO_FRESHCLAMD=true`, `mem_limit: 2048m`, `MaxThreads 2`, `ConcurrentDatabaseReload no`, off-peak `03:15 IST` `stop -> freshclam TestDatabases yes -> start` via [`scripts/staging_clamav_update.sh`](file:///D:/Projects/INHERIT/scripts/staging_clamav_update.sh), reserving `~735–1,535 MiB` physical headroom (`19–40%`) plus a `2 GB` emergency swapfile. |
| **Immediate Fallback** | **Hetzner `CX33`** (`4 vCPU, 8 GB RAM, 80 GB NVMe` + IPv4) | **`~₹1,095/mo`** (`€8.99/mo`; `~₹13,140/yr`) | Triggered immediately if [`scripts/target_host_clamav_benchmark.sh`](file:///D:/Projects/INHERIT/scripts/target_host_clamav_benchmark.sh) exceeds `3,150 MiB` physical RAM, triggers swap thrash during `2x 10 MiB` concurrent scans, or records any kernel OOM event. |
| **Managed Database** | **Supabase Free (`ap-south-1` Mumbai)** | **`₹0/mo`** *(up to `500 MB`)* | Supavisor **Session Mode (`port 5432`)** (`DB_POOL_SIZE=4`, `DB_MAX_OVERFLOW=2`, `<= 15` slot cap, `psycopg3` prepared statements + unconditional transaction-local `set_config` RLS). Pauses after `7` days inactivity; Supabase Pro (`$25/mo ≈ ₹2,810/mo`) deferred to post-staging beta. |
| **Private Object Storage & Backups** | **Backblaze B2** (`10 GB` free, Bucket Versioning + Object Lock) or **Cloudflare R2** (`10 GB` free + append-only bucket) | **`₹0/mo`** *(under `10 GB`)* | Dedicated `S3_KMS_KEY_ID=""` SigV4 compatibility, offline `age` public-key encryption at `03:00 IST`, append-only `rclone copy --ignore-existing` (never `--delete`), and separated live vs backup bucket credentials. |
| **Frontend & Identity** | **Cloudflare Pages + Auth0 Free (OIDC PKCE)** | **`₹0/mo`** | Built frontend bundle (`~377 kB` total uncompressed assets), SPA redirect PKCE flow verified in Vitest (`oidc.test.ts`). |
| **AI Provider** | **`AI_PROVIDER_MODE=mock`** initially | **`₹0/mo`** *(until cleared)* | Live external AI inference remains disabled until BharatCode or an alternative API provider passes commercial & DPA due diligence. |

> **Realistic Target Monthly Spend (`Architecture C` on `CX23` + VM snapshots + light overage/test spend):** **`~₹983/mo`** (within `₹0–₹1,000/mo`). Best case: **`~₹729/mo`**. Immediate `CX33` fallback: **`~₹1,095/mo`** (`+₹95/mo` over `₹1,000`).

---

## 2. Prompt 12 -> 12.4 Traceability Matrix (Implemented & Preserved)

| Finding / Gap Identified | Implemented Fix & Verification Scope | Location |
|---|---|---|
| Concurrent `clamd` + `freshclam TestDatabases yes` reload spikes `> 2.2 GiB` on `4 GB` host | Controlled-lifecycle `Architecture C`: `CLAMAV_NO_FRESHCLAMD=true`, `mem_limit: 2048m`, non-overlapping `03:15 IST` `stop -> freshclam -> start` script + target benchmark script (**Config & Bash syntax verified locally; Docker runtime pending target host**) | [`docker-compose.staging.yml`](file:///D:/Projects/INHERIT/docker-compose.staging.yml), [`scripts/staging_clamav_update.sh`](file:///D:/Projects/INHERIT/scripts/staging_clamav_update.sh), [`scripts/target_host_clamav_benchmark.sh`](file:///D:/Projects/INHERIT/scripts/target_host_clamav_benchmark.sh) |
| Blocking upload malware scan stalling async FastAPI event loop & leaked open handles | Offloaded blocking scan via `anyio.to_thread.run_sync(...)` with `try/finally: await file.close()`, bounded `10 MiB` streaming read, process-wide `get_shared_scan_semaphore`, strict `deadline` (**Verified locally w/ concurrent `/health` test**) | [`backend/app/api/v1/workspace_routes.py`](file:///D:/Projects/INHERIT/backend/app/api/v1/workspace_routes.py), [`backend/app/security/uploads.py`](file:///D:/Projects/INHERIT/backend/app/security/uploads.py) |
| Mid-scan unexpected worker exception leaving `Document.scan_status == "scanning"` | Wrapped worker job execution body inside `with db.begin_nested():` (`SAVEPOINT`) so crashes roll back partial domain state while preserving job retry metadata (**Verified via new regression test**) | [`worker/runner.py`](file:///D:/Projects/INHERIT/worker/runner.py), [`backend/tests/test_infrastructure_remediation.py`](file:///D:/Projects/INHERIT/backend/tests/test_infrastructure_remediation.py) |
| Quarantined / infected documents potentially surfaced via `ProjectSource` keyword search or assistant RAG | Added `Document` outer-join exclusion in `search_project_knowledge` dropping any linked source where `scan_status != "clean"` or `scan_checksum != checksum` (**Verified in pytest**) | [`backend/app/ai/retrieval/keyword_search.py`](file:///D:/Projects/INHERIT/backend/app/ai/retrieval/keyword_search.py) |
| Redundant DB round-trips per tenant request (`3` auth queries + duplicate context call + full `.all()` counts) | Consolidated `require_project_member` into single outer-joined SQL query, replaced 4 overview `.all()` fetches with SQL `func.count()`, removed duplicate `activate_tenant_context` (`knowledge_search 11->9`, `assistant_ask_mock 17->15`, `handover_create 17->15`, `document_download 6->4`) | [`backend/app/security/rbac.py`](file:///D:/Projects/INHERIT/backend/app/security/rbac.py), [`backend/app/api/v1/workspace_routes.py`](file:///D:/Projects/INHERIT/backend/app/api/v1/workspace_routes.py), [`scripts/benchmark_local.py`](file:///D:/Projects/INHERIT/scripts/benchmark_local.py) |
| Potential `db.info` transaction-context skipping across pooled connections | Unconditional transaction-local `SELECT set_config(..., true)` on PostgreSQL (**SQLite unit tested; live PG 16 / Supavisor `5432` still requires external DB**) | [`backend/app/db/session.py`](file:///D:/Projects/INHERIT/backend/app/db/session.py) |
| S3 credentials, SigV4, KMS header compatibility, & ransomware-resistant backups | Added `s3_access_key_id`/`s3_secret_access_key`, `s3v4`, `S3_KMS_KEY_ID=""`, `PGPASSWORD` env-only dump, append-only `--ignore-existing` mirror, manifest validation (**Simulated locally w/ OpenSSL & local dir; R2/B2 + `age` + `pg_dump` pending target host**) | [`backend/app/integrations/storage.py`](file:///D:/Projects/INHERIT/backend/app/integrations/storage.py), [`scripts/backup_recovery.py`](file:///D:/Projects/INHERIT/scripts/backup_recovery.py), [`scripts/staging_backup.sh`](file:///D:/Projects/INHERIT/scripts/staging_backup.sh) |

---

## 3. Release Gates (`G1–G10`) Status Matrix

| Gate | Requirement | Status | Basis / Verification Notes |
|---|---|---|---|
| **G1** | Live PostgreSQL 16 + `NOBYPASSRLS` + `FORCE ROW LEVEL SECURITY` verification | **CONDITIONAL** | Previously passed in GitHub Actions Run `#4` (`7eef914`); in current dirty workspace `TEST_DATABASE_URL` is unset (`psql` unavailable), so [`test_live_postgresql_rls_non_superuser_isolation`](file:///D:/Projects/INHERIT/backend/tests/test_postgresql_rls.py) skipped locally after Prompt 12.4 changes (`51 passed, 1 skipped`). Must re-run against real PostgreSQL 16 / Supavisor `5432`. |
| **G2** | Full local CI parity (Backend, Phase 0, Alembic round-trip, Frontend, Playwright E2E) | **PASS** | Executed cleanly after final edit: Pytest `51 passed, 0 failed, 1 skipped (PG RLS env unset)`; Phase 0 `PASSED`; Alembic SQLite `0001..0005` `upgrade->downgrade->upgrade` exit `0,0,0`; Vitest `7 passed`; Vite build passed; Playwright `11 passed (45.1s)`. |
| **G3** | ClamAV container RSS, `TestDatabases yes` `03:15 IST` reload, & `CX23` OOM benchmark | **FAIL / BLOCKED (Target Host Missing)** | Static config (`CLAMAV_NO_FRESHCLAMD=true`, `2048m`, `MaxThreads 2`, FD cap `< 1024`) verified in pytest & YAML validation, but `docker` & `clamd` are unavailable locally. Live execution of [`scripts/target_host_clamav_benchmark.sh`](file:///D:/Projects/INHERIT/scripts/target_host_clamav_benchmark.sh) is mandatory before inviting users. |
| **G4** | Malware quarantine fails closed across uploads, worker crashes, downloads & AI retrieval | **PASS** | Async thread offload (`anyio.to_thread.run_sync`), `SAVEPOINT` crash rollback (`worker/runner.py`), `403` blocked downloads, and outer-join exclusion in `search_project_knowledge` verified in pytest & local backup drill. |
| **G5** | Staging PostgreSQL + Object Storage coordinated backup/restore drill | **CONDITIONAL** | [`scripts/verify_local_backup_restore.py`](file:///D:/Projects/INHERIT/scripts/verify_local_backup_restore.py) passed (`2877.75 ms`, `objects=2`, tamper rejection verified). Real `pg_dump`/`pg_restore`, `age`, & `rclone` against Supabase + R2/B2 await provisioned endpoints. |
| **G6** | Managed OIDC PKCE live end-to-end authentication | **CONDITIONAL** | OIDC fail-closed JWT checks + PKCE frontend rendering pass in unit tests; live Auth0/Cognito tenant verification awaits staging OIDC provisioning. |
| **G7** | AI provider legal / commercial / DPA terms (BharatCode or alternative) | **CONDITIONAL** | Prompt-injection safety, mock mode isolation, & quarantine retrieval exclusion pass locally; commercial API key terms remain unapproved (`AI_PROVIDER_MODE=mock` in staging `.env` default). |
| **G8** | Budget realism (`₹0–₹1,000/mo`) & immediate escalation threshold | **PASS** | `Architecture C` on `Hetzner CX23` (`~₹729/mo` base, `~₹983/mo` realistic w/ VM snapshots) satisfies `<= ₹1,000/mo`, with pre-defined **`CX33` (`~₹1,095/mo`)** fallback if `RSS > 3,150 MiB`. |
| **G9** | Secret hygiene & artifact cleanliness | **PASS** | Regex secret scan (`SECRET_SCAN_HITS= []`), no secrets committed, `PGPASSWORD` passed only via `libpq` env, `.env.example` placeholder-only. |
| **G10** | Git safety & authorization compliance | **PASS** | `master` == `origin/master` @ `7eef914fcd20d84c10daab3410b4b807a15e2f75`; zero commits, zero pushes, zero cloud resources created, zero spending. |

---

## 4. Exact Post-Final-Edit Verification Ledger

1. **Backend Pytest:** `.\.venv\Scripts\python.exe -m pytest -v -rs backend/tests` -> **`51 passed, 0 failed, 1 skipped`** (`test_live_postgresql_rls_non_superuser_isolation` skipped because `TEST_DATABASE_URL` is unset), `56.01s`.
2. **Local Backup & Restore Simulation:** `.\.venv\Scripts\python.exe scripts/verify_local_backup_restore.py` -> **PASSED** (`duration_ms=2877.75`, `objects=2`, `sha256=9f1cfb45679097062fe95dfcb02df77e8c374ffb4381ccf1ac7f3fba76ff3392`).
3. **Phase 0 Spike:** `.\.venv\Scripts\python.exe scripts/phase0_spike.py` -> **`Phase 0 deterministic validation PASSED.`**
4. **Local Benchmark ([`scripts/benchmark_local.py`](file:///D:/Projects/INHERIT/scripts/benchmark_local.py)):**
   - `health`: median `5.55 ms`, avg SQL `0.0`
   - `overview`: median `11.78 ms`, avg SQL `7.0`
   - `list_tasks_25`: median `10.36 ms`, avg SQL `3.0`
   - `knowledge_search`: median `13.25 ms`, avg SQL `9.0` *(down from `11.0`)*
   - `knowledge_extract_mock`: median `27.82 ms`, avg SQL `9.0` *(down from `11.0`)*
   - `assistant_ask_mock`: median `30.63 ms`, avg SQL `15.0` *(down from `17.0`)*
   - `handover_create`: median `31.87 ms`, avg SQL `15.0` *(down from `17.0`)*
   - `document_download`: median `11.52 ms`, avg SQL `4.0` *(down from `6.0`)*
5. **Alembic SQLite Migration Round-Trip (`0001..0005`):** `upgrade head -> downgrade base -> upgrade head` -> **PASSED** (`ALEMBIC_EXITS=0,0,0`).
6. **Static & Dependency Hygiene:**
   - `yaml.safe_load` (`docker-compose.yml`, `docker-compose.staging.yml`, `.github/workflows/*.yml`): **`YAML_VALIDATION_OK`**
   - `bash -n` (`scripts/staging_backup.sh`, `scripts/staging_clamav_update.sh`, `scripts/target_host_clamav_benchmark.sh`): **`BASH_SYNTAX_EXIT=0`**
   - `pip check`: **`No broken requirements found.`**
   - Secret scan: **`SECRET_SCAN_HITS= []`**
7. **Frontend & Playwright E2E:**
   - `npm test` (Vitest): **`7 passed`** (`2 test files`, `4.64s`)
   - `npm run build` (`tsc -b && vite build`): **PASSED** (`dist/index.html 0.47 kB`, `dist/assets/index-CUHvlB73.css 15.95 kB`, `dist/assets/index-B3nvAc5I.js 360.21 kB`, `4.99s`)
   - `npx playwright test --reporter=list`: **`11 passed (45.1s)`**

---

## 5. Prompt 12.4 Deliverable Artifacts

1. [`docs/deployment/FINAL_INFRASTRUCTURE_ARCHITECTURE_PROMPT_12_4.md`](file:///D:/Projects/INHERIT/docs/deployment/FINAL_INFRASTRUCTURE_ARCHITECTURE_PROMPT_12_4.md)
2. [`docs/deployment/FINAL_CLAMAV_AND_SCANNER_ARCHITECTURE_PROMPT_12_4.md`](file:///D:/Projects/INHERIT/docs/deployment/FINAL_CLAMAV_AND_SCANNER_ARCHITECTURE_PROMPT_12_4.md)
3. [`docs/deployment/FINAL_RESOURCE_AND_MEMORY_BUDGET_PROMPT_12_4.md`](file:///D:/Projects/INHERIT/docs/deployment/FINAL_RESOURCE_AND_MEMORY_BUDGET_PROMPT_12_4.md)
4. [`docs/deployment/FINAL_DATABASE_AND_TENANCY_READINESS_PROMPT_12_4.md`](file:///D:/Projects/INHERIT/docs/deployment/FINAL_DATABASE_AND_TENANCY_READINESS_PROMPT_12_4.md)
5. [`docs/deployment/FINAL_STORAGE_AND_RECOVERY_ARCHITECTURE_PROMPT_12_4.md`](file:///D:/Projects/INHERIT/docs/deployment/FINAL_STORAGE_AND_RECOVERY_ARCHITECTURE_PROMPT_12_4.md)
6. [`docs/deployment/FINAL_PROVIDER_AND_INR_COST_COMPARISON_PROMPT_12_4.md`](file:///D:/Projects/INHERIT/docs/deployment/FINAL_PROVIDER_AND_INR_COST_COMPARISON_PROMPT_12_4.md)
7. [`docs/deployment/FINAL_PRE_STAGING_RUNBOOK_PROMPT_12_4.md`](file:///D:/Projects/INHERIT/docs/deployment/FINAL_PRE_STAGING_RUNBOOK_PROMPT_12_4.md)
8. [`docs/reports/POST_PROMPT_12_4_FINAL_ENGINEERING_AND_ARCHITECTURE_AUDIT.md`](file:///D:/Projects/INHERIT/docs/reports/POST_PROMPT_12_4_FINAL_ENGINEERING_AND_ARCHITECTURE_AUDIT.md) (this document)

*(Revision notice banners added without removing historical findings to [`POST_PROMPT_12_1_INFRASTRUCTURE_FEASIBILITY.md`](file:///D:/Projects/INHERIT/docs/reports/POST_PROMPT_12_1_INFRASTRUCTURE_FEASIBILITY.md), [`POST_PROMPT_12_2_FINAL_INFRASTRUCTURE_AUDIT.md`](file:///D:/Projects/INHERIT/docs/reports/POST_PROMPT_12_2_FINAL_INFRASTRUCTURE_AUDIT.md), and [`POST_PROMPT_12_3_CRITICAL_CONFIGURATION_AUDIT.md`](file:///D:/Projects/INHERIT/docs/reports/POST_PROMPT_12_3_CRITICAL_CONFIGURATION_AUDIT.md).)*
