# INHERIT — Final Resource & Physical Memory Budgets (Prompt 12.4)

**Date:** 2026-12-10  
**Policy Rule:** Swap (`2 GB` emergency swapfile, `vm.swappiness=10`) is **strictly excluded** from physical RAM capacity calculations. Only physical memory is counted toward safety reserves.

---

## Budget 1: `4 GB` VM (`Hetzner CX23`, `~3,840 MiB` Usable) — Controlled Lifecycle Architecture C (`CLAMAV_NO_FRESHCLAMD=true`)

*(Signature updates run off-peak at `03:15 IST` via stop -> `freshclam` (`TestDatabases yes`) -> start, so `clamd` and `freshclam` NEVER coexist in RAM. DB backup runs at `03:00 IST` and exits prior to `03:15 IST`.)*

| Component | Idle (`Estimated`) | Normal / 1 Upload (`Estimated`) | 2 Concurrent 10 MiB Scans + Extraction (`Estimated`) | Off-Peak `03:15 IST` `freshclam` Window (`clamd` Stopped) | Compose `mem_limit` |
|---|---:|---:|---:|---:|---|
| Ubuntu 24.04 OS + systemd + UFW | 240 MiB | 260 MiB | 300 MiB | 260 MiB | Host |
| Docker Engine + containerd | 180 MiB | 200 MiB | 230 MiB | 200 MiB | Host |
| Caddy native TLS proxy | 45 MiB | 60 MiB | 75 MiB | 50 MiB | Host |
| Linux Page Cache & I/O buffers | 150 MiB | 180 MiB | 240 MiB | 220 MiB | Shared / cgroup |
| FastAPI Backend (`--workers 1`, `DB_POOL_SIZE=3+2`) | 190 MiB | 240 MiB | 290 MiB | 210 MiB | `${BACKEND_MEM_LIMIT:-384m}` |
| Background Worker (`worker.runner`, `poll=10s`) | 150 MiB | 180 MiB | 220 MiB | 160 MiB | `${WORKER_MEM_LIMIT:-320m}` |
| ClamAV (`clamd 1.4`, `MaxThreads 2`, no live `freshclamd`) | 1,350 MiB | 1,500 MiB | 1,750 MiB | **0 MiB (`clamd` stopped)** *(1-shot `freshclam TestDatabases`: ~1,100 MiB)* | `${CLAMAV_MEM_LIMIT:-2048m}` |
| Ephemeral DB Cron (`03:00 IST`, separated from `03:15`) | 0 MiB | 0 MiB | 0 MiB | 0 MiB *(03:00 peak ~130 MiB alone)* | Host cron |
| **Total Physical RAM Used** | **~2,305 MiB** | **~2,620 MiB** | **~3,105 MiB** | **~2,200 MiB** | Caps sum = **`2,752 MiB`** |
| **Physical Safety Reserve (`of 3,840 MiB usable`)** | **~1,535 MiB (40%)** | **~1,220 MiB (32%)** | **~735 MiB (19%)** | **~1,640 MiB (43%)** | **Viable subject to live target-host benchmark** |

*Note:* If `03:00 IST` DB backup (`~130 MiB`) overlapped `2` concurrent `10 MiB` scans (`~3,105 MiB`), demand hits `~3,235 MiB` (`~605 MiB` = `15.8%` reserve), which remains viable only when backups stay fast and off-peak. Target-host `CX23` pass threshold: **`host_used <= 3,150 MiB` (`>= 690 MiB` physical reserve) during concurrent `2x 10 MiB` scans + zero OOMs across stop->freshclam->start lifecycle**.

---

## Budget 2: `8 GB` VM (`Hetzner CX33`, `~7,750 MiB` Usable) — Zero-Downtime Fallback

| Workload Condition | Estimated Physical Demand | Physical Reserve (`of 7,750 MiB`) | Outcome |
|---|---:|---:|---|
| Idle / Normal operation | ~2,305 – 2,620 MiB | **~5,130 – 5,445 MiB (66–70%)** | Abundant headroom |
| Peak concurrent scans + AI extraction + DB backup | ~3,235 MiB | **~4,515 MiB (58%)** | Safe |
| Live concurrent `freshclam` reload (`CLAMAV_MEM_LIMIT=3500m`) | ~3,925 – 4,100 MiB | **~3,650 – 3,825 MiB (47–49%)** | Safe even without `03:15 IST` reload pause |

---

## Budget 3: Split Compute + Dedicated Scanner VM (Rejected for `<₹1,000/mo`)

- Places `backend` + `worker` + Caddy on a `1–2 GB` host (`~€3.49–€4.49`) and `clamav` on a dedicated `4 GB` host (`€5.99`), raising compute alone above `₹1,150–₹1,400+/mo` plus private VPC/mTLS complexity (`worse value than a single 8 GB CX33 at ₹1,095/mo!`).
