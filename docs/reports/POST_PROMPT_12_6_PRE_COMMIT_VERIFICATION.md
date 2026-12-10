# INHERIT — Post-Prompt 12.6 Pre-Commit Release Diff Verification Report

**Date:** 2026-12-10  
**Repository:** `D:\Projects\INHERIT`  
**Branch:** `master`  
**Committed Baseline (`HEAD` == `origin/master`):** `7eef914fcd20d84c10daab3410b4b807a15e2f75`  

---

## Final Verdict

### **`READY TO COMMIT`**

Every pre-commit check requested across Worker concurrency/savepoints/leases, ClamAV controlled-lifecycle signal/recovery handling, encrypted backup/restore atomic staging & path safety, and CI PostgreSQL RLS enforcement (`INHERIT_REQUIRE_PG_RLS=1`) passed local verification cleanly after final fixes. No commits, pushes, deployments, provisioning, or expenditure occurred.

---

## 1. Findings & Severity (Prompt 12.6 Deep Verification)

1. **[MEDIUM] `scripts/staging_backup.sh` Published Manifest Before Object Replication (`lines 76–91`) — FIXED:**
   - `rclone copyto "${MANIFEST}"` originally ran in Step 3 *before* Step 4 (`rclone copy` object replication), meaning an interrupted/failed object replication left an incomplete remote manifest published. Also lacked `ENC_BYTES > 0` check and `BACKUP_REMOTE_DB == BACKUP_REMOTE_OBJS` normalization check.
   - **Exact Fix:** Normalized trailing slashes (`LIVE_OBJS_NORM`, `BACKUP_OBJS_NORM`, `BACKUP_DB_NORM`), enforced mutual isolation across all three paths, enforced `RAW_BYTES > 0` & `ENC_BYTES > 0`, and moved manifest upload strictly AFTER both `rclone copyto "${ENC_DUMP}"` and `rclone copy "${LIVE_OBJS_NORM}/" "${BACKUP_OBJS_NORM}/" --ignore-existing` succeed.
2. **[MEDIUM] `scripts/backup_recovery.py` Target Isolation, Storage Overwrite & Empty Retention Guards — FIXED:**
   - `create_encrypted_backup_bundle` did not reject `live_db` inside `backup_root` or overlapping `live_storage` / `backup_root`; `restore_from_backup_bundle` enforced `overwrite=True` for `target_db` only (allowing silent overwrite of existing files in `target_storage`); `apply_db_backup_retention` counted 0-byte `.enc` files when enforcing `keep_latest`.
   - **Exact Fix:** Added directory isolation assertions in `create_encrypted_backup_bundle`, `db_artifact` path traversal validation + `dst_obj.exists() and not overwrite` `FileExistsError` guard in `restore_from_backup_bundle`, and `p.stat().st_size > 0` filtering in `apply_db_backup_retention`.
3. **[MEDIUM] `scripts/staging_clamav_update.sh` Mid-`freshclam` Signal Propagation — FIXED:**
   - Foreground `timeout ... docker compose ... freshclam` delayed Bash `INT`/`TERM` traps until `freshclam` exited; separated `INT` (`130`) / `TERM` (`143`), ran `timeout` with tracked `${CHILD_PID}` + `wait`, and terminated `${CHILD_PID}` cleanly on `SIGINT`/`SIGTERM` so `cleanup_on_exit` immediately restores a previously running scanner (`up -d clamav` + `wait_for_clamav_healthy`) while preserving non-zero signal exit status.
4. **[VERIFIED SAFE — NO DEFECT] Worker Atomic Claim, Lease Rollback, & Concurrent Execution (`worker/runner.py`):**
   - `process_single_job` runs the conditional atomic claim (`UPDATE background_jobs SET status='running', attempt_count=attempt_count+1 WHERE status IN ('queued','retry_scheduled') AND attempt_count < max_attempts`) inside the single outer `tenant_transaction(session_factory, organization_id)`, so mid-job crashes or abrupt process death before commit automatically roll back `'running'` without stranding permanent locks, while `.with_for_update(skip_locked=True)` guards PostgreSQL candidate polling and terminal states (`succeeded`, `cancelled`, `failed`, `running`) are skipped cleanly.
   - Proven empirically via a new two-thread `ThreadPoolExecutor(max_workers=2)` race test (`threading.Barrier(2)`): `scan_calls == 1`, `attempt_count == 1`, `status == "succeeded"`.

