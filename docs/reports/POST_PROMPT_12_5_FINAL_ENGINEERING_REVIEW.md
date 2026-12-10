# INHERIT — Post-Prompt 12.5 Final Engineering Review & Release-Candidate Readiness Report

**Date:** 2026-12-10  
**Repository:** `D:\Projects\INHERIT`  
**Branch:** `master`  
**Last Committed Baseline (`HEAD` == `origin/master`):** `7eef914fcd20d84c10daab3410b4b807a15e2f75`  

---

## 1. Executive Verdict

### **`RELEASE-CANDIDATE READY FOR CI`**

Every verified defect uncovered across Prompts 12 through 12.4 and the Prompt 12.5 line-by-line code/diff audit has been fixed cleanly within INHERIT's existing architecture and proven via local regression suites (`53 passed, 0 failed, 1 skipped` in backend `pytest` with `TEST_DATABASE_URL` unset; `7 passed` Vitest; `tsc -b` + `vite build` passed; `11 passed` Playwright E2E; Alembic `0001..0005` SQLite round-trip passed; Phase 0 passed; local encrypted backup/restore passed; `git diff --check`, YAML, Bash syntax, `pip check`, and regex secret scan clean). Promotion beyond release-candidate status remains gated strictly on **live CI execution (G13)** of the uncommitted working tree changes, **target-host Linux/Docker/ClamAV benchmarking (G14)**, **live Supavisor PostgreSQL 16 + `age`/`rclone`/OIDC verification (G7–G9)**, and **AI commercial/DPA approval (G15)**.

> **Explicit Safety Statement (Section 14.18):** **Zero Git commits, zero Git pushes, zero branch merges, zero deployments, zero cloud accounts, zero infrastructure provisioning, zero external data uploads, and zero financial spending occurred during this work.**

---

## 2. Exact Git Baseline

- **Repository Root:** `D:/Projects/INHERIT`
- **Current Branch:** `master`
- **Local `HEAD`:** `7eef914fcd20d84c10daab3410b4b807a15e2f75`
- **Remote `origin/master`:** `7eef914fcd20d84c10daab3410b4b807a15e2f75`
- **`git diff --check`:** Passed (`exit 0`, zero whitespace/conflict marker errors).

---

## 3. Complete Modified & Untracked File Inventory

