# INHERIT — Post-Prompt 12.3 Critical Infrastructure Configuration Audit

> [!NOTE]
> **Superseded by Prompt 12.4 Final Audit (2026-12-10):** See [POST_PROMPT_12_4_FINAL_ENGINEERING_AND_ARCHITECTURE_AUDIT.md](file:///D:/Projects/INHERIT/docs/reports/POST_PROMPT_12_4_FINAL_ENGINEERING_AND_ARCHITECTURE_AUDIT.md) for the final Prompt 12.4 resolution replacing the `2500m` concurrent-reload memory model with **Architecture C (Controlled-Lifecycle ClamAV, `2048m`, `CLAMAV_NO_FRESHCLAMD=true`, `03:15 IST` update window)** so `CX23` (`4 GB`) fits with `CX33` (`8 GB`) fallback, plus SQL round-trip reductions, quarantine retrieval isolation, and worker `SAVEPOINT` fixes. Historical Prompt 12.3 findings preserved below.

**Date:** 2026-12-10  
**Repository:** `D:\Projects\INHERIT` (`master` == `origin/master` @ `7eef914fcd20d84c10daab3410b4b807a15e2f75`)  
**Authorization Status:** Zero cloud accounts created, zero resources provisioned, zero spending, zero deployment, zero commits, zero pushes.

---

## Final Verdict

**`CONDITIONALLY APPROVED — CONFIGURATION OR RUNTIME TESTS REMAIN.`**

All code, Compose, ClamAV, database context, and local backup/restore defects identified during the independent Prompt 12.3 audit have been remediated and verified locally. Deployment remains blocked pending external target-host runtime verification (`Docker`/`clamd` RSS, live Supabase Supavisor Session Mode RLS, and live `age`/`pg_dump`/`rclone` recovery).

---

## 1. ClamAV Memory-Limit Discrepancy & Resolution

- **Observed Configuration vs Prompt Statement:** Inspection of [docker-compose.staging.yml](file:///D:/Projects/INHERIT/docker-compose.staging.yml) confirmed earlier limits were **`clamav: 2100m`, `backend: 450m`, `worker: 380m`** (`2,930 MiB` total — the Prompt 12.3 description had those three values shifted across services).
- **Real Risk Found in `2100m` ClamAV Limit:** Although `infra/clamav/clamd.conf` disables double-engine reloads (`ConcurrentDatabaseReload no`), `infra/clamav/freshclam.conf` retains `TestDatabases yes` (required to avoid loading unverified signature databases). Inside `clamav/clamav:1.4`, `freshclam` unpacks and runs an in-memory database test load alongside active `clamd` (`~1.2–1.5 GiB`) while container cgroups v2 charge file page cache against `memory.max`. Peak container usage can reach **`~2.2–2.7 GiB`**, risking a `SIGKILL` (`137`) cgroup OOM under a hard `2100m` cap.
- **Configuration Correction Applied:** Updated [docker-compose.staging.yml](file:///D:/Projects/INHERIT/docker-compose.staging.yml) to parameterized defaults **`clamav: ${CLAMAV_MEM_LIMIT:-2500m}`** (`mem_reservation: 1500m`), right-sized **`backend: ${BACKEND_MEM_LIMIT:-384m}`**, and **`worker: ${WORKER_MEM_LIMIT:-320m}`** (with explicit `stop_grace_period` on all three services and `--timeout-graceful-shutdown 15` on `uvicorn`). Signature databases and malware protections were **not** reduced or disabled.

---

## 2. Actual ClamAV Runtime Evidence & Explicit Environment Limitation

- **Host Tool Check (`Get-Command`, `Test-Path C:\Program Files\Docker\Docker\resources\bin\docker.exe`):** `docker`, `docker-compose`, `clamd`, `clamscan`, `psql`, `pg_dump`, `age`, and `rclone` are **NOT installed** on this Windows workstation (`NoDockerDesktop`).
- **Explicit Statement:** **Runtime verification of `clamav/clamav:1.4` cold start, peak RSS, signature loading, live `PING`/`PONG`, live container EICAR scanning, `freshclam` reload RSS, and cgroup OOM behavior remains OUTSTANDING and unverified.**

---

## 3. Scanner Implementation Audit & Fixes

Direct code audit of [uploads.py](file:///D:/Projects/INHERIT/backend/app/security/uploads.py), [workspace_routes.py](file:///D:/Projects/INHERIT/backend/app/api/v1/workspace_routes.py), and [document_service.py](file:///D:/Projects/INHERIT/backend/app/services/document_service.py) caught **two real bugs**:
1. **Per-Request Private Semaphore Bug:** `build_malware_scanner(settings)` created a new `ClamAVMalwareScanner` with its own unshared `BoundedSemaphore` on every HTTP call, preventing concurrency limiting across simultaneous requests. **Fixed:** Added process-wide thread-safe semaphore registry `get_shared_scan_semaphore(host, port, max_concurrent_scans)`.
2. **Async Event-Loop Blocking:** `async def upload_document(...)` ran synchronous `threading.BoundedSemaphore.acquire()` + blocking `socket.recv()` directly on the asyncio event loop (`--workers 1`), freezing health/ready checks and concurrent uploads. **Fixed:** `upload_document` now streams chunks via `read_upload_bounded`, pre-validates extension/MIME/magic bytes (`run_scanner=False`), closes `UploadFile` in `finally:`, offloads `run_malware_scan` cleanly via `anyio.to_thread.run_sync(...)`, and passes `pre_scanned_result` + strict `pre_scanned_checksum` verification (`ConflictError` on mismatch) into `upload_project_document`.
3. **Total Wall-Clock Scan Deadline & Fail-Closed Guarantees:** Added overall `deadline = time.monotonic() + self._timeout_seconds` across chunked sends/receives inside `_communicate_instream`, caught `(OSError, ValueError)` fail-closed (`scan_failed`), and ensured `finally: self._scan_slots.release()` runs on all exits/cancellations. Infected uploads remain terminal (`ALLOW_SCAN_TRANSITIONS["infected"] = set()`) and downloads stay blocked unless `scan_status == "clean"` and `scan_checksum == checksum`.

---

## 4. Transaction-Local Tenant Context Audit & Remediation

- **Defect Identified:** Prompt 12.2 added `db.info["_pg_org_tx"]` / `db.info["_pg_user_tx"]` skipping in [session.py](file:///D:/Projects/INHERIT/backend/app/db/session.py) to eliminate duplicate `SELECT set_config` calls. Audit confirmed nested savepoints (`db.begin_nested()` + rollback), connection invalidations (`pool_pre_ping`), or manual `RESET` can leave `db.info` out of sync with PostgreSQL session GUC state.
- **Action Taken:** **Removed** the `db.info` `set_config` skipping optimization completely. `set_tenant_context` and `set_user_context` now execute `SELECT set_config(..., true)` **unconditionally** whenever `dialect == "postgresql"`.
- **PostgreSQL Verification Status:** Local PostgreSQL is unavailable (`TEST_DATABASE_URL` unset; `test_live_postgresql_rls_non_superuser_isolation` skipped). Live PostgreSQL 16 verification over Supavisor Session Mode remains required.

---

## 5. Backup & Recovery Evidence Audit

Strictly distinguishing what ran locally vs what remains unverified for cloud targets:

| Capability | Actual Status | Basis |
|---|---|---|
| SQLite online snapshot (`sqlite3.Connection.backup()`) | **Tested locally** | [backup_recovery.py](file:///D:/Projects/INHERIT/scripts/backup_recovery.py), `verify_local_backup_restore.py`, pytest |
| OpenSSL encryption (`AES-256-CBC + PBKDF2 200k`, `env:` key) | **Tested locally** | Local OpenSSL binary (`scripts/backup_recovery.py`) |
| Local filesystem append-only replication (`--ignore-existing`) | **Tested locally** | Local directories (`replicate_objects_append_only`) |
| Disposable DB-only, object-only, full restore, corrupt/missing/interrupted/quarantine checks | **Tested locally (SQLite + FS only)** | `49 passed` in pytest; `3,425.49 ms` in `verify_local_backup_restore.py` |
| PostgreSQL `pg_dump --format=custom` | **Not tested locally** | `pg_dump` unavailable; staging script fixed to use `PGHOST`/`PGPORT`/`PGUSER`/`PGDATABASE`/`PGPASSWORD` env vars instead of URI secrets in CLI argv |
| `age` public-key encryption (`age -R`) | **Not tested locally** | `age` CLI unavailable locally |
| Cloudflare R2 / Backblaze B2 remote replication (`rclone copy`) | **Not tested locally** | `rclone` unavailable and no cloud buckets provisioned; `staging_backup.sh` retention scoped via `--include "inherit_*.dump.age"` / `.manifest.json` |

Also strengthened `restore_from_backup_bundle` in [backup_recovery.py](file:///D:/Projects/INHERIT/scripts/backup_recovery.py) to enforce required manifest keys, `object_count == len(objects)`, `size_bytes` parity, and path-traversal rejection on restore paths.

---

## 6. Compose Security & Resource Audit (`docker-compose.staging.yml`)

- **Confirmed Controls:** Non-root runtime (`USER inherit` on `backend`/`worker`, `User clamav` in `clamd.conf`), `cap_drop: [ALL]` (`clamav` adds only `CHOWN`, `SETUID`, `SETGID`, `DAC_OVERRIDE` for initial `/var/lib/clamav` setup), `security_opt: [no-new-privileges:true]`, `read_only: true` + bounded `tmpfs` (`/tmp` `64m`/`32m`, `noexec,nosuid,nodev`) on `backend` & `worker`, internal Docker bridge network (`clamav` exposes zero host ports, `backend` binds strictly `127.0.0.1:8000:8000`), `pids_limit` (`64`/`128`), `logging` rotation (`json-file` `10m x 3`), `healthcheck` on `clamav` (`PING`) and `backend` (`/api/v1/ready`), and explicit graceful shutdown (`stop_grace_period: 15s/20s` + `--timeout-graceful-shutdown 15`).
- **Remaining Container Runtime Check:** Live `clamav` first-boot with `cap_drop: ALL` + `read_only`/`chown` behavior and live `backend` `read_only: true` startup with `boto3`/Uvicorn must be verified when Docker runs on target host.

---

## 7. Honest Revised `CX23` (`4 GB` = `~3,840 MiB` Usable Physical RAM) Budget

*Physical RAM only — the `2 GB` emergency swapfile is **excluded** from capacity calculations.*

| Component | Steady Physical RAM (*Estimated*) | Peak Physical RAM During `freshclam TestDatabases yes` + Scans (*Estimated*) | Configured `mem_limit` |
|---|---:|---:|---:|
| Ubuntu 24.04 OS + systemd + UFW | 240 MiB | 300 MiB | Host |
| Docker Engine + containerd | 180 MiB | 230 MiB | Host |
| Caddy native TLS proxy | 45 MiB | 75 MiB | Host |
| Linux Page Cache & I/O buffers | 150 MiB | 300 MiB | Shared / cgroup |
| FastAPI Backend (`--workers 1`) | 190 MiB | 290 MiB | `${BACKEND_MEM_LIMIT:-384m}` |
| Worker (`worker.runner`) | 150 MiB | 230 MiB | `${WORKER_MEM_LIMIT:-320m}` |
| ClamAV (`clamd 1.4` + `freshclam TestDatabases yes`) | 1,350 MiB | **2,200 – 2,500 MiB** | `${CLAMAV_MEM_LIMIT:-2500m}` |
| **Total Host Demand (excl. emergency reserve)** | **~2,305 MiB** | **~3,625 – 3,925 MiB** | Sum caps = `3,204 MiB` |
| **With Mandatory `15%` (~575 MiB) Physical Reserve** | ~2,880 MiB (fits) | **~4,200 – 4,500 MiB (EXCEEDS `3,840 MiB`!)** | **Oversubscribed on peak reload** |

---

## 8. Is `Hetzner CX23` (`4 GB`) Viable?

- **Conservative Engineering Answer:** **No longer recommended as a safe guaranteed host.** `CX23` (`~₹729/mo` w/ IPv4) fits steady idle operation (`~2,305 MiB`) but exceeds safe physical RAM headroom (`~3,840 MiB`) during concurrent `freshclam TestDatabases yes` + active `clamd` + page cache + reserve, creating real risk of cgroup OOM kills (`137`) or latency-degrading swap activity.
- **Practical Decision:** Keep `CX23` **strictly experimental / subject to an immediate live `freshclam` OOM test**, or start directly on **`Hetzner CX33` (`8 GB`, `€8.99/mo ≈ ₹1,095/mo`)** — just `~₹95/month` over the `₹1,000` soft target — which preserves **`~3,800+ MiB` genuine physical RAM reserve** even at worst-case peaks.

---

## 9. Complete Post-Edit Verification Results (2026-12-10)

| Check | Exact Command | Passed / Failed / Skipped | Notes |
|---|---|---|---|
| Backend & Infra Pytest | `.\.venv\Scripts\python.exe -m pytest -v -rs backend/tests` | **49 passed, 0 failed, 1 skipped** (`52.54s`) | Skipped `test_live_postgresql_rls_non_superuser_isolation` (`TEST_DATABASE_URL` unset locally) |
| Encrypted Local Backup/Restore Drill | `.\.venv\Scripts\python.exe scripts/verify_local_backup_restore.py` | **PASSED (`exit 0`, `3,425.49 ms`)** | SQLite + OpenSSL AES-256-CBC + FS object restore + SHA-256 + `403` quarantine check |
| Phase 0 Spike | `.\.venv\Scripts\python.exe scripts/phase0_spike.py` | **PASSED (`exit 0`)** | Deterministic span & handover checks |
| Alembic Migration Round-Trip | `alembic -x url="sqlite:///./tmp_prompt12_3_mig.db" upgrade head / downgrade base / upgrade head` | **PASSED (`exit 0`)** | Revisions `20261209_0001`–`20261209_0005` |
| YAML Syntax Check | PyYAML `safe_load` across `docker-compose.yml`, `docker-compose.staging.yml`, workflows | **`YAML_VALIDATION_OK` (`exit 0`)** | Zero YAML syntax errors |
| Bash Syntax Check | `& "C:\Program Files\Git\bin\bash.exe" -n scripts/staging_backup.sh` | **`BASH_SYNTAX_OK` (`exit 0`)** | Valid Bash script |
| Python Dependency Integrity | `.\.venv\Scripts\python.exe -m pip check` | **`No broken requirements found.`** | Clean environment |
| Regex Secret Scan | Scans `.py/.ts/.tsx/.yml/.sh/.md/.conf/.example` | **`SECRET_SCAN_HITS= []`** | Zero secret patterns committed/stored |
| Local Performance Benchmark | `.\.venv\Scripts\python.exe scripts/benchmark_local.py` | **PASSED (`exit 0`)** | Median latencies `12.14–36.55 ms`; `avg_sql_queries` `0.0–17.0` (SQLite local) |
| Frontend Vitest | `npm test` (`frontend/`) | **7 passed (`2 files`, `5.09s`)** | UI + OIDC PKCE tests |
| Frontend Build | `npm run build` (`frontend/`) | **PASSED (`5.26s`)** | `tsc -b` + Vite (`360.21 kB` JS bundle) |
| Playwright Browser E2E | `npx playwright test --reporter=list` (`frontend/`) | **11 passed (`48.7s`)** | Journeys A–F + authorization isolation |

---

## 10. Remaining External Validation Requirements

1. Target Linux Docker runtime test of `docker-compose.staging.yml` (`clamav/clamav:1.4` cold boot, `freshclam TestDatabases yes` peak RSS, `PING`/`PONG`, EICAR rejection, `read_only` backend/worker health, zero cgroup OOM kills).
2. Live Supabase PostgreSQL 16 (`Supavisor Session Mode 5432`) Alembic migration, `NOSUPERUSER NOBYPASSRLS` role verification, and `INHERIT_REQUIRE_PG_RLS=1` `test_postgresql_rls.py` execution.
3. Live `pg_dump` + `age -R` + append-only `rclone copy` to isolated secondary bucket (`inherit-staging-backups`) + isolated `pg_restore` drill.
4. Live Auth0 OIDC PKCE sign-in, disabled `dev-login` (`403`), and protected `/metrics` smoke verification.
5. Contractual commercial AI ZDR/DPA review (`Gate G6`) prior to replacing `ALLOW_STAGING_MOCK_AI=true`.
