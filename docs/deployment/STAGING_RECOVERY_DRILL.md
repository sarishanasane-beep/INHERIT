# INHERIT — Staging PostgreSQL & Object Storage Recovery Drill (Gate G3)

**Authoritative Runbook:** [BACKUP_AND_RECOVERY.md](file:///D:/Projects/INHERIT/docs/BACKUP_AND_RECOVERY.md)  
**Baseline Local Proof:** [verify_local_backup_restore.py](file:///D:/Projects/INHERIT/scripts/verify_local_backup_restore.py) (`VERIFIED` locally on temporary SQLite + local disk only)  
**Staging PostgreSQL + Object Storage Drill Status:** **BLOCKED** / **NOT VERIFIED** (Staging DB and bucket do not exist on this workstation)

> [!CAUTION]
> **NEVER** run `pg_restore --clean` or any restore step against an active production or shared staging database. Execute this drill **exclusively** using disposable synthetic data and an isolated `RESTORE_DATABASE_URL` / recovery bucket prefix.

---

## 1. Preconditions & Scope (Synthetic Environment Only)

- Source staging PostgreSQL 16 database (`STAGING_DATABASE_URL`, TLS enabled, WAL archiving/PITR enabled).
- Source private S3/R2 staging bucket (`STAGING_S3_BUCKET`) with **Object Versioning** and **KMS AES-256 encryption** enabled.
- Isolated restore target database (`RESTORE_DATABASE_URL`) and isolated restore check workspace/bucket (`RESTORE_S3_BUCKET` or read-only parity verification).
- Separate backup/restore IAM role (runtime app `NOSUPERUSER NOBYPASSRLS` role lacks delete permissions on backup snapshots or bucket versions).

---

## 2. Reproducible Synthetic Recovery Drill Procedure

### Step 1: Seed Synthetic Tenant Canary State & Record Reference Metrics
1. Log into staging API via OIDC synthetic test user; create synthetic `Drill Org A` / `Drill Org B`, `Drill Project`, a task, a technical decision, and upload a synthetic file `drill_canary.pdf` / `drill_canary.md`.
2. Record expected evidence values **before backup** (do not record secrets):
   - `EXPECTED_DOC_ID`, `EXPECTED_VERSION`, `EXPECTED_SHA256`, row counts per tenant (`projects`, `documents`, `knowledge_facts`, `handovers`).
   - Timestamp `T_seed_complete` (UTC) for RPO baseline.

### Step 2: Coordinated Backup (Encryption & Integrity Check)
1. Optional worker quiesce or rely on PostgreSQL transactional snapshot boundary; record `T_backup_start` (UTC).
2. Take encrypted PostgreSQL custom-format dump (or record managed PITR recovery point timestamp):
   ```bash
   pg_dump --format=custom --compress=9 --no-owner --no-privileges "$STAGING_DATABASE_URL" -f /tmp/inherit_drill.dump
   sha256sum /tmp/inherit_drill.dump > /tmp/inherit_drill.dump.sha256
   pg_restore --list /tmp/inherit_drill.dump > /dev/null
   ```
   Confirm storage volume/dump encryption at rest (KMS key ID logged; never print plaintext secrets).
3. Capture bucket version snapshot / inventory timestamp `T_bucket_sync >= T_backup_start` so every `documents.storage_key` and `document_versions.storage_key` in `/tmp/inherit_drill.dump` exists in versioned object storage.

### Step 3: Isolated Restore & Exact Ordering
1. Verify `sha256sum -c /tmp/inherit_drill.dump.sha256` passes before restore.
2. Restore schema owner & data into **isolated** `$RESTORE_DATABASE_URL`:
   ```bash
   pg_restore --clean --if-exists --no-owner --no-privileges --dbname="$RESTORE_DATABASE_URL" /tmp/inherit_drill.dump
   ```
3. **Verify Runtime Role & Migrations BEFORE Routing Any Traffic:**
   - Verify the runtime role exists as `NOSUPERUSER NOBYPASSRLS` (`SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = 'inherit_app'`).
   - Run `python -m alembic -c backend/alembic.ini -x url="$RESTORE_DATABASE_URL" current` and assert `20261209_0004 (head)`.
   - Re-enable/confirm RLS enforcement (`SELECT count(*) FROM pg_class` check via `test_postgresql_rls.py`).
4. Restore/mirror S3/R2 objects to staging recovery target (or point test staging instance cleanly at point-in-time object version snapshot `<= T_restore`) **before** starting restored API traffic. Record `T_restore_ready` (UTC).

### Step 4: Referential Integrity, RLS & File Checksum Verification
1. Execute live RLS & FK gate against restored DB clone (strictly isolated test DB, not production):
   ```bash
   INHERIT_REQUIRE_PG_RLS=1 TEST_DATABASE_URL="$RESTORE_DATABASE_URL" .venv/bin/python -m pytest -v -rs backend/tests/test_postgresql_rls.py
   ```
2. Start a temporary staging API instance pointing to `$RESTORE_DATABASE_URL` + restored object storage and assert:
   - `GET /health` -> `200`
   - `GET /ready` -> `200` (`database_available: true`)
   - Authenticated download `GET /api/v1/organizations/{org}/projects/{proj}/documents/{EXPECTED_DOC_ID}/download` returns HTTP `200` with SHA-256 == `EXPECTED_SHA256`.
   - Cross-tenant probe from `Drill Org B` against `Drill Org A`'s `EXPECTED_DOC_ID` returns HTTP `404`.

### Step 5: Record RPO / RTO Metrics & Cleanup
- **Measured RPO:** `T_backup_start - T_seed_complete` (or WAL PITR lag; target ≤ 15 min staging / ≤ 5 min prod).
- **Measured RTO:** `T_restore_ready - T_backup_start` (or restore start to green smoke check; target ≤ 60 min).
- Delete temporary local `/tmp/inherit_drill.dump` artifact cleanly.

---

## 3. Recovery Failure Handling

- **Checksum mismatch (`sha256sum` or `pg_restore --list` failure):** Abort restore, retain current backup generation, fall back to prior base backup + WAL PITR segment, and open P1 incident.
- **Dangling object key (`storage_key` returns `404` after DB restore):** Check S3/R2 noncurrent object versions (`list-object-versions`) and restore the matching deleted/noncurrent version marker before routing traffic.
- **RLS check failure post-restore:** Keep recovered instance **offline** (`503`/unrouted); audit `pg_roles` (`rolbypassrls`) and `pg_policies` before re-testing.
