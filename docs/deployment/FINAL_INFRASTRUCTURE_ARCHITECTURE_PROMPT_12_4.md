# INHERIT — Final Infrastructure Architecture (Prompt 12.4)

**Date:** 2026-12-10  
**Repository Commit:** `7eef914fcd20d84c10daab3410b4b807a15e2f75`  
**Selected Primary Staging Architecture:** **Controlled-Lifecycle Monolith (`Hetzner CX23` `4 GB` EU = `~₹729/month`) with Zero-Friction Fallback to `CX33` (`8 GB` EU = `~₹1,095/month`)**

---

## 1. Final Architectural Selection & Why It Preserves Security Within Budget

Earlier audits (Prompt 12.3) flagged that running an autonomous `freshclamd` daemon (`TestDatabases yes`) **inside** the live `clamd` container creates a simultaneous memory collision (`~1.35 GiB clamd + ~1.1 GiB freshclam TestDatabases + cgroup page cache = ~2.4–2.7 GiB`), exceeding safe physical margins on a `4 GB` host (`~3,840 MiB` usable).

Instead of weakening security or blindly paying more first, Prompt 12.4 implements **Architecture C (Controlled-Lifecycle Scanning)**:
1. **`clamav` container runs `clamd` ONLY (`CLAMAV_NO_FRESHCLAMD=true`, `mem_limit: 2048m`)**, configured with [infra/clamav/clamd.conf](file:///D:/Projects/INHERIT/infra/clamav/clamd.conf) (`ConcurrentDatabaseReload no`, `MaxThreads 2`, `MaxQueue 8`, `StreamMaxLength 12M`).
2. **Off-Peak Stop → Update (`TestDatabases yes`) → Start Lifecycle (`03:15 IST` via [staging_clamav_update.sh](file:///D:/Projects/INHERIT/scripts/staging_clamav_update.sh)):** Stops `clamav` cleanly (releasing `~1.35 GiB`), runs ephemeral `freshclam` with `TestDatabases yes` intact (~1.0–1.2 GiB solo peak), restarts `clamav`, and verifies `PING -> PONG` health. During that ~30–45s off-peak window, uploads fail closed (`503`).
3. **Hardened Container Stack ([docker-compose.staging.yml](file:///D:/Projects/INHERIT/docker-compose.staging.yml)):**
   - Native host **Caddy 2 TLS** ([Caddyfile.staging](file:///D:/Projects/INHERIT/infra/caddy/Caddyfile.staging), `max_size 11MB`) -> private loopback `127.0.0.1:8000` (`backend`).
   - **FastAPI Backend (`backend`):** `uvicorn --workers 1 --timeout-graceful-shutdown 15`, `mem_limit: 384m`, `read_only: true`, `cap_drop: [ALL]`, `no-new-privileges:true`, `pids_limit: 128`, streaming bounded uploads (`read_upload_bounded`), non-blocking scan offload (`anyio.to_thread.run_sync`) sharing a process-wide `BoundedSemaphore(2)`.
   - **Background Worker (`worker`):** `python -m worker.runner`, `WORKER_POLL_INTERVAL_SECONDS=10.0`, `mem_limit: 320m`, `read_only: true`, `cap_drop: [ALL]`, `pids_limit: 64`, supports `extract_source_knowledge` & `scan_document_version`.
   - **Managed PostgreSQL 16:** **Supabase Free (`ap-south-1` Mumbai, `<=500 MB`)** via **Supavisor Session Mode (`port 5432`)**, custom roles (`inherit_app.<ref>` `NOSUPERUSER NOBYPASSRLS`, `inherit_migrator.<ref>`), strict `<= 10` connection ceiling (`API 3+2`, `Worker 1+1`, reserve `3 <= 15`).
   - **Object & Backup Storage:** **Cloudflare Pages** (SPA + `/auth/callback`), **Cloudflare R2** (`10 GB` free, `S3_KMS_KEY_ID=""` transparent AES-256-GCM, `s3v4` signed URLs `<=120s`, no public ACLs) OR **Backblaze B2** (`10 GB` free w/ native Bucket Versioning), plus off-peak `03:00 IST` cron ([staging_backup.sh](file:///D:/Projects/INHERIT/scripts/staging_backup.sh)) producing `age`-encrypted custom `pg_dump` + append-only `rclone copy` into an isolated backup bucket (`inherit-staging-backups`).
   - **Auth & AI:** **Auth0 Free (`25k MAU`)** (`AUTH_PROVIDER_MODE=oidc_jwks`) and **`MockAIProvider`** (`ALLOW_STAGING_MOCK_AI=true` until Gate G6 legal DPA/ZDR approval).

```mermaid
flowchart TB
    User["Staging User (India)"] -->|"TLS 1.3"| Pages["Cloudflare Pages Free (SPA)"]
    User -->|"OIDC Code + PKCE (S256)"| Auth0["Auth0 Free (JWKS RS256/ES256)"]
    User -->|"HTTPS API"| Caddy["Caddy TLS (:443 -> 127.0.0.1:8000)"]
    subgraph Host["Hetzner CX23 (4 GB, ~₹729/mo) or CX33 Fallback (8 GB, ~₹1,095/mo)"]
      Caddy --> API["FastAPI (--workers 1, 384m, ro root, cap_drop ALL)"]
      API -->|"Offloaded Thread Pool -> zINSTREAM (Bounded 2)"| ClamAV["ClamAV 1.4 clamd (2048m, NO_FRESHCLAMD=true)"]
      CronAv["03:15 IST Stop -> freshclam (TestDatabases yes) -> Start"] -.-> ClamAV
      Worker["Worker (poll=10s, 320m, ro root)"]
      CronBk["03:00 IST pg_dump (PG env) + age encrypt + rclone copy"]
    end
    API -->|"Supavisor Session :5432 (pool 3+2)"| PG["Supabase Free PG 16 (ap-south-1, FORCE RLS)"]
    Worker -->|"Supavisor Session :5432 (pool 1+1)"| PG
    API -->|"S3v4 Signed URLs + AES256"| Obj["Cloudflare R2 / Backblaze B2 (10 GB Free)"]
    CronBk -->|"Write-Only Backup Token; Decrypt Key Offline"| ObjBak["Isolated Backup Bucket (Append-Only Objects + .dump.age)"]
```

---

## 2. Single Authoritative Fallback Architecture

- **Fallback Trigger:** If [target_host_clamav_benchmark.sh](file:///D:/Projects/INHERIT/scripts/target_host_clamav_benchmark.sh) on `CX23` shows physical `host_used > 3,200 MiB` (`< 640 MiB` physical reserve) or any cgroup OOM event (`exit 137` / `dmesg` kill), immediately resize/provision **`Hetzner CX33` (`4 vCPU, 8 GB RAM, 80 GB NVMe`, `€8.99/mo ≈ ₹1,095/mo`)** and set `CLAMAV_MEM_LIMIT=3500m`. Zero application architecture changes needed.

---

## 3. Known Limitations

1. **Runtime verification pending on Linux VM:** Docker/ClamAV live RSS, Supavisor `5432` live `NOBYPASSRLS` test, and live R2/`age`/`pg_dump` restore have not run on real cloud hosts (`unavailable locally`).
2. **Cross-region EU↔Mumbai latency:** `~131–149 ms` RTT (`Estimated`) makes `9–15`-query routes take `~1.3–2.3s` in initial EU staging; co-locate compute in India before pilot/production rollout.
3. **30–45s off-peak `03:15 IST` scan maintenance pause:** Document uploads fail closed (`503`) briefly during signature updates unless zero-downtime `CX33` concurrent reloads are enabled.
4. **Supabase Free 7-day inactivity pause & `500 MB` limit:** Acceptable only for temporary low-budget staging.
