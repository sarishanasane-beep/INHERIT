# INHERIT — ClamAV Resource Optimization & Malware Scanning Architecture (Prompt 12.2)

> [!WARNING]
> **Prompt 12.3 Audit Corrections (2026-12-10):**
> 1. **Shared Semaphore & Non-Blocking Scan:** `build_malware_scanner()` now binds a process-wide `BoundedSemaphore` shared across requests (`_SHARED_SEMAPHORES`), and `POST .../documents` offloads `run_malware_scan` via `anyio.to_thread.run_sync(...)` so asyncio event loop threads are never blocked.
> 2. **Corrected `mem_limit` & Honest `CX23` Reality:** Container caps updated in [docker-compose.staging.yml](file:///D:/Projects/INHERIT/docker-compose.staging.yml) to `clamav: ${CLAMAV_MEM_LIMIT:-2500m}`, `backend: ${BACKEND_MEM_LIMIT:-384m}`, `worker: ${WORKER_MEM_LIMIT:-320m}` (`3,204 MiB` sum). Because `freshclam TestDatabases yes` + cgroup file page cache + `OS`/`Docker`/`Caddy` + emergency reserve can reach `~3,700–4,300+ MiB` peak (> `~3,840 MiB` usable physical RAM on `CX23`), see [POST_PROMPT_12_3_CRITICAL_CONFIGURATION_AUDIT.md](file:///D:/Projects/INHERIT/docs/reports/POST_PROMPT_12_3_CRITICAL_CONFIGURATION_AUDIT.md) for the updated `CX23` vs **`CX33` (`8 GB`, `~₹1,095/mo`)** viability decision.

**Date:** 2026-12-10  
**Priority:** Highest (Primary 4 GB Host Bottleneck)

---

## 1. Implemented Malware Scanning & Resource Safeguards

Replaces unverified Prompt 12.1 environment guesses with actual checked-in configuration and application controls:

1. **Deterministic ClamAV Configuration Files (`clamav/clamd` `1.4`):**
   - [infra/clamav/clamd.conf](file:///D:/Projects/INHERIT/infra/clamav/clamd.conf):
     - `ConcurrentDatabaseReload no` — unloads old signature trie before loading new database (`avoids 2.4–3.0+ GiB double-engine RSS spike`; pauses `INSTREAM` briefly during reload so requests fail closed rather than OOM-killing).
     - `MaxThreads 2`, `MaxQueue 8`, `MaxConnectionQueueLength 15` — official file-descriptor formula satisfied: `2 * 16 + (8 - 2) + 6 = 44 << 1024`.
     - `StreamMaxLength 12M`, `MaxFileSize 12M`, `MaxScanSize 25M`, `MaxRecursion 16`, `MaxFiles 1000` — aligned with staging `MAX_UPLOAD_BYTES=10485760` (`10 MiB`).
     - `ReadTimeout 30`, `CommandReadTimeout 15`, `SendBufTimeout 200`, `User clamav`.
   - [infra/clamav/freshclam.conf](file:///D:/Projects/INHERIT/infra/clamav/freshclam.conf): `Checks 4` (`~6h` interval), `TestDatabases yes`, `NotifyClamd /etc/clamav/clamd.conf`, `DatabaseOwner clamav`.
2. **Application Layer Bounded Queue & Streaming Guard:**
   - [ClamAVMalwareScanner](file:///D:/Projects/INHERIT/backend/app/security/uploads.py): Enforces `threading.BoundedSemaphore(max_concurrent_scans=2)` with `queue_wait_seconds=2.0` (`CLAMAV_MAX_CONCURRENT_SCANS`, `CLAMAV_QUEUE_WAIT_SECONDS`). Saturation returns `ScanResult(status="scan_failed")` -> HTTP `503` fail-closed.
   - [read_upload_bounded](file:///D:/Projects/INHERIT/backend/app/security/uploads.py) wired into [upload_document](file:///D:/Projects/INHERIT/backend/app/api/v1/workspace_routes.py): Aborts multipart reads in `64 KiB` chunks immediately once `> MAX_UPLOAD_BYTES` instead of reading arbitrary payloads into RAM.
   - Optional async worker job `scan_document_version` in [worker/runner.py](file:///D:/Projects/INHERIT/worker/runner.py) preserves terminal `infected` lock, schedules bounded retry on `scan_failed`, and gates downloads/AI extraction on `scan_status == 'clean'` AND `scan_checksum == checksum`.

All fail-closed cases remain enforced: ClamAV unreachable (`503`), timeout (`503`), queue saturated (`503`), scanner crash/malformed reply (`503`), EICAR/`FOUND` (`422` + audit log + zero stored bytes), missing/stale checksum (`403` download blocked).

---

## 2. Five Malware Scanner Architecture Options Compared

| Option | Security Equivalence | Fail-Closed | Host RAM Added | Extra Cost | Operational Complexity | Verdict |
|---|---|---|---|---|---|---|
| **A. ClamAV in host OS systemd alongside Docker** | Same `clamd` | Yes | ~1.4–2.0 GiB shared | ₹0 | Medium (host dependency drift) | Rejected (weaker isolation) |
| **B. ClamAV isolated in dedicated container on same VM (`docker-compose.staging.yml`)** | Same `clamd 1.4` | Yes | `mem_limit: 2100m`, `pids_limit: 64`, unprivileged `User clamav` | ₹0 | **Low (matches Compose & CI)** | **Selected for `CX23` (test-gated) & `CX33`** |
| **C. On-demand quarantined async worker scanning** | Same `clamd` + user waits `queued -> clean` | Yes | Still requires `~1.4–2.0 GiB` when active (stopping `clamd` idle sacrifices 20–40s cold startup per upload) | ₹0 | Medium (UI polling + `scan_document_version` job) | Available via `defer_scan_to_quarantine=True` + `worker` support, not needed as primary complexity unless queue smoothing needed |
| **D. Separate dedicated scanner VPS** | Highest isolation | Yes | `0 MiB` on API VM (`2+ GB` scanner VM) | `+₹550–₹750/mo` | High (mutual TLS / VPC between VMs) | Rejected (`exceeds ₹1,000` with API VM; reserved for production) |
| **E. Non-ClamAV lighter hash-only / API SaaS** | Lower offline AV parity / sends tenant files to 3rd party | Varies | Low | API fees / privacy risk | High (data residency & DPA blockers) | Rejected (violates malware protection & tenant data posture) |

---

## 3. Physical RAM Budget (`CX23` 4 GB vs `CX33` 8 GB)

*Swap (`2 GB` swapfile, `vm.swappiness=10`) is emergency OOM cushion ONLY — never counted as usable RAM!*

| Component | Steady State (*Estimated*) | Tuned Reload Peak (`ConcurrentDatabaseReload=no`) (*Estimated*) | Un-tuned Reload Peak (`=yes`) (*Calculated/Estimated*) | Configured Container Cap (*Verified in Compose*) |
|---|---:|---:|---:|---|
| Ubuntu 24.04 OS + systemd + UFW | 240 MiB | 300 MiB | 300 MiB | Host OS |
| Docker Engine + containerd | 180 MiB | 230 MiB | 230 MiB | Host daemon |
| Caddy native TLS reverse proxy | 45 MiB | 75 MiB | 75 MiB | Host service (`max_size 11MB`) |
| `clamav` (`clamd` + `freshclam`) | 1,400 MiB | 1,850 MiB | **2,850 MiB** | `mem_limit: 2100m` |
| `backend` (FastAPI, `--workers 1`, `DB_POOL_SIZE=3+2`) | 200 MiB | 310 MiB | 310 MiB | `mem_limit: 450m` |
| `worker` (`worker.runner`, `DB_POOL_SIZE=1+1`, `poll=10s`) | 160 MiB | 240 MiB | 240 MiB | `mem_limit: 380m` |
| Off-peak cron (`pg_dump` + `age` + `rclone`, `03:00 IST`) | 0 MiB | 0 MiB *(or +130 MiB if overlapped)* | +130 MiB | Ephemeral `03:00 IST` |
| **Total Physical RAM Used** | **~2,225 MiB** | **~3,005 MiB** *(~3,135 MiB w/ cron overlap)* | **~4,005–4,135 MiB -> OOM!** | **Sum of container caps = 2,930 MiB** |
| **`CX23` (`~3,840 MiB` usable) Physical Reserve** | **~1,615 MiB (42%)** | **~705–835 MiB (18–22%)** | **-165 to -295 MiB (OOM)** | Acceptable **ONLY** if target-host benchmark passes |
| **`CX33` (`~7,750 MiB` usable) Physical Reserve** | **~5,525 MiB (71%)** | **~4,615 MiB (60%)** | **~3,615 MiB (47%)** | **Zero OOM risk (`SAFE WITH HEADROOM`)** |

---

## 4. Benchmarks: Locally Verified vs Pending Target Host

- **Measured / Verified Locally:**
  - `ClamAVMalwareScanner` semaphore saturation test (`max_concurrent_scans=1, queue_wait_seconds=0.05`) rejected concurrent caller fail-closed (`MalwareScannerUnavailableError`) — **PASSED**.
  - `read_upload_bounded` aborted oversized chunk stream at chunk 3 without buffering — **PASSED**.
  - `worker.runner` `scan_document_version` transient failure -> `retry_scheduled` -> recovery -> `clean` — **PASSED**.
  - `infra/clamav/clamd.conf` & `freshclam.conf` directive validation (`RLIMIT_NOFILE=44 < 1024`) — **PASSED**.
- **Not Tested Locally (Docker & Linux `clamd` unavailable on Windows host):**
  - Cold startup RSS, warm steady-state RSS, live 10 MiB scan CPU/latency, simultaneous scans under live `clamd`, live `freshclam` reload RSS spike, `clamd` recovery restart, and `dmesg` OOM check **MUST be executed on the provisioned target host** (`FINAL_STAGING_RUNBOOK_PROMPT_12_2.md` Section 9).
  - **Provisional `CX23` Acceptance Rule:** `Peak host RSS <= 3,200 MiB` (preserving `>= 640 MiB` physical reserve WITHOUT counting swap), `0` OOM kills in `dmesg`, `0` unexpected container restarts, and scan latency `< 3s` (`<< 10.0s` `CLAMAV_TIMEOUT_SECONDS`). Failure on any metric triggers immediate resize to **`CX33` (`8 GB`)**.
