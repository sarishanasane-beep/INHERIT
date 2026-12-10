# INHERIT — Infrastructure Resource Feasibility & Latency Audit (Prompt 12.1)

> [!NOTE]
> **Updated in Prompt 12.2 (2026-12-10) — Historical Audit Preserved Below:** See [CLAMAV_RESOURCE_OPTIMIZATION_PROMPT_12_2.md](file:///D:/Projects/INHERIT/docs/deployment/CLAMAV_RESOURCE_OPTIMIZATION_PROMPT_12_2.md) and [POST_PROMPT_12_2_FINAL_INFRASTRUCTURE_AUDIT.md](file:///D:/Projects/INHERIT/docs/reports/POST_PROMPT_12_2_FINAL_INFRASTRUCTURE_AUDIT.md) for the remediated ClamAV config files, bounded scan semaphore, streaming upload limits, and local SQL round-trip benchmarks.

**Date:** 2026-12-09  
**Target Host Under Audit:** Hetzner Cloud `CX23` (`2 vCPU, 4 GB RAM, 40 GB NVMe`) vs `CX33` (`4 vCPU, 8 GB RAM, 80 GB NVMe`)  
**Evidence Labeling Rule:** All figures below are explicitly labeled as **Calculated from official specifications**, **Estimated**, **Statically reviewed**, or **Not tested (no local Docker / no Hetzner VM provisioned)**.

---

## 1. Official ClamAV Resource Requirements

Researched from official ClamAV documentation (`docs.clamav.net`, `2026-12-09`):
- **Signature databases (`main.cvd`, `daily.cvd`, `bytecode.cvd`):** Compiled in-memory trie/AC structures require **`~1.2–1.5 GiB` RAM** steady state (`Calculated from official specifications`).
- **Startup & Reload Spike (`ConcurrentDatabaseReload`):**
  - Default upstream Docker image `clamav/clamav:1.4` enables **`ConcurrentDatabaseReload yes`**.
  - When `freshclam` downloads an update (multiple times daily for `daily.cvd`), `clamd` loads a **second** complete signature engine alongside the active one, spiking `clamd` RSS to **`2.4–3.0+ GiB`** (`Calculated from official specifications`).
  - Official ClamAV recommendation for default configuration: **`3 GiB` absolute minimum, `4 GiB` preferred** just for ClamAV alone!
- **Low-RAM Mitigation (`clamd.conf`):**
  - Setting **`ConcurrentDatabaseReload no`** unloads the old engine before loading the new one (briefly pausing incoming `INSTREAM` scans for `~10–25s` during reloads, avoiding the `2x` spike).
  - Setting **`MaxThreads 2`** limits simultaneous scan threads/buffer allocation.
  - Even with `ConcurrentDatabaseReload no`, `clamd` + `freshclam` database decompression (`TestDatabases yes`) peaks around **`~1.6–2.0 GiB`** (`Estimated` from ClamAV docs).

---

## 2. 4 GB Host Memory & CPU Budget (`Hetzner CX23` — ~3.85 GiB Usable RAM)

> [!WARNING]
> **Critical Finding vs Prompt 12:** Running `clamav/clamav:1.4` with its **default** settings on a `4 GB` host causes **OOM crashes** during the very first `freshclam` reload (`~4.0+ GiB > 3.85 GiB`). A `4 GB` host is viable **only** with `ConcurrentDatabaseReload no`, `MaxThreads 2`, single `uvicorn` worker, bounded concurrency, and an emergency `2 GB` swapfile.

| Component | Steady RAM (`Estimated`) | Peak RAM w/ `ConcurrentDatabaseReload=no` (`Estimated`) | Peak RAM w/ Default Reload=yes (`Calculated/Estimated`) | CPU Demand |
| --- | ---: | ---: | ---: | --- |
| Ubuntu 24.04 OS + systemd + journald + UFW | 250 MB | 320 MB | 320 MB | Low (`<0.1 vCPU`) |
| Docker Engine + containerd + log driver | 180 MB | 240 MB | 240 MB | Low |
| Caddy TLS Reverse Proxy | 45 MB | 80 MB | 80 MB | Low |
| FastAPI Backend (`1` `uvicorn` worker) | 210 MB | 320 MB | 320 MB | Burst (`0.3–0.8 vCPU`) |
| Background Worker (`worker.runner`) | 170 MB | 270 MB | 270 MB | Burst (`0.2–0.6 vCPU`) |
| ClamAV (`clamd` + `freshclam`) | 1,400 MB | 1,900 MB *(freshclam unpack)* | **2,900 MB** *(2x DB reload)* | High burst during DB load / scan (`1–1.5 vCPU`) |
| Ephemeral `pg_dump` + encryption cron (off-peak) | 0 MB | 140 MB *(off-peak)* | 140 MB | Low (`0.2 vCPU`) |
| **Total Host Usage** | **~2,255 MB (~2.2 GiB)** | **~3,130 MB (~3.06 GiB)** *(or ~3.27 GiB w/ backup overlap)* | **~4,270 MB (EXCEEDS 4 GB -> OOM!)** | Peak contention on `2 vCPU` during DB reload + scan |
| **Remaining Safety Reserve (of ~3,940 MB usable)** | **~1,685 MB (43%)** | **~670–810 MB (17–20%)** | **-330 MB (OOM KILL)** | Tight on 2 vCPU |

---

## 3. Six Workload Scenarios (`CX23` 4 GB w/ Strict Limits)

| Scenario | Description | Estimated Peak RAM | CPU Pressure | Outcome on 4 GB (`CX23`) |
| --- | --- | ---: | --- | --- |
| **A. Idle Staging** | Health checks + worker polling | ~2.26 GiB | <10% | Stable (~1.6 GiB free) |
| **B. 1 Upload & Scan** | `<=10 MiB` file via FastAPI -> `zINSTREAM` -> R2 | ~2.45 GiB | Moderate burst | Stable |
| **C. 2 Concurrent Scans** | `MaxThreads 2` + two 10 MiB uploads | ~2.70 GiB | High burst (`2 vCPU` saturated briefly) | Stable (`~1.1 GiB` reserve) |
| **D. Scan + AI Extraction Job** | Worker running extraction alongside scan | ~2.80 GiB | Moderate–High | Stable |
| **E. Scan + Daily `pg_dump` Backup** | If cron runs unscheduled during user upload | ~2.95 GiB | High I/O + CPU | Acceptable if cron runs at `03:00 IST` off-peak |
| **F. `freshclam` Update + Active Traffic** | Default `yes`: **~4.1+ GiB (OOM)**; With `ConcurrentDatabaseReload no`: **~3.15 GiB** | **~3.15 GiB** | `1–1.5 vCPU` for `10–25s` | Scans queue/timeout briefly during reload (`503` fail-closed -> user retries); zero OOM if `no` set |

**Swap & OOM Policy:** Add a `2 GiB` swapfile (`vm.swappiness=10`) **strictly as an emergency safety cushion** against transient page spikes (never a substitute for RAM — swap thrashing `clamd` would stall `INSTREAM` past `CLAMAV_TIMEOUT_SECONDS=10.0`). Set Docker `mem_limit` on `backend` (`512m`), `worker` (`512m`), and `clamav` (`2300m` w/ `oom_score_adj`) so non-critical spikes never starve the OS SSH daemon, while remembering Linux host OOM still acts globally.

### Verdict on 4 GB `CX23` Feasibility (Section 2.5)
**`CONDITIONALLY SAFE WITH STRICT CONCURRENCY LIMITS`** *(with `ConcurrentDatabaseReload no`, `MaxThreads 2`, `uvicorn --workers 1`, `MAX_UPLOAD_BYTES=10485760`, off-peak `03:00 IST` backups, and `2 GB` emergency swap).*  
**`CX33` (`8 GB` RAM, `€8.99 + €0.50 IPv4`) is the minimum `SAFE WITH HEADROOM` tier** if default `ConcurrentDatabaseReload yes` or higher staging concurrency is desired (`~₹1,156/mo` w/ IGST & forex).

---

## 4. Local ClamAV Reproducible Target-Host Verification Plan

Since `DOCKER=False` locally (`No local Docker / ClamAV container benchmark executed`):
1. Local Python tests verified `ClamAVMalwareScanner` framing (`zINSTREAM\0`, `!I` chunks, `\x00\x00\x00\x00` footer, empty/oversized guards, `503` fail-closed outage, `422` `FOUND` detection) using mocked sockets (`Verified with a mock`).
2. **Target-Host Acceptance Gate Before Pilot Users (Run on actual provisioned host):**
   - Measure `docker stats` and `cat /proc/meminfo` across startup, idle, EICAR scan, 10 MiB clean scan, `freshclam` reload (`clamdscan --reload`), and `pg_dump`.
   - **Pass Thresholds:** `Peak Host Used RAM <= 3,300 MiB` (`<85%` on 4 GB), `OOM events in dmesg = 0`, `Startup readiness <= 60s`, `INSTREAM 5 MiB scan duration <= 2.5s` (`< 10.0s` `CLAMAV_TIMEOUT_SECONDS`), `Failed scans = 0` outside deliberate reload window. **If peak RAM > `3,350 MiB` or any OOM occurs, immediately resize to `CX33` (`8 GB`).**

---

## 5. Cross-Region Latency Analysis (Hetzner EU <-> Supabase Mumbai)

- **Published Network Estimate (`Estimated` from global ping benchmarks `wondernetwork.com`, `2026-12-09`):** Mumbai <-> Hetzner Falkenstein (`DE`) RTT is **`130–180 ms` (median `~150 ms`)**.
- **Amplification Across INHERIT Request Lifecycle (`Statically reviewed` from [deps.py](file:///D:/Projects/INHERIT/backend/app/api/deps.py) & [rbac.py](file:///D:/Projects/INHERIT/backend/app/security/rbac.py)):**
  - Single authenticated API request (`create_task` / `upload` / `get_overview`) currently executes **~5 to 8 sequential SQL round-trips** over the pooled connection (`User` lookup, `set_user_context`, `set_tenant_context`, `OrganizationMember`, `Project`, `ProjectMember`, domain SQL, `AuditLog`, `COMMIT`).
  - Even with persistent SQLAlchemy TLS pooling (`DB_POOL_SIZE=4`), `6–8 roundtrips * ~150 ms` = **`~900–1,200 ms` DB latency per write request**, plus browser-to-EU edge TLS round-trip -> **`~1.1–1.5 seconds` total request time** (`Estimated`).
  - **First cold DB connection handshake** (TCP + SSL + Postgres startup) adds `+3` RTT (`~450 ms`), mitigated by keeping `pool_pre_ping=True` & `pool_recycle=1800`.
  - **Worker Polling (`worker/runner.py`):** Default `poll_interval_seconds=2.0` wakes up every `2s` across `150 ms` RTT; acceptable on Supabase Session Mode (zero CU-hour charge), though raising worker poll interval to `10s–15s` in staging reduces chatter.
- **Assessment:** Tolerable (`1–1.5s` UI interactions) for internal staging validation; **unacceptable** for interactive private-beta/production SaaS (must co-locate compute in India/`Mumbai`/`Bangalore` under Option C before beta users).
