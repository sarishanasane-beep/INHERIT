#!/usr/bin/env bash
# Daily automated off-peak backup for INHERIT staging (recommended 03:00 IST / 21:30 UTC).
# Secrets must come exclusively from root/operator-only environment / files; never printed in logs.
set -euo pipefail

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
WORK_DIR="/tmp/inherit_backup_${STAMP}"
BACKUP_PUB_KEY="${BACKUP_PUB_KEY:-/opt/inherit/backup.pub}"
BACKUP_REMOTE_DB="${BACKUP_REMOTE_DB:-r2_backups:inherit-staging-backups/db}"
BACKUP_REMOTE_OBJS="${BACKUP_REMOTE_OBJS:-r2_backups:inherit-staging-backups/objects}"
LIVE_REMOTE_OBJS="${LIVE_REMOTE_OBJS:-r2_live:inherit-staging-docs}"
RETENTION_DAYS="${RETENTION_DAYS:-30d}"

LIVE_OBJS_NORM="${LIVE_REMOTE_OBJS%/}"
BACKUP_OBJS_NORM="${BACKUP_REMOTE_OBJS%/}"
BACKUP_DB_NORM="${BACKUP_REMOTE_DB%/}"

log_json() {
  local level="$1"
  local msg="$2"
  printf '{"timestamp":"%s","level":"%s","service":"inherit-backup","message":"%s","stamp":"%s"}\n' \
    "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$level" "$msg" "$STAMP"
}

cleanup() {
  unset PGPASSWORD || true
  rm -rf "${WORK_DIR}"
}
trap cleanup EXIT

if [[ "${LIVE_OBJS_NORM}" == "${BACKUP_OBJS_NORM}" || "${BACKUP_DB_NORM}" == "${LIVE_OBJS_NORM}" || "${BACKUP_DB_NORM}" == "${BACKUP_OBJS_NORM}" ]]; then
  log_json "ERROR" "backup_failed_non_isolated_bucket"
  exit 1
fi

if [[ -z "${PGHOST:-}" || -z "${PGUSER:-}" || -z "${PGDATABASE:-}" || -z "${PGPASSWORD:-}" ]]; then
  log_json "ERROR" "backup_failed_missing_pg_env"
  exit 1
fi
export PGSSLMODE="${PGSSLMODE:-require}"
export PGPORT="${PGPORT:-5432}"
if [[ ! -r "${BACKUP_PUB_KEY}" ]]; then
  log_json "ERROR" "backup_failed_missing_public_key"
  exit 1
fi

mkdir -p "${WORK_DIR}"
chmod 700 "${WORK_DIR}"

RAW_DUMP="${WORK_DIR}/inherit_${STAMP}.dump"
ENC_DUMP="${WORK_DIR}/inherit_${STAMP}.dump.age"
MANIFEST="${WORK_DIR}/inherit_${STAMP}.manifest.json"

log_json "INFO" "backup_started"

# 1. Logical custom-format PostgreSQL dump via Supavisor Session Mode (credentials via libpq env, never argv)
if ! pg_dump -h "${PGHOST}" -p "${PGPORT}" -U "${PGUSER}" -d "${PGDATABASE}" --format=custom --no-owner --no-privileges -f "${RAW_DUMP}"; then
  log_json "ERROR" "backup_failed_pg_dump"
  exit 1
fi

RAW_SHA="$(sha256sum "${RAW_DUMP}" | awk '{print $1}')"
RAW_BYTES="$(wc -c < "${RAW_DUMP}" | tr -d ' ')"
if [[ "${RAW_BYTES}" -le 0 ]]; then
  log_json "ERROR" "backup_failed_empty_dump"
  exit 1
fi

# 2. Encrypt with offline-held age public key (private key NEVER on host or bucket)
if ! age -R "${BACKUP_PUB_KEY}" -o "${ENC_DUMP}" "${RAW_DUMP}"; then
  log_json "ERROR" "backup_failed_encryption"
  exit 1
fi
rm -f "${RAW_DUMP}"

ENC_SHA="$(sha256sum "${ENC_DUMP}" | awk '{print $1}')"
ENC_BYTES="$(wc -c < "${ENC_DUMP}" | tr -d ' ')"
if [[ "${ENC_BYTES}" -le 0 ]]; then
  log_json "ERROR" "backup_failed_empty_encrypted_archive"
  exit 1
fi

cat > "${MANIFEST}" <<EOF
{
  "timestamp": "${STAMP}",
  "db_artifact": "inherit_${STAMP}.dump.age",
  "raw_sha256": "${RAW_SHA}",
  "raw_bytes": ${RAW_BYTES},
  "encrypted_sha256": "${ENC_SHA}",
  "encrypted_bytes": ${ENC_BYTES}
}
EOF

# 3. Upload encrypted DB archive first (manifest stays unpublished until object replication also succeeds)
if ! rclone copyto "${ENC_DUMP}" "${BACKUP_DB_NORM}/inherit_${STAMP}.dump.age"; then
  log_json "ERROR" "backup_failed_db_upload"
  exit 1
fi

# 4. Append-only object mirror (CRITICAL: never pass --delete, preserving deleted files!)
if ! rclone copy "${LIVE_OBJS_NORM}/" "${BACKUP_OBJS_NORM}/" --ignore-existing; then
  log_json "ERROR" "backup_failed_object_replication"
  exit 1
fi

# 5. Publish manifest ONLY after both encrypted DB archive and object replication succeed
if ! rclone copyto "${MANIFEST}" "${BACKUP_DB_NORM}/inherit_${STAMP}.manifest.json"; then
  log_json "ERROR" "backup_failed_manifest_upload"
  exit 1
fi

# 6. Enforce DB archive retention strictly on timestamped DB archives after confirmed full backup
# Never prune if <= 1 DB archive exists so retention cannot erase the sole recoverable backup.
ARCHIVE_COUNT="$(rclone lsf "${BACKUP_DB_NORM}" --include "inherit_*.dump.age" | wc -l | tr -d ' ')"
if [[ "${ARCHIVE_COUNT}" -gt 1 ]]; then
  rclone delete "${BACKUP_DB_NORM}" --include "inherit_*.dump.age" --include "inherit_*.manifest.json" --min-age "${RETENTION_DAYS}" || log_json "WARN" "backup_retention_prune_warning"
fi

log_json "INFO" "backup_succeeded"
