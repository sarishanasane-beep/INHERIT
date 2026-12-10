# INHERIT — Post-Prompt 12.2 Final Infrastructure Audit & Staging Decision

> [!NOTE]
> **Superseded by Prompt 12.4 Final Audit (2026-12-10):** See [POST_PROMPT_12_4_FINAL_ENGINEERING_AND_ARCHITECTURE_AUDIT.md](file:///D:/Projects/INHERIT/docs/reports/POST_PROMPT_12_4_FINAL_ENGINEERING_AND_ARCHITECTURE_AUDIT.md) for the final Prompt 12.4 architecture (`Architecture C` Controlled-Lifecycle ClamAV, `2048m` limit, `CLAMAV_NO_FRESHCLAMD=true`, SQL query reductions, quarantine search isolation, and updated test evidence). Historical Prompt 12.2 evidence preserved below.

**Date:** 2026-12-10  
**Repository:** `D:\Projects\INHERIT` (`master` == `origin/master` @ `7eef914fcd20d84c10daab3410b4b807a15e2f75`)  
**Monthly Staging Budget Target:** `₹0 – ₹1,000 INR / month`

---

## 1. Final Verdict

### **CONDITIONALLY APPROVED — TARGET-HOST VALIDATION REQUIRED**

INHERIT's infrastructure configurations, Compose hardening, ClamAV bounds, Supavisor connection pooling, and encrypted backup/restore scripts have been remediated and verified locally. However, because `docker`, `clamd`, `age`, `rclone`, and a live `PostgreSQL 16` / `Supabase` instance are unavailable on this local Windows workstation (`TEST_DATABASE_URL` unset), **target-host execution remains required before opening staging to test users.**

---

## 2. Section 12 Acceptance Gate Summary

| Gate | Status | Basis |
|---|---|---|
| **Gate 1 — Security** | **PASS (Local / CI Run #4) / CONDITIONAL (Live Staging IdP/S3)** | `FORCE ROW LEVEL SECURITY` + `NOBYPASSRLS` verified in CI Run #4 (`48321437801`); fail-closed uploads, `cap_drop ALL`, `read_only`, `no-new-privileges`, `127.0.0.1` binding, `METRICS_AUTH_TOKEN`, OIDC PKCE tests pass locally. Live Auth0 JWKS & R2 signed URL checks pending provisioning. |
| **Gate 2 — Resource Feasibility** | **CONDITIONAL — TARGET-HOST BENCHMARK REQUIRED** | App semaphore (`max_concurrent_scans=2`), bounded chunk streaming (`read_upload_bounded`), [clamd.conf](file:///D:/Projects/INHERIT/infra/clamav/clamd.conf) (`ConcurrentDatabaseReload no`, `MaxThreads 2`, `MaxQueue 8`, `FD bound=44`), `uvicorn --workers 1`, and container `mem_limit` caps (`2100m + 450m + 380m = 2,930 MiB`) are checked in and tested statically/unit-wise. Live `clamd` + `freshclam` RSS telemetry on `CX23` `4 GB` must verify `host_used <= 3,200 MiB` with `0` OOMs (or resize to `CX33` `8 GB`). |
| **Gate 3 — Database** | **CONDITIONAL — LIVE SUPAVISOR CHECK REQUIRED** | Fixed Supavisor `15`-slot pool overflow (`backend 3+2=5` + `worker 1+1=2` + reserve = `10 <= 15`), eliminated `2` redundant `set_config` round-trips per project tx, made `WORKER_POLL_INTERVAL_SECONDS=10.0` configurable. Alembic `0001..0005` SQLite round-trip passed (`0` failures); live Supabase `5432` Session Mode test pending provisioning. |
| **Gate 4 — Recovery** | **PASS (Local Disposable Suite) / CONDITIONAL (Live PG+R2 Drill)** | Implemented [backup_recovery.py](file:///D:/Projects/INHERIT/scripts/backup_recovery.py), [staging_backup.sh](file:///D:/Projects/INHERIT/scripts/staging_backup.sh), and updated [verify_local_backup_restore.py](file:///D:/Projects/INHERIT/scripts/verify_local_backup_restore.py). Tested OpenSSL AES-256-CBC PBKDF2 backups, SHA-256 manifests, append-only replication (`--ignore-existing`, never `--delete`), wrong-passphrase rejection, DB-only, object-only, full restore (`duration=3,054.18 ms`), corrupted/missing detection, interrupted resume, org isolation, and infected-doc `403` lock. Live `pg_dump`/`age`/`rclone` on cloud target pending provisioning. |
| **Gate 5 — Cost** | **PASS (Calculated from Official Specs + Est. Tax/Forex)** | Corrected Prompt 12.1 IPv4 double-count: **Recommended `CX23` (`4 GB` + IPv4 `€5.99/mo`) + Free DB/R2/Pages/Auth0 = `~₹729/mo` (`~₹8,748/yr`)** inside `₹1,000/mo`. **`CX33` (`8 GB` + IPv4 `€8.99/mo`) fallback = `~₹1,095/mo` (`~₹13,140/yr`)**. Best `₹0` (Oracle Free ARM, unguaranteed capacity); Worst `₹3,600–₹7,500+/mo` (India VM + Supabase Pro + Commercial AI). |
| **Gate 6 — Operations** | **CONDITIONAL — LIVE DEPLOY & SMOKE REQUIRED** | Complete checked-in [docker-compose.staging.yml](file:///D:/Projects/INHERIT/docker-compose.staging.yml), [Caddyfile.staging](file:///D:/Projects/INHERIT/infra/caddy/Caddyfile.staging), [staging_backup.sh](file:///D:/Projects/INHERIT/scripts/staging_backup.sh), and [FINAL_STAGING_RUNBOOK_PROMPT_12_2.md](file:///D:/Projects/INHERIT/docs/deployment/FINAL_STAGING_RUNBOOK_PROMPT_12_2.md) with accurate env names (`INHERIT_ENV`, `AUTH_PROVIDER_MODE=oidc_jwks`, etc.), alert thresholds, recovery, and teardown. |

---

## 3. Concrete Post-Edit Test & Validation Evidence

| Verification Command | Result | Scope / Caveat |
|---|---|---|
| `.\.venv\Scripts\python.exe scripts/verify_local_backup_restore.py` | **PASSED (`exit 0`, `3,054.18 ms`)** | Disposable SQLite + local storage + OpenSSL encrypted archive + append-only replication + API download SHA-256 + quarantine `403` lock |
| `.\.venv\Scripts\python.exe -m pytest -v -rs backend/tests` | **49 passed, 1 skipped** (`53.46s`) | Skipped ONLY `test_live_postgresql_rls_non_superuser_isolation` (`TEST_DATABASE_URL` not set locally) |
| `.\.venv\Scripts\python.exe scripts/phase0_spike.py` | **PASSED (`exit 0`)** | Deterministic span & handover validation |
| `alembic upgrade head -> downgrade base -> upgrade head` (temp SQLite) | **PASSED (`exit 0`)** | All migrations `20261209_0001` through `20261209_0005` round-trip |
| YAML validation (`docker-compose.yml`, `docker-compose.staging.yml`, workflows) | **`YAML_VALIDATION_OK`** | PyYAML `safe_load` |
| `bash -n scripts/staging_backup.sh` & Secret Regex Scan | **`BASH_SYNTAX_OK`, `SECRET_SCAN_HITS= []`** | Zero leaked AWS/OpenAI/GitHub/private-key patterns |
| `.\.venv\Scripts\python.exe -m pip check` | **PASSED (`No broken requirements found.`)** | `.venv` integrity |
| `.\.venv\Scripts\python.exe scripts/benchmark_local.py` | **PASSED (`exit 0`)** | Local median latencies (`7.73–51.68 ms`) and SQL counts (`0.0–17.0` queries/request); EU↔Mumbai RTT impact remains calculated estimate (`N * ~150 ms`) |
| `npm test` (inside `frontend/`) | **2 files, 7 tests PASSED** (`4.67s`) | Vitest UI + OIDC PKCE tests |
| `npm run build` (inside `frontend/`) | **PASSED (`4.50s`)** | `tsc -b` + Vite (`dist/assets/index-B3nvAc5I.js` = `360,212 B`, `98.34 kB gzip`) |
| `npx playwright test --reporter=list` (inside `frontend/`) | **11 passed (`49.1s`)** | Full browser E2E Journeys A–F + authorization isolation |

---

## 4. Consolidated Prompt 12.2 Documentation Set

- [INFRASTRUCTURE_REMEDIATION_PROMPT_12_2.md](file:///D:/Projects/INHERIT/docs/deployment/INFRASTRUCTURE_REMEDIATION_PROMPT_12_2.md)
- [CLAMAV_RESOURCE_OPTIMIZATION_PROMPT_12_2.md](file:///D:/Projects/INHERIT/docs/deployment/CLAMAV_RESOURCE_OPTIMIZATION_PROMPT_12_2.md)
- [DATABASE_CONNECTION_AND_RLS_READINESS_PROMPT_12_2.md](file:///D:/Projects/INHERIT/docs/deployment/DATABASE_CONNECTION_AND_RLS_READINESS_PROMPT_12_2.md)
- [OBJECT_STORAGE_BACKUP_AND_RESTORE_PROMPT_12_2.md](file:///D:/Projects/INHERIT/docs/deployment/OBJECT_STORAGE_BACKUP_AND_RESTORE_PROMPT_12_2.md)
- [FINAL_STAGING_ARCHITECTURE_PROMPT_12_2.md](file:///D:/Projects/INHERIT/docs/deployment/FINAL_STAGING_ARCHITECTURE_PROMPT_12_2.md)
- [FINAL_STAGING_RUNBOOK_PROMPT_12_2.md](file:///D:/Projects/INHERIT/docs/deployment/FINAL_STAGING_RUNBOOK_PROMPT_12_2.md)
- This audit report: [POST_PROMPT_12_2_FINAL_INFRASTRUCTURE_AUDIT.md](file:///D:/Projects/INHERIT/docs/reports/POST_PROMPT_12_2_FINAL_INFRASTRUCTURE_AUDIT.md)

---

## 5. External Actions Confirmation

- **No accounts created.**
- **No resources provisioned.**
- **No money spent.**
- **No staging deployment.**
- **No external data uploaded.**
- **No Git commit.**
- **No Git push.**