---

## 2. Prompt 12.6 Verification Checklist Summary

| Domain | Checked Guarantee | Status & Evidence |
|---|---|---|
| **Worker** | Concurrent claims cannot double-execute same job | **PASS (`VERIFIED LOCALLY`)** — `test_concurrent_workers_cannot_double_execute_and_clamav_update_signals` (`scan_calls == 1`, `attempt_count == 1`) |
| **Worker** | Atomic claim, savepoint rollback & failure metadata | **PASS (`VERIFIED LOCALLY`)** — `test_upload_thread_offload_crash_rollback_duplicate_job_and_savepoints` + `test_worker_savepoint_retries_stale_auth_cancel_and_concurrency` |
| **Worker** | Restart does not replay terminal jobs; tenant context applied | **PASS (`VERIFIED LOCALLY`)** — `status in {"succeeded","cancelled","failed","running"}` guard + unconditional `set_tenant_context` |
| **ClamAV** | Original stopped state preserved; no blind start | **PASS (`VERIFIED LOCALLY`)** — Git Bash mock `docker` test `(a)` (`WAS_RUNNING=false` -> 0 `up -d clamav` calls) |
| **ClamAV** | `INT`/`TERM` trap, timeout, recovery healthcheck & non-zero exit | **PASS (`VERIFIED LOCALLY`)** — Git Bash mock `docker` tests `(b)–(e)`: `exit 2`, timeout `exit 124`, unhealthy recovery `exit 1`, POSIX `SIGTERM` mid-`freshclam` -> `clamav_attempting_recovery_start` |
| **ClamAV** | Unavailable scanner always fails closed | **PASS (`VERIFIED LOCALLY`)** — `ClamAVMalwareScanner` semaphore/timeout/malware tests (`uploads.py`, `test_staging_readiness.py`) |
| **Backups** | Staging `.tmp` files atomic; failed replication never publishes manifest | **PASS (`VERIFIED LOCALLY`)** — `create_encrypted_backup_bundle` atomic `.replace()`, `staging_backup.sh` manifest-last order |
| **Backups** | Restore path containment, overwrite=True gate, live/backup isolation, non-empty retention | **PASS (`VERIFIED LOCALLY`)** — `test_encrypted_backup_append_only_replication_and_restore_scenarios` (extended assertions pass) |

---

## 3. CI PostgreSQL RLS Enforcement Evidence ([`.github/workflows/ci.yml`](file:///D:/Projects/INHERIT/.github/workflows/ci.yml))

Direct inspection of `backend-and-rls` confirms:
1. **`INHERIT_REQUIRE_PG_RLS: "1"`** is explicitly configured in job env (`ci.yml:31`).
2. **Missing/invalid `TEST_DATABASE_URL` fails closed:** `resolve_postgresql_test_url()` (`backend/app/db/session.py:39`) raises `ValueError` -> `pytest.fail(...)` inside `test_live_postgresql_rls_non_superuser_isolation` (`backend/tests/test_postgresql_rls.py:139-141`), regression-tested by `test_require_pg_rls_rejects_missing_or_sqlite_url`.
3. **PostgreSQL 16 service health check:** `postgres:16` service enforces `--health-cmd "pg_isready -U postgres -d inherit_test" --health-interval 10s --health-timeout 5s --health-retries 5` (`ci.yml:20-24`).
4. **Migrations run before live RLS tests:** `python -m alembic upgrade head` (`ci.yml:45`) & `alembic current` run prior to `pytest` (`ci.yml:58`).
5. **Restricted `NOBYPASSRLS` role:** `test_live_postgresql_rls_non_superuser_isolation` (`backend/tests/test_postgresql_rls.py:233-250`) creates `inherit_app_rls_test` with `NOSUPERUSER NOBYPASSRLS` and asserts `rolsuper is False` and `rolbypassrls is False`.

