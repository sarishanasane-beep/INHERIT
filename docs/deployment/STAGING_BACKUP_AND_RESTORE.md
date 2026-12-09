# INHERIT — Staging Backup, PITR & Object Storage Recovery Plan

## 1. Recovery Objectives (Initial Private Staging / Pilot Target)

- **PostgreSQL RPO:** `<= 5 minutes` (via managed WAL Point-In-Time Recovery) and `<= 24 hours` for logical `pg_dump` snapshots.
- **PostgreSQL RTO:** `<= 60 minutes` to provision a restored instance, validate `inherit_app` (`NOSUPERUSER NOBYPASSRLS`) privileges, and verify `/api/v1/ready`.
- **Object Storage RPO/RTO:** Zero data loss on overwritten/deleted keys via **S3/R2 Bucket Versioning**; logical restore to prior `DocumentVersion` or S3 object version ID.

---

## 2. Coordinated Restore Drill Procedure (Gate G3)

Execute against a **disposable staging clone** (never overwrite an active DB blindly):

1. **Snapshot DB & Bucket State:** Record synthetic test organization/document IDs (`t0`) before mutation/deletion test.
2. **Restore PostgreSQL 16 Snapshot / PITR Target:**
   ```bash
   pg_restore --clean --if-exists --no-owner --dbname="$RESTORE_DATABASE_URL" inherit_staging_backup.dump
   # Re-verify schema head & non-superuser RLS role:
   DATABASE_URL="$RESTORE_MIGRATOR_URL" alembic -c alembic.ini upgrade head
   ```
3. **Verify Role & RLS Post-Restore:** Run `SELECT current_user, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user;` on `inherit_app` (`false / false`), plus run `backend/tests/test_postgresql_rls.py` against the disposable restored DB!
4. **Recover Object Versions:** Restore prior S3/R2 object version matching `document_versions.storage_key` and verify `sha256` checksum equality.
5. **Run Application Readiness & Download Check:** Boot API/worker against restored DB + bucket, verify `/api/v1/ready` (`200`), and verify restored document download and handover audit integrity.

*Local simulation baseline:* `scripts/verify_local_backup_restore.py` exercises SQLite/local storage snapshot-corrupt-restore verification; live PostgreSQL 16 + S3 restore drill remains pending Gate G3 infrastructure provisioning.