### Modified / Deleted Tracked Files (since `7eef914fcd20d84c10daab3410b4b807a15e2f75`)
- `M` [`.env.example`](file:///D:/Projects/INHERIT/.env.example) — Supavisor pool sizing, S3 access key placeholders, `S3_KMS_KEY_ID` note, `CLAMAV_MAX_CONCURRENT_SCANS`, `CLAMAV_QUEUE_WAIT_SECONDS`, `WORKER_POLL_INTERVAL_SECONDS`.
- `M` [`.gitignore`](file:///D:/Projects/INHERIT/.gitignore) — Added `*.tsbuildinfo` (`Prompt 12.5`).
- `M` [`backend/app/ai/retrieval/keyword_search.py`](file:///D:/Projects/INHERIT/backend/app/ai/retrieval/keyword_search.py) — Malware-aware `Document` + `DocumentVersion` + deleted-source + `KnowledgeFact` provenance filtering (`Prompts 12.4 & 12.5`).
- `M` [`backend/app/api/v1/workspace_routes.py`](file:///D:/Projects/INHERIT/backend/app/api/v1/workspace_routes.py) — `func.count` overview aggregates, removal of duplicate context call, bounded async thread-offloaded upload scanning with `finally: await file.close()`.
- `M` [`backend/app/core/config.py`](file:///D:/Projects/INHERIT/backend/app/core/config.py) — `s3_access_key_id`, `s3_secret_access_key`, `clamav_max_concurrent_scans`, `clamav_queue_wait_seconds`, `worker_poll_interval_seconds`.
- `M` [`backend/app/db/session.py`](file:///D:/Projects/INHERIT/backend/app/db/session.py) — Unconditional transaction-local `SELECT set_config(..., true)` enforcement on PostgreSQL.
- `M` [`backend/app/integrations/storage.py`](file:///D:/Projects/INHERIT/backend/app/integrations/storage.py) — Explicit S3 credentials + `Config(signature_version="s3v4")`.
- `M` [`backend/app/security/rbac.py`](file:///D:/Projects/INHERIT/backend/app/security/rbac.py) — Single outer-joined SQL `require_project_member` lookup.
- `M` [`backend/app/security/uploads.py`](file:///D:/Projects/INHERIT/backend/app/security/uploads.py) — Shared process-wide `get_shared_scan_semaphore`, total wall-clock `deadline`, streaming `read_upload_bounded`.
- `M` [`backend/app/services/document_service.py`](file:///D:/Projects/INHERIT/backend/app/services/document_service.py) — `pre_scanned_result` + strict `pre_scanned_checksum` digest match.
- `M` [`backend/app/services/knowledge_service.py`](file:///D:/Projects/INHERIT/backend/app/services/knowledge_service.py) — Blocked AI extraction from deleted, missing-doc, superseded, unverified, or checksum-mismatched document versions (`Prompt 12.5`).
- `M` [`docker-compose.yml`](file:///D:/Projects/INHERIT/docker-compose.yml) — Localhost port bindings (`127.0.0.1`), bounded ClamAV profile, logging rotation.
- `M` [`docs/deployment/HOSTING_PROVIDER_COMPARISON.md`](file:///D:/Projects/INHERIT/docs/deployment/HOSTING_PROVIDER_COMPARISON.md) — Consolidation banners pointing to Prompt 12+ architecture docs.
- `M` [`frontend/tsconfig.json`](file:///D:/Projects/INHERIT/frontend/tsconfig.json) — Directed TypeScript incremental build cache to `./node_modules/.tmp/tsconfig.tsbuildinfo` (`Prompt 12.5`).
- `D` `frontend/tsconfig.tsbuildinfo` — Removed tracked TypeScript build cache artifact (`Prompt 12.5`).
- `M` [`scripts/verify_local_backup_restore.py`](file:///D:/Projects/INHERIT/scripts/verify_local_backup_restore.py) — Encrypted bundle, append-only mirror, and quarantined-doc (`403`) restore verification.
- `M` [`worker/runner.py`](file:///D:/Projects/INHERIT/worker/runner.py) — Nested `SAVEPOINT`, `scan_document_version`, configurable poll interval, atomic claim guard, early-return logging fix, engine cleanup (`Prompts 12.2–12.5`).

### New Untracked Files
- [`docker-compose.staging.yml`](file:///D:/Projects/INHERIT/docker-compose.staging.yml)
- [`infra/caddy/Caddyfile.staging`](file:///D:/Projects/INHERIT/infra/caddy/Caddyfile.staging)
- [`infra/clamav/clamd.conf`](file:///D:/Projects/INHERIT/infra/clamav/clamd.conf), [`infra/clamav/freshclam.conf`](file:///D:/Projects/INHERIT/infra/clamav/freshclam.conf)
- [`scripts/backup_recovery.py`](file:///D:/Projects/INHERIT/scripts/backup_recovery.py), [`scripts/staging_backup.sh`](file:///D:/Projects/INHERIT/scripts/staging_backup.sh), [`scripts/staging_clamav_update.sh`](file:///D:/Projects/INHERIT/scripts/staging_clamav_update.sh), [`scripts/target_host_clamav_benchmark.sh`](file:///D:/Projects/INHERIT/scripts/target_host_clamav_benchmark.sh)
- [`backend/tests/test_infrastructure_remediation.py`](file:///D:/Projects/INHERIT/backend/tests/test_infrastructure_remediation.py)
- `docs/deployment/` (Prompt 12, 12.1, 12.2, and 12.4 planning, architecture, cost, storage, and runbook Markdown files)
- `docs/reports/` (`POST_PROMPT_12_*` through `POST_PROMPT_12_5_FINAL_ENGINEERING_REVIEW.md`)

---

## 4. Findings by Severity (Prompt 12.5 Independent Audit)

1. **[HIGH] Deleted Document & Superseded Version Bypass in Knowledge Retrieval (`keyword_search.py`, `knowledge_service.py`):**
   - *Defect:* `Document.id.is_(None)` on the outer join allowed `SourceRecordModel` rows whose backing `Document` had been deleted (`processing_status="source_document_deleted"`) or whose `external_ref` pointed to a missing `Document` to remain searchable; additionally, old superseded `DocumentVersion` rows and `KnowledgeFact` rows referencing blocked document sources were not filtered out.
   - *Resolution:* Implemented `_is_source_retrieval_allowed`, joined `DocumentVersion` against `cast(version_number, String) == SourceRecordModel.version`, blocked `source_document_deleted`, missing-doc links on `architecture_doc`/`overview`, superseded/checksum-mismatched versions, and excluded any `KnowledgeFact` citing a blocked source ID. Added matching guards in `extract_claims_from_source`.
2. **[HIGH] Worker Non-Atomic Job Claim, Early-Return Log Skip, & Engine Leak (`worker/runner.py`):**
   - *Defect:* `process_single_job` only skipped `{"succeeded", "cancelled"}` (leaving `"running"` and `"failed"` exposed to duplicate/replayed execution under concurrent pollers); early `return` on `scan_failed` inside `with db.begin_nested():` skipped `worker_job_finished` logging and mislabeled terminal failure as `"retry scheduled"`; `run_worker_loop` created an engine when `session_factory is None` without `dispose()`.
   - *Resolution:* Added terminal/active guard `{"succeeded", "cancelled", "failed", "running"}`, atomic conditional `UPDATE ... WHERE status IN ('queued', 'retry_scheduled') AND attempt_count < max_attempts` claim check, PostgreSQL `.with_for_update(skip_locked=True)` on candidate selection, uniform `deferred_scan_retry` logging/message handling, and `try/finally` engine disposal.
3. **[HIGH] Controlled ClamAV Updater Blind Restart & Unbounded Update Execution (`scripts/staging_clamav_update.sh`, `scripts/target_host_clamav_benchmark.sh`):**
   - *Defect:* `trap restart_clamav EXIT` restarted `clamav` even when it was intentionally stopped prior to running the updater; `freshclam` had no execution `timeout`; post-failure recovery `up -d clamav` omitted health verification; missing DB file checks; `target_host_clamav_benchmark.sh` did not exit non-zero on health timeout or detected `dmesg` OOM events.
   - *Resolution:* Tracked `WAS_RUNNING`/`STOPPED_BY_SCRIPT`, added `docker`/`timeout`/file preflight checks, bounded `freshclam` with `timeout -k 10`, added `INT`/`TERM` traps, verified `.cvd`/`.cld` files before start, verified `healthy` (`PING->PONG`) on both normal update and prior-DB fallback recovery while preserving non-zero failure exit codes, and added fail-closed checks to `target_host_clamav_benchmark.sh`.
4. **[MEDIUM] Non-Atomic Backup Staging, Retention Floor, & Restore Overwrite Risk (`scripts/backup_recovery.py`, `scripts/staging_backup.sh`):**
   - *Defect:* `create_encrypted_backup_bundle` overwrote the fixed `inherit_pg_equivalent.db.enc` target BEFORE object replication completed; `restore_from_backup_bundle` could overwrite an existing database path or write into `backup_root`; `staging_backup.sh` pruned via `--min-age` without confirming `ARCHIVE_COUNT > 1` or bucket isolation.
   - *Resolution:* Staged `.tmp` archive and manifest with atomic `.replace()` only after replication succeeds (unlinking `.tmp` on failure), added `overwrite: bool = False` and `backup_root` boundary refusal to `restore_from_backup_bundle`, and added `ARCHIVE_COUNT > 1`, `RAW_BYTES > 0`, `LIVE != BACKUP` checks, and `unset PGPASSWORD` cleanup to `staging_backup.sh`.
5. **[LOW] Tracked TypeScript Incremental Cache (`frontend/tsconfig.tsbuildinfo`) & Workspace Artifacts:**
   - *Defect:* `npm run build` modified tracked `frontend/tsconfig.tsbuildinfo`, while temporary test DBs (`inherit_dev.db`, `.e2e_tmp`), `local_storage`, and `frontend/test-results` accumulated locally.
   - *Resolution:* Redirected `tsBuildInfoFile` into `./node_modules/.tmp/tsconfig.tsbuildinfo`, added `*.tsbuildinfo` to `.gitignore`, deleted `frontend/tsconfig.tsbuildinfo` (`D` in working tree), and removed temporary local test outputs.

---

## 5. Fixes Performed (Summary)
- [`worker/runner.py`](file:///D:/Projects/INHERIT/worker/runner.py)
- [`backend/app/ai/retrieval/keyword_search.py`](file:///D:/Projects/INHERIT/backend/app/ai/retrieval/keyword_search.py)
- [`backend/app/services/knowledge_service.py`](file:///D:/Projects/INHERIT/backend/app/services/knowledge_service.py)
- [`scripts/staging_clamav_update.sh`](file:///D:/Projects/INHERIT/scripts/staging_clamav_update.sh) & [`scripts/target_host_clamav_benchmark.sh`](file:///D:/Projects/INHERIT/scripts/target_host_clamav_benchmark.sh)
- [`scripts/backup_recovery.py`](file:///D:/Projects/INHERIT/scripts/backup_recovery.py) & [`scripts/staging_backup.sh`](file:///D:/Projects/INHERIT/scripts/staging_backup.sh)
- [`.gitignore`](file:///D:/Projects/INHERIT/.gitignore), [`frontend/tsconfig.json`](file:///D:/Projects/INHERIT/frontend/tsconfig.json), & [`backend/tests/test_infrastructure_remediation.py`](file:///D:/Projects/INHERIT/backend/tests/test_infrastructure_remediation.py)

---

## 6. Worker Transaction & Savepoint Review (**VERIFIED LOCALLY** on SQLite; PG RLS **NOT RUN — ENVIRONMENT UNAVAILABLE**)
Exact transaction lifecycle inside [`process_single_job`](file:///D:/Projects/INHERIT/worker/runner.py):
1. Opens `tenant_transaction(session_factory, organization_id)` -> calls `set_tenant_context(db, organization_id)` (`SELECT set_config('app.current_organization_id', ..., true)` on PG).
2. Verifies `BackgroundJob` exists under `(job_id, organization_id)`, rejects `status in {"succeeded", "cancelled", "failed", "running"}`, checks `attempt_count < max_attempts`, and performs an atomic conditional `UPDATE ... SET status='running', attempt_count=attempt_count+1`.
3. Executes payload inside `with db.begin_nested():` (`SAVEPOINT`): re-verifies active `Project` and actor `PROJECT_WRITE_ROLES`; runs `extract_claims_from_source` or `run_document_version_scan`.
4. Any unexpected `Exception` rolls back ONLY to the `SAVEPOINT`, leaving parent session & tenant GUC intact so outer `except` persists `attempt_count`, `error_category`, `safe_error_message`, and `retry_scheduled` / `failed`. Transient `scan_failed` exits the savepoint cleanly with `deferred_scan_retry=True` and logs `worker_job_finished`.
5. Bounded retry delay via `compute_retry_backoff_seconds` (`2s .. 300s` capped); `run_worker_loop` handles `SIGTERM`/`SIGINT` and disposes self-created engines.

---

## 7. ClamAV Controlled Lifecycle & Recovery Review (**VERIFIED LOCALLY (Static / Unit)**; **NOT RUN — ENVIRONMENT UNAVAILABLE** for live container)
- **Update Lifecycle ([`scripts/staging_clamav_update.sh`](file:///D:/Projects/INHERIT/scripts/staging_clamav_update.sh)):** Verifies tools/files -> checks `WAS_RUNNING` -> stops `clamav` only if running -> runs bounded `timeout` `freshclam` (`CLAMAV_NO_FRESHCLAMD=false`, `TestDatabases yes`) -> checks non-empty `main.*` & `daily.*` DBs -> starts `clamav` only if `WAS_RUNNING=true` -> polls health (`PING->PONG`). Failure/timeout/signal invokes cleanup trap: recovers prior healthy scanner if stopped by script and preserves non-zero failure exit code; never blindly starts an already-stopped scanner.
- **Scanner Fail-Closed Safety ([`uploads.py`](file:///D:/Projects/INHERIT/backend/app/security/uploads.py), [`workspace_routes.py`](file:///D:/Projects/INHERIT/backend/app/api/v1/workspace_routes.py)):** Process-wide shared `BoundedSemaphore(2)`, `2.0s` queue timeout, streaming `10 MiB` bound (`read_upload_bounded`), `anyio.to_thread.run_sync` offload, strict `deadline` deadline in `_communicate_instream`, SHA-256 digest binding (`pre_scanned_checksum`), terminal `infected` transition, **VERIFIED LOCALLY**.
- **Config Cross-Check:** `CLAMAV_NO_FRESHCLAMD=true`, `ConcurrentDatabaseReload no`, `TestDatabases yes`, `MaxThreads 2`, `MaxQueue 8`, `StreamMaxLength 12M`, `MaxFileSize 12M`, `MaxScanSize 25M`, `FD bound=44 < 1024`, `mem_limit=2048m`, `MAX_UPLOAD_BYTES=10485760` (`Caddy max_size 11MB`), `03:15 IST` update schedule (`03:00 IST` backup) align across all files.

---

## 8. Malware-Aware Knowledge Retrieval Review (**VERIFIED LOCALLY**)
Verified in [`keyword_search.py`](file:///D:/Projects/INHERIT/backend/app/ai/retrieval/keyword_search.py) & [`knowledge_service.py`](file:///D:/Projects/INHERIT/backend/app/services/knowledge_service.py) via `test_quarantined_documents_excluded_from_search_and_assistant` and `test_retrieval_blocks_deleted_superseded_tampered_and_fact_provenance`:
- Blocks: `pending_scan`, `scanning`, `scan_failed`, `infected`, tampered checksums (`Document.checksum != scan_checksum`), deleted documents (`source_document_deleted`), missing linked documents (`architecture_doc`/`overview` with dead `external_ref`), superseded document versions (`v1` once `v2` supersedes cleanly), and `KnowledgeFact` rows referencing any blocked source.
- Preserves legitimate non-document knowledge (`discussion`, `task`, `decision`, `code_note`, manual/test `architecture_doc` with `external_ref=None`) with deduplication (`seen_source_ids`) and strict `(organization_id, project_id)` tenancy scoping.

---

## 9. Database, RLS & Pooling Review (**STATIC / SQLITE VERIFIED LOCALLY**; **LIVE PG NOT RUN — ENVIRONMENT UNAVAILABLE**)
- Unconditional transaction-local `SELECT set_config(..., true)` confirmed in [`session.py`](file:///D:/Projects/INHERIT/backend/app/db/session.py).
- Single outer-joined `require_project_member` preserves explicit org, project, and membership 404/403 separation (`rbac.py`).
- Supavisor Session Mode (`5432`) pool allocation matches `.env.example` & Compose (`API 3+2 = 5`, `Worker 1+1 = 2`, total max `7 <= 15`).
- Alembic migrations `20261209_0001`–`20261209_0005` passed SQLite `upgrade head -> downgrade base -> upgrade head` (`ALEMBIC_EXITS=0,0,0`), and `test_offline_postgresql_migration_sql_contains_rls_and_fks` verified PostgreSQL `ENABLE` + `FORCE ROW LEVEL SECURITY` DDL across all 30 tenant tables.
- Live PostgreSQL `test_live_postgresql_rls_non_superuser_isolation` **NOT RUN — ENVIRONMENT UNAVAILABLE** (`TEST_DATABASE_URL` unset; `psql`/`docker` unavailable locally). *(Previous Run `#4` `48321437801` at `6f2c350` / `7eef914` **VERIFIED IN CI**, NOT covering uncommitted Prompt 12.2–12.5 edits.)*

---

## 10. Backup & Restore Review
| Scope | Status | Basis |
|---|---|---|
| Local SQLite consistent snapshot + FS append-only restore | **VERIFIED LOCALLY** | `scripts/verify_local_backup_restore.py` (`2898.61 ms`, `objects=2`) & pytest (`atomic` rollback, manifest schema, traversal guard, overwrite refusal) |
| Encrypted OpenSSL (`AES-256-CBC + PBKDF2 200k`, `env:` passphrase) | **VERIFIED LOCALLY** | `scripts/backup_recovery.py` |
| PostgreSQL `pg_dump` / `pg_restore` (`PGPASSWORD` env-only) | **NOT RUN — ENVIRONMENT UNAVAILABLE** | `pg_dump`/`psql` absent locally; Bash syntax verified (`BASH_SYNTAX_EXIT=0`) |
| `age` offline public-key encryption & `rclone` R2/B2 remote recovery | **NOT RUN — ENVIRONMENT UNAVAILABLE** | `age`/`rclone` & cloud buckets unprovisioned; Bash safety & `ARCHIVE_COUNT > 1` check verified |

---

## 11. Auth, Storage & Secrets Review (**VERIFIED LOCALLY (Unit/Static)**; **LIVE OIDC/S3 NOT RUN — ENVIRONMENT UNAVAILABLE**)
- OIDC JWKS checks (`exp`, `nbf`, `sub`, `iss`, `aud`, `email_verified`, `nonce`, canonical `issuer|subject` mapping, PKCE SPA mode) verified in `test_staging_readiness.py` & `oidc.test.ts`; live Auth0 login unprovisioned.
- `/metrics` fail-closed authorization, `X-Content-Type-Options`/`X-Frame-Options`/`CSP`, `validate_public_github_url` SSRF & DNS-rebinding protections, `S3ObjectStorage` URL-decoded key segment checks (`%2e%2e` rejected), private-only presigned URLs (`1..300s`), `S3_KMS_KEY_ID=""` AES-256 fallback, and CORS allowlist verified in unit tests.
- Regex secret scan: **`SECRET_SCAN_HITS= []`**. Note: `gitleaks` and `trufflehog` are **`UNAVAILABLE`** locally.

---

## 12. Generated Artifact Cleanup
Removed locally generated/reproducible workspace artifacts: `.e2e_tmp/`, `local_storage/`, `inherit_dev.db`, `frontend/test-results/`, and tracked cache `frontend/tsconfig.tsbuildinfo` (plus updated [`.gitignore`](file:///D:/Projects/INHERIT/.gitignore) and [`frontend/tsconfig.json`](file:///D:/Projects/INHERIT/frontend/tsconfig.json) so future builds write buildinfo inside `node_modules/.tmp/`). Did NOT touch user data or run `git clean`.

---

## 13. Full Test Results (Post-Final-Edit Executed Cleanly)
| Suite / Check | Result | Counts / Output Details |
|---|---|---|
| Backend & Infra Pytest (`backend/tests`) | **VERIFIED LOCALLY** | **`53 passed, 0 failed, 1 skipped`** (`65.01s`; skipped: `test_live_postgresql_rls_non_superuser_isolation`, `TEST_DATABASE_URL` unset) |
| Encrypted Backup & Restore Simulation | **VERIFIED LOCALLY** | **PASSED** (`exit 0`, `objects=2`, `2898.61 ms`, SHA-256 parity + `403` quarantine check) |
| Phase 0 Deterministic Spike (`scripts/phase0_spike.py`) | **VERIFIED LOCALLY** | **PASSED** (`exit 0`) |
| Alembic Migration Round-Trip (`0001..0005` SQLite) | **VERIFIED LOCALLY** | **PASSED** (`ALEMBIC_EXITS=0,0,0`) |
| Frontend Unit Tests (`npm test`, Vitest) | **VERIFIED LOCALLY** | **`7 passed`** (`2` test files, `5.22s`) |
| Frontend TypeScript + Build (`npm run build`) | **VERIFIED LOCALLY** | **PASSED** (`tsc -b && vite build`, `6.69s`; `360.21 kB` JS, `15.95 kB` CSS) |
| Playwright Browser E2E (`npx playwright test --reporter=list`) | **VERIFIED LOCALLY** | **`11 passed`** (`48.5s`) |
| Static Checks (`git diff --check`, YAML, Bash `bash -n`, `pip check`, regex secret scan) | **VERIFIED LOCALLY** | **PASSED** (`diffcheck=0`, `YAML_VALIDATION_OK`, `BASH_SYNTAX_EXIT=0`, `No broken requirements found.`, `SECRET_SCAN_HITS= []`) |
| `ruff` / `mypy` / `gitleaks` / `trufflehog` | **NOT RUN — ENVIRONMENT UNAVAILABLE** | Tools not installed locally |
| Docker / ClamAV / PG 16 / `pg_dump` / `age` / `rclone` live tests | **NOT RUN — ENVIRONMENT UNAVAILABLE** | Tools & external staging infrastructure unavailable locally |

---

## 14. Performance & Resource Review
- Prompt 12.4 local SQLite benchmark (`scripts/benchmark_local.py`) showed `overview=7.0`, `list_tasks_25=3.0`, `knowledge_search=9.0`, `knowledge_extract_mock=9.0`, `assistant_ask_mock=15.0`, `handover_create=15.0`, `document_download=4.0` avg SQL queries (`5.55–31.87 ms` medians). Prompt 12.5's outer join onto `DocumentVersion` + conditional blocked-fact lookup stays within the same single SQL `sources` query (`0` N+1 regressions introduced).
- Bounded settings align consistently with **Architecture C on Hetzner `CX23`** (`~₹729–₹983/mo`), keeping **`CX33` (`8 GB`, `~₹1,095/mo`)** as the documented immediate fallback. Local Windows tests **do not** certify `CX23` memory capacity on Linux.

---

## 15. Release-Candidate Gate Matrix (`G1–G15`)
| Gate | Requirement | Status | Evidence / Artifact | Remaining Limitation & Required Next Action |
|---|---|---|---|---|
| **G1** | Full local regression suite | **PASS** | `pytest`: `53 passed, 1 skipped` (`65.01s`); Phase 0 `PASSED` (**VERIFIED LOCALLY**) | None locally (`PG RLS` covered in G7/G13) |
| **G2** | Frontend build & TS validation | **PASS** | `npm test` `7 passed`; `tsc -b && vite build` `6.69s` (**VERIFIED LOCALLY**) | None |
| **G3** | Playwright end-to-end tests | **PASS** | `npx playwright test --reporter=list`: `11 passed` (`48.5s`) (**VERIFIED LOCALLY**) | Dev-JWT test harness locally; OIDC covered in G9 |
| **G4** | Worker savepoint & retry correctness | **PASS** | `test_worker_savepoint_retries_stale_auth_cancel_and_concurrency`, `worker/runner.py` (**VERIFIED LOCALLY**) | Multi-process PG `SKIP LOCKED` awaits CI / live PG |
| **G5** | ClamAV fail-closed & update recovery | **CONDITIONAL** | Scanner concurrency/timeout/fail-closed unit tests + `staging_clamav_update.sh` Bash syntax pass (**VERIFIED LOCALLY**) | Live container execution **NOT RUN — ENVIRONMENT UNAVAILABLE** -> run `target_host_clamav_benchmark.sh` on target VM (G14) |
| **G6** | Malware-aware knowledge retrieval | **PASS** | `test_quarantined_documents_excluded_from_search_and_assistant` + `test_retrieval_blocks_deleted_superseded_tampered_and_fact_provenance` (**VERIFIED LOCALLY**) | Live PG query verification in CI (G13) |
| **G7** | Tenant isolation and RLS | **CONDITIONAL** | SQLite isolation + offline PG DDL RLS test pass (**VERIFIED LOCALLY**); prior `7eef914` **VERIFIED IN CI** | Uncommitted diffs untested on PG 16 -> **NOT RUN — ENVIRONMENT UNAVAILABLE** locally; execute in CI (G13) & Supavisor `5432` |
| **G8** | Backup and restore integrity | **CONDITIONAL** | `verify_local_backup_restore.py` (`2898.61 ms`) + `backup_recovery.py` tests (**VERIFIED LOCALLY**) | `pg_dump`/`age`/`rclone` **NOT RUN — ENVIRONMENT UNAVAILABLE** -> run staging drill on target endpoints |
| **G9** | Authentication & OIDC security | **CONDITIONAL** | `oidc.test.ts` + `test_oidc_issuer_subject_mapping_email_changes_and_jwks_verification` (**VERIFIED LOCALLY**) | Live IdP PKCE round-trip awaits provisioned Auth0/Cognito tenant |
| **G10** | Storage & secret hygiene | **PASS** | `S3ObjectStorage` tests + `SECRET_SCAN_HITS= []` (**VERIFIED LOCALLY**) | Run dedicated secret scanner in CI if desired (`gitleaks`/`trufflehog` absent locally) |
| **G11** | Docker & deployment configuration | **CONDITIONAL** | `yaml.safe_load` (`YAML_VALIDATION_OK`), Compose/Caddy/ClamAV config tests (**VERIFIED LOCALLY**) | `docker compose config`/boot **NOT RUN — ENVIRONMENT UNAVAILABLE** -> validate on CI/Linux target |
| **G12** | Documentation & repository hygiene | **PASS** | `git diff --check=0`, generated files cleaned, `POST_PROMPT_12_5` consistent (**VERIFIED LOCALLY**) | None |
| **G13** | CI verification of current code | **NOT RUN** | Baseline commit `7eef914` passed earlier CI; current working tree uncommitted | User must approve commit & push to trigger GitHub Actions |
| **G14** | Target-host infrastructure validation | **NOT RUN — ENVIRONMENT UNAVAILABLE** | [`scripts/target_host_clamav_benchmark.sh`](file:///D:/Projects/INHERIT/scripts/target_host_clamav_benchmark.sh) ready | Provision `CX23` (or `CX33` fallback) cleanly & execute benchmark before admitting testers |
| **G15** | External AI DPA / commercial terms | **BLOCKED — EXTERNAL APPROVAL REQUIRED** | `AI_PROVIDER_MODE=mock` enforced as safe staging default | Obtain verified commercial API terms / DPA before enabling live LLM |

---

## 16. Remaining External Validation
1. GitHub Actions CI run on the committed Prompt 12.5 codebase (including `INHERIT_REQUIRE_PG_RLS=1` live PostgreSQL 16 + `NOBYPASSRLS` + `test_infrastructure_remediation.py`).
2. Linux host Docker benchmark (`target_host_clamav_benchmark.sh`) measuring cold boot RSS, `03:15 IST` `staging_clamav_update.sh` cycle, `2x 10 MiB` concurrent scans, `<= 3,150 MiB` physical RAM budget, and zero kernel OOM kills (escalating to `CX33` if exceeded).
3. Real Supabase Supavisor Session Mode (`5432`) + `pg_dump` + `age -R` + append-only `rclone` B2/R2 restore drill.
4. Live Auth0/Cognito PKCE OIDC sign-in & AI provider commercial/DPA clearance.

---

## 17. Exact Next Steps for Release
1. Review the local diff and approve committing + pushing to `origin/master` to execute GitHub Actions CI (closes **G7** & **G13**).
2. Following green CI, follow [`FINAL_PRE_STAGING_RUNBOOK_PROMPT_12_4.md`](file:///D:/Projects/INHERIT/docs/deployment/FINAL_PRE_STAGING_RUNBOOK_PROMPT_12_4.md) to validate target-host runtime behavior (**G5**, **G8**, **G9**, **G11**, **G14**) with `AI_PROVIDER_MODE=mock` until **G15** is signed off.

---

## 18. Authorization Confirmation
No Git commit, Git push, branch change, deployment, cloud account creation, server provisioning, or expenditure was performed during this engineering review.
