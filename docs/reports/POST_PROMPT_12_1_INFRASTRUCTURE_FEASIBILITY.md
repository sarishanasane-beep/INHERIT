# INHERIT — Post-Prompt 12.1 Infrastructure Feasibility, Benchmarking & Cost Verification Report

> [!NOTE]
> **Updated & Consolidated in Prompt 12.4 (2026-12-10):** See [POST_PROMPT_12_4_FINAL_ENGINEERING_AND_ARCHITECTURE_AUDIT.md](file:///D:/Projects/INHERIT/docs/reports/POST_PROMPT_12_4_FINAL_ENGINEERING_AND_ARCHITECTURE_AUDIT.md) for the final Prompt 12.4 architecture (`Architecture C`: Controlled-Lifecycle ClamAV on `CX23` `4 GB` with `CX33` `8 GB` fallback), query-count optimizations, worker savepoints, and verified test evidence. Historical Prompt 12.1 evidence preserved below.

**Date:** 2026-12-09  
**Baseline Repository Commit:** `7eef914fcd20d84c10daab3410b4b807a15e2f75` (`master` == `origin/master`)  
**Scope:** Technical feasibility, memory/CPU resource budgeting, PostgreSQL 16 + RLS compatibility, object storage recovery, and true INR cost audit prior to any cloud account creation or provisioning.  
**Authorization Status:** **NO ACCOUNTS CREATED. NO SERVICES PROVISIONED. NO MONEY SPENT. NO DEPLOYMENT. NO GIT PUSH. NO GIT COMMIT.**

---

## 1. Final Go / No-Go Verdict

### **CONDITIONALLY APPROVED — TARGET-HOST TEST REQUIRED**

The Prompt 12 architecture (**Option B2: Hetzner `CX23` `4 GB` EU + Primary IPv4 + Supabase Free `ap-south-1` + Cloudflare R2 + Cloudflare Pages + Auth0 Free**) **can** run INHERIT's staging stack under **`₹1,000/month`** (`~₹790/mo` landed with `18%` IGST and `~2.5%` bank forex markup), **but is NOT safe under default container settings**.

Staying on `4 GB` RAM (`CX23`) is **`CONDITIONALLY SAFE WITH STRICT CONCURRENCY LIMITS`** only if **all** of the following controls are applied and verified in a live target-host benchmark before inviting testers:
1. Disable concurrent ClamAV database reloads (`ConcurrentDatabaseReload no`, `MaxThreads 2`) so signature reloads do not spike RSS to `~2.4–3.0+ GiB`.
2. Enforce single-process backend (`uvicorn --workers 1`), conservative SQLAlchemy pooling (`DB_POOL_SIZE=4`, `DB_MAX_OVERFLOW=4`), and `MAX_UPLOAD_BYTES=10485760` (`10 MiB` staging ceiling).
3. Configure a `2 GB` emergency swapfile (`vm.swappiness=10`) on the `40 GB` NVMe volume.
4. Connect to Supabase Free via **Supavisor Session Mode (`port 5432`, `<role>.<project_ref>`)** so IPv4-only Docker containers connect cleanly while preserving startup `statement_timeout` and `set_config(..., true)`.
5. Compensate for Cloudflare R2's lack of native S3 Bucket Versioning with daily `03:00 IST` encrypted `pg_dump` backups plus append-only secondary R2 backup bucket replication (`rclone copy`, never `--delete`).
6. Execute the target-host reload + EICAR + concurrent upload test (`<= 3,400 MiB` host peak RAM, `0` OOM kills). **If `CX23` exceeds `85%` RAM under live reload testing, upgrade immediately to `CX33` (`8 GB`, `~₹1,156/mo`), which is `SAFE WITH HEADROOM`.**

---

## 2. Evidence Classification Across Findings

Every figure and claim in this Prompt 12.1 audit is categorized strictly by verification basis:

| Claim / Metric | Evidence Category | Source / Basis |
|---|---|---|
| Repo clean at `7eef914`, `0` local edits to app code/migrations | **Measured locally** | `git status --short`, `git rev-parse HEAD`, `git rev-parse origin/master` |
| Backend pool (`10/10`), `statement_timeout=15000`, `S3ObjectStorage` SSE & key checks, `ClamAVMalwareScanner` (`zINSTREAM\0`, `10s`, fail-closed) | **Statically reviewed** | [config.py](file:///D:/Projects/INHERIT/backend/app/core/config.py), [session.py](file:///D:/Projects/INHERIT/backend/app/db/session.py), [storage.py](file:///D:/Projects/INHERIT/backend/app/integrations/storage.py), [uploads.py](file:///D:/Projects/INHERIT/backend/app/security/uploads.py) |
| ClamAV `~1.2–1.5 GiB` steady RSS, `3 GiB` min / `4 GiB` pref RAM, `ConcurrentDatabaseReload yes` doubling behavior | **Calculated from official specifications** | Official ClamAV documentation (`clamav.net`) |
| Hetzner `CX23` (`€5.99`), `CX33` (`€8.99`), Primary IPv4 (`+€0.50`), Hetzner backups (`+20%`), snapshots (`€0.0143/GB/mo`) | **Calculated from official specifications** | Official Hetzner Cloud pricing (`hetzner.com/cloud`) |
| `CX23` vs `CX33` total RSS budgets (`~2.45 GiB` steady / `~3.1 GiB` tuned peak reload) | **Estimated** | Sum of documented component baselines + Linux kernel/Docker overhead |
| Mumbai (`ap-south-1`) <-> Hetzner EU RTT (`130–180 ms`, median `~150 ms`) | **Estimated** | Published inter-region latency data (`wondernetwork.com`) |
| Supabase direct `db.<ref>` IPv6-only vs Supavisor Session Mode `5432` IPv4-free | **Calculated from official specifications** | Official Supabase network/Supavisor documentation (`supabase.com/docs`) |
| Cloudflare R2 lacks native S3 Bucket Versioning; SSE uses managed AES-256-GCM | **Calculated from official specifications** | Official Cloudflare R2 documentation (`developers.cloudflare.com/r2`) |
| Live Hetzner `CX23` `free -m`, live `freshclam` OOM survival, live Supavisor RLS test, live R2 signed URL test | **Not tested — external provisioning required** | No VM, Supabase project, or R2 bucket provisioned (`DOCKER=False` locally) |

---

## 3. Direct Answers to Prompt 12.1 Section 11 Verification Questions

1. **Can ClamAV, FastAPI, worker, Docker, and reverse proxy safely share a `4 GB` host?**  
   **Conditionally Yes (`CONDITIONALLY SAFE WITH STRICT CONCURRENCY LIMITS`).** Not safely under defaults (`ConcurrentDatabaseReload yes` can spike total host RAM above `3.8–4.0 GiB` and trigger OOM kills). Safe only with `ConcurrentDatabaseReload no`, `MaxThreads 2`, single-worker `uvicorn`, `2 GB` swapfile, off-peak backups, and target-host reload verification.
2. **If not, what minimum host RAM is recommended?**  
   **`8 GB` RAM (`Hetzner CX33`, `4 vCPU, 8 GB RAM, 80 GB NVMe`)** is the minimum **`SAFE WITH HEADROOM`** host profile, allowing concurrent signature reloads without starving FastAPI/worker (`~₹1,156/mo` landed).
3. **Does Mumbai <-> EU cross-region latency break staging usability?**  
   **Does not break, but visibly degrades write UX (`Estimated`).** At `~150 ms` RTT, routes running `5–8` sequential SQL round-trips (`set_config`, auth lookup, RBAC check, domain write, commit) incur **`~900–1,200 ms`** of DB network latency alone. Staging remains usable for `2–5` testers; for low-latency pilot use, move compute to Mumbai (`ap-south-1`) or co-locate DB + API.
4. **Can Supabase Free actually support INHERIT's restricted `NOBYPASSRLS` role, `FORCE ROW LEVEL SECURITY`, and migrations?**  
   **Architecturally compatible via Supavisor Session Mode (`port 5432`), pending live verification (`Not tested — external provisioning required`).** Direct `db.<ref>.supabase.co:5432` is IPv6-only (`$4/mo` IPv4 add-on). **Supavisor Session Mode (`aws-0-ap-south-1.pooler.supabase.com:5432`)** is IPv4-reachable free, supports `<role>.<project_ref>` custom PostgreSQL roles, preserves startup `-c statement_timeout=...`, and preserves transaction-local `set_config(..., true)`. Supabase pauses free projects after `7` days of inactivity.
5. **Can Cloudflare R2 satisfy INHERIT's private object storage and recovery expectations?**  
   **Partial fit.** R2 passes private bucket storage, `S3ObjectStorage` presigned URLs (`S3_KMS_KEY_ID=""` required because R2 does not accept AWS KMS headers), and `10 GB` free tier with `$0` egress. **Gap found in Prompt 12:** R2 does **NOT** natively support S3-compatible Bucket Versioning (`delete_object` deletes immediately). Compensate using INHERIT's immutable UUID upload keys + daily append-only `rclone copy` to a separate `inherit-staging-backups` R2 bucket, or use Backblaze B2 (`10 GB` free, native versioning) / AWS S3.
6. **Is daily backup and restore truly free or low-cost under the plan?**  
   **Effectively free inside `R2` `10 GB` for small staging (`<= 500 MB` DB dumps + `<= 2 GB` docs), pending weekly restore test (`Not tested — external provisioning required`).** If you also enable Hetzner VM automatic backups, that adds `+20%` (`+€1.20/mo` = `~₹145/mo`); manual Hetzner snapshots cost `€0.0143/GB/mo`.
7. **What are the real Best / Realistic / Worst monthly INR costs?**
   - **Best Case (`Option A` Oracle Always Free ARM or IPv6-only CX23):** `₹0/mo` (Oracle ARM — card verification required, limited `ap-mumbai-1`/`ap-hyderabad-1` capacity) or `~₹730/mo` (`CX23` IPv6-only — operationally brittle).
   - **Realistic Case (`Option B2` `CX23` `4 GB` + IPv4):** **`~₹790/mo`** (`€5.99 + €0.50 IPv4 = €6.49/mo`, converted with `18%` IGST + `~2.5%` forex; stays under `₹1,000/mo`). Prompt 12's `₹727/mo` omitted the `€0.50/mo` IPv4 charge.
   - **Headroom Case (`Option B3` `CX33` `8 GB` + IPv4):** **`~₹1,156/mo`** (`€8.99 + €0.50 IPv4 = €9.49/mo`; exceeds `₹1,000` by `~₹156/mo`).
   - **Worst Case (`Option C` Managed PaaS + Managed PG + S3 + Clams):** `~₹3,600–₹6,500+/mo`.
8. **Are any hidden costs missing from Prompt 12?**  
   Yes — Prompt 12 omitted: (a) Hetzner Primary IPv4 (`+€0.50/mo`), (b) Hetzner VM backups (`+20%` if enabled), (c) Supabase IPv4 add-on (`$4/mo` avoided ONLY by using Supavisor Session Mode), (d) optional `~₹900–₹1,200/yr` custom domain (avoided initially using `.pages.dev` + `sslip.io`/free subdomain if acceptable for staging), and (e) R2 lack of native versioning requiring extra backup-bucket bytes.
9. **Should we keep `CX23` or move to `8 GB`?**  
   **Test `CX23` first with strict caps (`ConcurrentDatabaseReload no`, `MaxThreads 2`, `--workers 1`, `2 GB` swap); upgrade immediately to `CX33` (`8 GB`, `~₹1,156/mo`) if host RAM hits `> 85%` during the target-host reload + upload benchmark.** Do not expand pilot capacity onto `CX23`.
10. **What exact target-host tests must pass before trusting staging?**  
    Run Section 10 of [LOW_BUDGET_STAGING_RUNBOOK_PROMPT_12_1.md](file:///D:/Projects/INHERIT/docs/deployment/LOW_BUDGET_STAGING_RUNBOOK_PROMPT_12_1.md): (a) Supavisor `5432` `alembic upgrade head` + live `NOBYPASSRLS` verification (`rolsuper = false`, `rolbypassrls = false`), (b) `freshclam` forced reload RSS peak (`host_used <= 3,400 MiB`, `0` OOM kills in `dmesg`), (c) live EICAR fail-closed quarantine upload, (d) `2x 10 MiB` concurrent uploads during reload, (e) `/metrics` fail-closed auth test, and (f) offline `age` decrypt + `pg_restore` drill.

---

## 4. Deliverables Created / Updated in Prompt 12.1

1. [INFRASTRUCTURE_RESOURCE_FEASIBILITY_PROMPT_12_1.md](file:///D:/Projects/INHERIT/docs/deployment/INFRASTRUCTURE_RESOURCE_FEASIBILITY_PROMPT_12_1.md) — ClamAV memory profiling, 4 GB vs 8 GB host budgets, OOM & cross-region RTT analysis.
2. [POSTGRESQL_AND_OBJECT_STORAGE_VERIFICATION_PROMPT_12_1.md](file:///D:/Projects/INHERIT/docs/deployment/POSTGRESQL_AND_OBJECT_STORAGE_VERIFICATION_PROMPT_12_1.md) — Supavisor Session Mode IPv4 compatibility, R2 no-versioning discovery, `S3_KMS_KEY_ID=""`, encrypted `pg_dump` + append-only recovery design.
3. [REVISED_STAGING_COST_MODEL_PROMPT_12_1.md](file:///D:/Projects/INHERIT/docs/deployment/REVISED_STAGING_COST_MODEL_PROMPT_12_1.md) — INR billing model including IPv4 fee, 18% IGST, ~2.5% forex, Option A/B2/B3/C sensitivity matrix.
4. [LOW_BUDGET_STAGING_RUNBOOK_PROMPT_12_1.md](file:///D:/Projects/INHERIT/docs/deployment/LOW_BUDGET_STAGING_RUNBOOK_PROMPT_12_1.md) — Safe placeholder-only host setup, swapfile, UFW, Caddy, Compose overrides, Supavisor migrations, target-host stress test, and `03:00 IST` encrypted backups.
5. Updated top revision callouts on [PROVIDER_COMPARISON_PROMPT_12.md](file:///D:/Projects/INHERIT/docs/deployment/PROVIDER_COMPARISON_PROMPT_12.md), [STAGING_COST_MODEL_PROMPT_12.md](file:///D:/Projects/INHERIT/docs/deployment/STAGING_COST_MODEL_PROMPT_12.md), and [STAGING_ARCHITECTURE_PROMPT_12.md](file:///D:/Projects/INHERIT/docs/deployment/STAGING_ARCHITECTURE_PROMPT_12.md) while preserving all original Prompt 12 audit text.
6. This report: [POST_PROMPT_12_1_INFRASTRUCTURE_FEASIBILITY.md](file:///D:/Projects/INHERIT/docs/reports/POST_PROMPT_12_1_INFRASTRUCTURE_FEASIBILITY.md).

---

**Authorization Confirmation:**  
**NO ACCOUNTS CREATED. NO SERVICES PROVISIONED. NO MONEY SPENT. NO DEPLOYMENT. NO GIT PUSH. NO GIT COMMIT.**
