# INHERIT Backup and Recovery Procedures

**Local Verification Script:** [verify_local_backup_restore.py](file:///D:/Projects/INHERIT/scripts/verify_local_backup_restore.py)

---

## 1. Verified Local Procedure (SQLite + Local Object Storage)

A non-destructive backup and restore round-trip was executed against a temporary SQLite database and temporary `LOCAL_STORAGE_ROOT`:

1. Created a tenant organization, project, and uploaded a sample document (`continuity.md`) through the live FastAPI endpoints (`POST /api/v1/organizations/{org}/projects/{proj}/documents`).
2. Disposed active SQLAlchemy connections and created a consistent database snapshot using Python's `sqlite3.Connection.backup()` API alongside a recursive snapshot of `LOCAL_STORAGE_ROOT`.
3. Copied both snapshots to fresh target paths (`restored.db` and `restored_storage`), booted `create_app(..., init_sqlite_schema=False)`, and downloaded the document (`GET .../documents/{id}/download`).
4. Verified SHA-256 checksum equality (`5ca640fcbb8a8447af08e6a3b36f58148980519dd1b2c86f13332186e28eeab3`) across a `663,552`-byte backup database (`exit code 0`).

**Command:**
```powershell
Set-Location D:\Projects\INHERIT
.\.venv\Scripts\python.exe scripts/verify_local_backup_restore.py
```

---

## 2. Documented Production / PostgreSQL Procedure (Unverified on Local Host)

> [!IMPORTANT]
> Because `psql`, `pg_dump`, `pg_restore`, and `docker` are not available on this Windows host, the PostgreSQL and object storage procedures below are **documented runbook procedures only** and remain **NOT VERIFIED** live.

### Target Recovery Objectives & Controls

| Objective / Control | Target / Requirement | Notes |
| --- | --- | --- |
| **Target RPO (Database)** | ≤ 15 minutes (staging) / ≤ 5 minutes (production PITR via WAL archiving) | Requires managed PostgreSQL continuous WAL archiving (`archive_mode`) + daily base backups |
| **Target RTO** | ≤ 60 minutes (single-region restore to clean RDS/Cloud SQL instance) | Includes schema verification, role grants, storage parity check, and smoke downloads |
| **Encryption at Rest** | KMS-managed AES-256 on PostgreSQL volumes, backups, and object storage buckets | Bucket public access blocked; versioning + Object Lock / retention enabled |
| **Access Scoping** | Dedicated backup/restore IAM role separate from runtime `NOSUPERUSER NOBYPASSRLS` DB role | Runtime app/worker credentials cannot delete backup snapshots or disable bucket versioning |

### Consistency Ordering (Database + Object Storage)
Because uploaded files live in object storage (`documents.storage_key` and `document_versions.storage_key`) while metadata lives in PostgreSQL:
1. Enable bucket **object versioning** and retain deleted/superseded objects beyond the DB backup retention window (never hard-delete objects synchronously during soft-deletes).
2. Capture PostgreSQL PITR timestamp (or quiesce `worker/runner.py` before `pg_dump`) *after* object writes succeed (`upload_project_document` writes blob first, commits DB second, and deletes orphaned blob on DB failure).
3. Record the snapshot timestamp window `T_backup` so any restore pairs the PostgreSQL restore point `T_backup` with object bucket state at `>= T_backup` (missing objects for aborted transactions are benign; dangling DB pointers are prevented).

### PostgreSQL + Alembic Schema Backup & Restore Runbook
1. Quiesce background worker (`worker/runner.py`) or rely on PostgreSQL transactional/PITR consistency:
   ```bash
   pg_dump --format=custom --no-owner --no-privileges "$DATABASE_URL" -f inherit_pg_$(date +%Y%m%d_%H%M%S).dump
   ```
2. Restore into an isolated target database (never overwrite production in place until verified):
   ```bash
   pg_restore --clean --if-exists --dbname="$RESTORE_DATABASE_URL" inherit_pg_YYYYMMDD_HHMMSS.dump
   ```
3. Enforce post-restore verification gates **before routing user traffic**:
   - Confirm the runtime database role exists with `NOSUPERUSER NOBYPASSRLS` and owns only expected privileges.
   - Verify Alembic schema head (`python -m alembic -c backend/alembic.ini -x url="$RESTORE_DATABASE_URL" current` reports `20261209_0004 (head)`).
   - Run `INHERIT_REQUIRE_PG_RLS=1 TEST_DATABASE_URL="$RESTORE_DATABASE_URL" pytest backend/tests/test_postgresql_rls.py` against a non-production restore clone to verify RLS isolation survives restore.
   - Execute API smoke check (`GET /health`, `GET /ready`, authenticated tenant read, and SHA-256 verification on restored document downloads).
4. **Restore Drill Cadence:** Execute an automated non-production restore drill monthly and before private-beta onboarding, recording `dump_time`, `restore_duration`, `rpo_achieved`, and `sha256_parity` in [RECOVERY_VERIFICATION_REPORT.md](file:///D:/Projects/INHERIT/docs/testing/RECOVERY_VERIFICATION_REPORT.md).
