# INHERIT — Database Connection Pooling, Tenancy & RLS Readiness (Prompt 12.2)

**Date:** 2026-12-10  
**Target PostgreSQL Platform:** Managed PostgreSQL 16 (Supabase Free `ap-south-1` via **Supavisor Session Mode port `5432`** for low-budget staging; dedicated PG 16 for production)

---

## 1. SQLAlchemy Engine & Session Lifecycle Audit

Verified directly in [session.py](file:///D:/Projects/INHERIT/backend/app/db/session.py) and [deps.py](file:///D:/Projects/INHERIT/backend/app/api/deps.py):

- **Pool Configuration (`create_db_engine`):** Sets `pool_pre_ping=True`, `pool_size`, `max_overflow`, `pool_timeout`, `pool_recycle`, `connect_args["connect_timeout"]`, and `connect_args["options"] = f"-c statement_timeout={cfg.db_statement_timeout_ms}"`.
- **Transaction Lifecycle (`TransactionalAPIRoute`):** Commits `db.commit()` *before* `clear_tenant_context(db)` so ORM `flush`/`commit` executes while `set_config('app.current_organization_id', ..., true)` and `set_config('app.current_user_id', ..., true)` are active (`WITH CHECK` under `FORCE ROW LEVEL SECURITY` passes cleanly). Exceptions trigger `db.rollback()`, contextVars reset, and `db.close()`.
- **Prompt 12.2 Round-Trip Optimization (*REMOVED IN PROMPT 12.3 AUDIT*):** Earlier Prompt 12.2 skipped duplicate `set_config` calls using `db.info["_pg_org_tx"]`; Prompt 12.3 removed this optimization because nested savepoints (`begin_nested()` rollback) or connection invalidations can desynchronize cached metadata from PostgreSQL session state. `set_tenant_context` and `set_user_context` in [session.py](file:///D:/Projects/INHERIT/backend/app/db/session.py) now execute `SELECT set_config(..., true)` **unconditionally** on every call.

---

## 2. Supavisor Connection Mode Compatibility (Official Supabase Docs `2026-12-10`)

| Feature / Constraint | Direct (`db.<ref>.supabase.co:5432`) | **Supavisor Session Mode (`pooler.supabase.com:5432`)** | Supavisor Transaction Mode (`pooler.supabase.com:6543`) |
|---|---|---|---|
| **IPv4 Availability (Free Plan)** | **No (`$4/mo` IPv4 add-on required)** | **Yes — Free IPv4 endpoint** | Yes — Free IPv4 endpoint |
| **Custom Roles (`<role>.<project_ref>`)** | Standard role | **Supported (`inherit_app.<ref>`, `inherit_migrator.<ref>`)** | Supported (`inherit_app.<ref>`) |
| **`psycopg` 3 Prepared Statements** | Supported | **Supported natively** | Breaks (`prepared statement ... already exists`) unless disabled |
| **Startup `options=-c statement_timeout=...`** | Supported | **Supported natively** | Rejected/inconsistent across pooled server slots |
| **`set_config(..., is_local=true)`** | Supported | **Supported (transaction-local)** | Supported (transaction-local) |
| **Free-Plan Slot Ceiling** | Direct DB limit | **Default `15` max concurrent clients (`EMAXCONNSESSION` on 16th)** | `200` max concurrent clients |
| **INHERIT Verdict** | Incompatible w/ Docker IPv4-only bridges unless paying `$4/mo` | **SELECTED (`docker-compose.staging.yml` + `alembic`)** | Rejected for default SQLAlchemy/`psycopg3` config without driver rewrite |

---

## 3. Reconciled Supavisor Connection Budget (`<= 15` Provider Slots)

Prompt 12.1's `4 + 4` per process summed to `16 > 15`! Prompt 12.2 enforces an exact `<= 10`-slot peak budget inside [docker-compose.staging.yml](file:///D:/Projects/INHERIT/docker-compose.staging.yml):

| Client / Process | Configured Settings | Max Simultaneous Connections | Rationale |
|---|---|---:|---|
| `backend` (FastAPI, `1` uvicorn worker) | `DB_POOL_SIZE=3`, `DB_MAX_OVERFLOW=2` | **5** | Handles up to 5 concurrent DB-bound requests before waiting (`DB_POOL_TIMEOUT_SECONDS=30`) |
| `worker` (`worker.runner`, sequential loop) | `WORKER_DB_POOL_SIZE=1`, `WORKER_DB_MAX_OVERFLOW=1`, `WORKER_POLL_INTERVAL_SECONDS=10.0` | **2** | Worker polls 1 job at a time sequentially; never needs 8 sockets |
| Ephemeral `alembic upgrade head` | `NullPool` ([env.py](file:///D:/Projects/INHERIT/backend/migrations/env.py)) | **1** | Runs only during release windows via separate `inherit_migrator` role |
| Ephemeral daily `pg_dump` (`03:00 IST`) | Single client | **1** | Runs off-peak via read/backup role |
| Manual Supabase SQL Editor / Emergency Admin | Ad-hoc | **1** | Diagnostic queries |
| **Peak Concurrent Total** | — | **10 <= 15** | **Leaves `5` connections safety reserve below `EMAXCONNSESSION`** |

---

## 4. Cross-Region Latency Impact (`Mumbai ap-south-1 <-> Hetzner EU`)

Using `benchmark_local.py` (**Measured locally** SQL counts on SQLite) multiplied by published `~150 ms` EU↔Mumbai RTT (*Estimated*):

| Endpoint (`benchmark_local.py`) | Measured Avg SQL Queries | Local Median (`ms`) | Estimated Cross-Region DB RTT Addition (`N * 150 ms`) | Notes |
|---|---:|---:|---:|---|
| `/api/v1/health` | **0.0** | 9.91 | ~0 ms | No DB hit |
| `list_tasks_25` | **5.0** | 15.67 | **~750 ms** | `~600 ms` w/ PG context optimization |
| `document_download` | **6.0** | 18.04 | **~900 ms** | Plus R2 download / presigned redirect |
| `overview` | **9.0** | 24.57 | **~1,350 ms** | Runs auth + org + proj + 4 domain `SELECT`s |
| `knowledge_search` | **11.0** | 30.78 | **~1,650 ms** | Retrieval + logging |
| `knowledge_extract_mock` | **11.0** | 36.86 | **~1,650 ms** | Extract + validation + audit |
| `assistant_ask_mock` | **17.0** | 46.38 | **~2,550 ms** | Multi-step persistence + citations |
| `handover_create` | **17.0** | 40.87 | **~2,550 ms** | Aggregate queries across cards/tasks/items |

**Honest UX Assessment:** At `~0.75–2.6s` per API call, internal staging (`2–5` testers) works cleanly, **but interactive private-beta/production users in India will experience sluggish AI/handover actions unless compute and DB are co-located in India (`ap-south-1`) or `eu-central-1`**. Do **not** add permission caching that could risk stale authorization or tenant leakage.

---

## 5. RLS Verification Summary

- **Verified Previously (CI Run #4 `48321437801`, PG 16) + Verified Locally (SQLite & Alembic `--sql` DDL):**
  - All `30` tenant-owned tables (`TENANT_TABLES` in [20261209_0002_postgresql_rls.py](file:///D:/Projects/INHERIT/backend/migrations/versions/20261209_0002_postgresql_rls.py)) have `ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY`.
  - Restricted runtime role uses `NOSUPERUSER NOBYPASSRLS`, separated from `inherit_migrator`.
  - Local `test_live_postgresql_rls_non_superuser_isolation` **SKIPPED** (`TEST_DATABASE_URL` unset).
  - Live execution against **Supabase Supavisor port `5432`** remains **`Not tested — external provisioning required`**.
