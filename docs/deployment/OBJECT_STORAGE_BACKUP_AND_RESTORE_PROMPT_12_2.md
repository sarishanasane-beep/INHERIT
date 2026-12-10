# INHERIT — Object Storage, Encrypted Backups & Restore Validation (Prompt 12.2)

**Date:** 2026-12-10  
**Implementation Verified:** [storage.py](file:///D:/Projects/INHERIT/backend/app/integrations/storage.py), [backup_recovery.py](file:///D:/Projects/INHERIT/scripts/backup_recovery.py), [staging_backup.sh](file:///D:/Projects/INHERIT/scripts/staging_backup.sh), [verify_local_backup_restore.py](file:///D:/Projects/INHERIT/scripts/verify_local_backup_restore.py)

---

## 1. Storage Adapter Verification (`S3ObjectStorage`)

- **Organization Isolation:** Strict segment validation (`^[A-Za-z0-9._-]+$`) rejects URL-encoded slashes (`%2f`), encoded dots (`%2e`), `..`, and subpaths cleanly before building `<organization_id>/<storage_key>`.
- **Immutable Object Keys:** Every upload generates `uuid.uuid4() + ext`, preventing overwrites even without object-store bucket versioning.
- **No Public ACLs & Presigned URL Bounds:** Zero `ACL` parameters sent; presigned download URLs enforce `1 <= expires_in <= 300s`, server-side default `120s`, filename header sanitization, project RBAC, `scan_status == 'clean'`, and `scan_checksum == checksum`.
- **Prompt 12.2 Fixes:** Added `s3_access_key_id`/`s3_secret_access_key` Settings wiring and explicit `Config(signature_version="s3v4")` for Cloudflare R2 and Backblaze B2 compatibility, keeping `S3_KMS_KEY_ID=""` (`AES256`) since R2 rejects AWS KMS CMK profiles.

---

## 2. Recovery Architecture Options Compared (Cloudflare R2 Zero-Versioning Audit)

Official Cloudflare R2 docs confirm R2 supports core S3 APIs + transparent AES-256-GCM encryption **but does NOT support native S3 Bucket Versioning (`PutBucketVersioning` or delete markers)**. Therefore `delete_project_document` removes the R2 object permanently unless mitigated:

| Option | Active Bucket | Backup Destination | Monthly Free Allowance | Native Versioning | Blast Radius if Live Key Compromised | Operational Verdict |
|---|---|---|---|---|---|---|
| **A. R2 Live + Secondary Append-Only R2 Backup Bucket** | R2 `inherit-staging-docs` | R2 `inherit-staging-backups` (`rclone copy --ignore-existing`) | `10 GB` shared (`$0`) | App UUID keys + append-only bucket | **Mitigated ONLY with separate Object-Write-Only token for live vs backup** | **Lowest cost (`₹0`), selected for initial staging (`100–500` docs)** |
| **B. R2 Live + Backblaze B2 Backup** | R2 (`10 GB` free) | B2 (`10 GB` free, native versioning + Object Lock) | `10 GB` R2 + `10 GB` B2 (`$0`) | **Yes (B2 native)** | **Separate cloud vendor & separate credentials** | Strongest zero-cost multi-cloud recovery if user registers both |
| **C. Backblaze B2 Single Provider (w/ Native Versioning)** | B2 (`10 GB` free) | B2 snapshot + encrypted `pg_dump` | `10 GB` free, `3x` egress free | **Yes (Native B2 Versioning)** | Single vendor (keep separate DB dump key) | Simplest single-bucket native versioning option under ₹0–₹1,000 |
| **D. R2 Live + AWS S3 Backup** | R2 | AWS S3 Mumbai | S3 costs after `5 GB` / 12m free | Yes | Completely independent cloud account | Overkill for un-monetized staging |

**Critical Security Rule (`Principle 8`):** A second bucket inside the same account is **NOT** an independent backup if the server holds a global `Admin R/W` R2 token! Staging MUST configure:
1. Live backend/worker token: scoped strictly to `inherit-staging-docs` (`Object Read & Write`).
2. Cron backup token (`rclone_backups`): scoped strictly to `inherit-staging-backups` (`Object Write` only during daily backup; `Read` used ONLY from operator workstation during restore drills — never stored permanently with delete permissions on the backup destination!).
3. Encryption keys: `age` public key (`/opt/inherit/backup.pub`) on host; **private decryption key stored strictly OFFLINE**, never on the server or in R2.

---

## 3. Implemented Scripts & Disposable Recovery Validation

1. **Production Linux Cron Script ([scripts/staging_backup.sh](file:///D:/Projects/INHERIT/scripts/staging_backup.sh)):**
   - Runs off-peak (`03:00 IST`), executes `pg_dump --format=custom --no-owner --no-privileges`, records `sha256sum` raw & encrypted digests into JSON manifest, encrypts via `age -R`, uploads to `r2_backups:.../db/`, copies objects via `rclone copy ... --ignore-existing` (**never `--delete` or `rclone sync`**), prunes DB snapshots `> 30d`, redacts secrets from structured logs, and exits non-zero on failure.
2. **Cross-Platform Recovery Engine & Disposable Verification ([scripts/backup_recovery.py](file:///D:/Projects/INHERIT/scripts/backup_recovery.py), [scripts/verify_local_backup_restore.py](file:///D:/Projects/INHERIT/scripts/verify_local_backup_restore.py)):**
   - Verified locally using OpenSSL AES-256-CBC + PBKDF2 (`200,000` iterations, env-passed secret never exposed in argv/manifest) + `sqlite3.backup` + multi-org disposable data:
     - Database-only restore: **Verified (`PASSED`)**
     - Object-only restore: **Verified (`PASSED`)**
     - Full DB + Object restore with SHA-256 check & API download: **Verified (`PASSED`, `3,054 ms` in `verify_local_backup_restore.py`)**
     - Append-only backup survives live `DELETE /documents/{id}`: **Verified (`PASSED`)**
     - Cross-org isolation (`Org A` vs `Org B`) & infected/quarantined document blocking (`403`) after restore: **Verified (`PASSED`)**
     - Wrong passphrase rejection, missing object detection, corrupt object SHA-256 rejection, interrupted replication idempotent resume, duplicate backup idempotency, and DB retention pruning: **Verified (`PASSED`)**

---

## 4. Documented Staging Recovery Objectives (RPO & RTO)

- **Staging RPO (Daily `03:00 IST` cron):** **`<= 24 hours`** for metadata/database; near-real-time until next deletion for active immutable R2 objects. *(vs `<= 1 hour` production target requiring paid managed WAL/PITR).*
- **Staging RTO:** **`~30–60 minutes`** (Provision fresh PG 16 / DB -> decrypt `.dump.age` offline -> `pg_restore` -> run `rclone copy` back if needed -> verify RLS & `/api/v1/ready`).
- **Remaining External Verification:** Executing the live `pg_dump --format=custom` + `age` + `rclone` restore drill against a real Supabase Free project + real R2/B2 buckets (`Not tested — external provisioning required`).
