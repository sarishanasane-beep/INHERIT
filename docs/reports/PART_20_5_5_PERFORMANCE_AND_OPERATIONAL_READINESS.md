# INHERIT — Part 20.5.5: Performance, Reliability & Operational Readiness

**Date:** 2026-12-20  
**Repository:** `D:\Projects\INHERIT`  
**Architecture Baseline:** Modular monolith + separate background worker (₹0–₹1,000/month early dev/validation target; no Redis or paid cloud services provisioned).

## 1. Measured Local Benchmarks (2026-12-20)

| Operation | Measured Result | Notes |
|---|---|---|
| Retrieval (`build_evidence_pack`, 256-chunk Spec v3.0, PG `17.12`) | Cold **`172.0 ms`**; Warm **`29.9 – 33.9 ms`** (avg `31.0 ms`) | 4 items, `1,586` chars returned |
| DOCX parse (`INHERIT.docx`, `144,340` bytes, `2,800` paras, `3` tables) | **`1,280.8 ms`** | `102,313` chars, `229` segments (incl. XML/XXE preflight) |
| Live BharatCode `glm-5.3-flash` (`v2.2-assistant`) | **`2.93 s – 6.93 s`** | 5/5 complete, 0 truncations (Part 20.4.2) |
| Frontend production bundle (`vite build`) | **`550.28 kB` JS** (`144.87 kB` gzip), **`25.33 kB` CSS** (`5.22 kB` gzip) | Built in `6.35s`; Rollup >500 kB advisory only |
| Backend test suite | **`109 passed, 1 skipped`** (`220.15s`) | Exit `0` |
| Frontend Vitest | **`18 passed`** (`11.08s`) | Exit `0` |
| Playwright E2E | **`17 passed`** (`1.4m`) | Exit `0` |

## 2. Operational Readiness Checklist
- **Health / readiness endpoints & structured JSON logging:** Verified across Playwright server logs (`request_id`, `status_code`, `duration_ms`).
- **Worker idempotency & retries:** Verified by `test_infrastructure_remediation.py` and `test_proactive_intelligence_e2e.py`.
- **Backup & restore scripts / staging runbooks:** Present and syntax-verified (`staging_backup.sh`, `staging_clamav_update.sh`, `docker-compose.staging.yml`).
- **Pending operational action:** Provision low-cost staging host, run live backup/restore drill, and optionally code-split the `550 kB` JS bundle.
