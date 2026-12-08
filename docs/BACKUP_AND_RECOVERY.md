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
> Because `psql`, `pg_dump`, and `docker` are not available on this Windows host, the PostgreSQL and S3 backup steps below are **documented procedures only** and remain **unverified live**.

### PostgreSQL + Alembic Schema Backup
1. Quiesce background worker (`worker/runner.py`) or rely on PostgreSQL transactional consistency:
   ```bash
   pg_dump --format=custom --no-owner --no-privileges "$DATABASE_URL" -f inherit_pg_$(date +%Y%m%d_%H%M%S).dump
   ```
2. Pair every database snapshot with object storage replication/versioning for the same timestamp window so `documents.storage_key` and `document_versions.storage_key` never dangle.
3. Restore to a staging/recovery database, ensure application role `NOSUPERUSER NOBYPASSRLS` exists, verify Alembic revision (`alembic current`), and execute smoke downloads + tenant RLS checks before cutting traffic over:
   ```bash
   pg_restore --clean --if-exists --dbname="$RESTORE_DATABASE_URL" inherit_pg_YYYYMMDD_HHMMSS.dump
   ```