---

## 4. Final Post-Edit Verification Ledger

- **Backend pytest (`backend/tests`):** **`54 passed, 0 failed, 1 skipped`** (`73.85s`; skipped: `test_live_postgresql_rls_non_superuser_isolation`, `TEST_DATABASE_URL` unset locally)
- **Encrypted local backup/restore (`scripts/verify_local_backup_restore.py`):** **PASSED** (`exit 0`, `objects=2`, `3565.11 ms`)
- **Phase 0 spike (`scripts/phase0_spike.py`):** **PASSED** (`exit 0`)
- **Alembic SQLite round-trip (`0001..0005`):** **PASSED** (`ALEMBIC_EXITS=0,0,0`)
- **Frontend (`npm test`, `npm run build`, Playwright E2E):** **`7 passed`** (`6.13s`), Vite build **PASSED** (`5.94s`), **`11 passed`** Playwright (`48.8s`)
- **Static hygiene (`git diff --check`, YAML, `bash -n`, `pip check`, regex secret scan):** **PASSED** (`diffcheck=0`, `YAML_VALIDATION_OK`, `BASH_SYNTAX_EXIT=0`, `No broken requirements found.`, `SECRET_SCAN_HITS= []`)

---

## 5. Remaining External Validation (After Commit & Push / Provisioning)
1. Live GitHub Actions CI run (`backend-and-rls`, `frontend`, `playwright-e2e`) on the committed release-candidate SHA (`INHERIT_REQUIRE_PG_RLS=1`).
2. Linux host Docker benchmark ([`scripts/target_host_clamav_benchmark.sh`](file:///D:/Projects/INHERIT/scripts/target_host_clamav_benchmark.sh)) on `CX23` (or `CX33` fallback if physical RAM > `3,150 MiB`).
3. Live Supabase Supavisor Session Mode (`5432`) + `pg_dump` + `age -R` + `rclone` B2/R2 drill, live OIDC PKCE sign-in, and AI provider commercial/DPA sign-off.

---

## 6. Final Git Status
- **Branch / HEAD / Origin:** `master` @ `7eef914fcd20d84c10daab3410b4b807a15e2f75` (unchanged, uncommitted)
- **Modified/Deleted Tracked Files (`17`):** `.env.example`, `.gitignore`, `backend/app/ai/retrieval/keyword_search.py`, `backend/app/api/v1/workspace_routes.py`, `backend/app/core/config.py`, `backend/app/db/session.py`, `backend/app/integrations/storage.py`, `backend/app/security/rbac.py`, `backend/app/security/uploads.py`, `backend/app/services/document_service.py`, `backend/app/services/knowledge_service.py`, `docker-compose.yml`, `docs/deployment/HOSTING_PROVIDER_COMPARISON.md`, `frontend/tsconfig.json`, `D frontend/tsconfig.tsbuildinfo`, `scripts/verify_local_backup_restore.py`, `worker/runner.py`.
- **Untracked Files:** [`backend/tests/test_infrastructure_remediation.py`](file:///D:/Projects/INHERIT/backend/tests/test_infrastructure_remediation.py), [`docker-compose.staging.yml`](file:///D:/Projects/INHERIT/docker-compose.staging.yml), `infra/`, [`scripts/backup_recovery.py`](file:///D:/Projects/INHERIT/scripts/backup_recovery.py), [`scripts/staging_backup.sh`](file:///D:/Projects/INHERIT/scripts/staging_backup.sh), [`scripts/staging_clamav_update.sh`](file:///D:/Projects/INHERIT/scripts/staging_clamav_update.sh), [`scripts/target_host_clamav_benchmark.sh`](file:///D:/Projects/INHERIT/scripts/target_host_clamav_benchmark.sh), Prompt 12–12.6 docs in `docs/deployment/` & `docs/reports/`.
- **Cleanliness:** Generated `.e2e_tmp/`, `local_storage/`, `inherit_dev.db`, `frontend/test-results/`, and `frontend/tsconfig.tsbuildinfo` removed. Zero secrets present.
