#!/usr/bin/env bash
# Controlled off-peak ClamAV signature update lifecycle (recommended 03:15 IST / 21:45 UTC).
# Stops a running clamd container before running freshclam (with TestDatabases yes intact)
# so clamd + freshclam memory never overlap on a 4 GB CX23 host.
# Never blindly starts a scanner that was already intentionally stopped beforehand, recovers a
# previously running scanner on update failure/timeout/signal, and preserves non-zero failure codes.
set -euo pipefail

COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.staging.yml}"
ENV_FILE="${ENV_FILE:-/opt/inherit/.env.staging}"
FRESHCLAM_TIMEOUT_SECONDS="${FRESHCLAM_TIMEOUT_SECONDS:-180}"
FRESHCLAM_KILL_AFTER_SECONDS="${FRESHCLAM_KILL_AFTER_SECONDS:-10}"
HEALTH_WAIT_ITERATIONS="${HEALTH_WAIT_ITERATIONS:-30}"

log_json() {
  local level="$1"
  local msg="$2"
  printf '{"timestamp":"%s","level":"%s","service":"inherit-clamav-update","message":"%s"}\n' \
    "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$level" "$msg"
}

compose_cmd() {
  docker compose --env-file "${ENV_FILE}" -f "${COMPOSE_FILE}" "$@"
}

if ! command -v docker >/dev/null 2>&1; then
  log_json "ERROR" "clamav_update_missing_docker"
  exit 1
fi
if ! command -v timeout >/dev/null 2>&1; then
  log_json "ERROR" "clamav_update_missing_timeout"
  exit 1
fi
if [[ ! -r "${COMPOSE_FILE}" ]]; then
  log_json "ERROR" "clamav_update_missing_compose_file"
  exit 1
fi
if [[ ! -r "${ENV_FILE}" ]]; then
  log_json "ERROR" "clamav_update_missing_env_file"
  exit 1
fi

wait_for_clamav_healthy() {
  local cid status
  for _ in $(seq 1 "${HEALTH_WAIT_ITERATIONS}"); do
    cid="$(compose_cmd ps -q clamav || true)"
    if [[ -n "${cid}" ]]; then
      status="$(docker inspect --format='{{if .State.Health}}{{.State.Health.Status}}{{else}}{{if .State.Running}}running{{else}}stopped{{end}}{{end}}' "${cid}" 2>/dev/null || echo "unknown")"
      if [[ "${status}" == "healthy" ]]; then
        return 0
      fi
    fi
    sleep 2
  done
  return 1
}

WAS_RUNNING=false
STOPPED_BY_SCRIPT=false
RECOVERY_NEEDED=false
FINAL_EXIT=0
CHILD_PID=""

cleanup_on_exit() {
  local rc="$?"
  trap - EXIT INT TERM
  if [[ "${FINAL_EXIT}" -eq 0 && "${rc}" -ne 0 ]]; then
    FINAL_EXIT="${rc}"
  fi
  if [[ -n "${CHILD_PID}" ]] && kill -0 "${CHILD_PID}" >/dev/null 2>&1; then
    kill -TERM "${CHILD_PID}" >/dev/null 2>&1 || true
    for _ in 1 2 3 4 5; do
      if ! kill -0 "${CHILD_PID}" >/dev/null 2>&1; then
        break
      fi
      sleep 0.2
    done
    if kill -0 "${CHILD_PID}" >/dev/null 2>&1; then
      kill -KILL "${CHILD_PID}" >/dev/null 2>&1 || true
    fi
    wait "${CHILD_PID}" >/dev/null 2>&1 || true
    CHILD_PID=""
  fi
  if [[ "${RECOVERY_NEEDED}" == "true" && "${STOPPED_BY_SCRIPT}" == "true" ]]; then
    log_json "WARN" "clamav_attempting_recovery_start"
    if compose_cmd up -d clamav >/dev/null 2>&1 && wait_for_clamav_healthy; then
      if [[ "${FINAL_EXIT}" -ne 0 ]]; then
        log_json "WARN" "clamav_recovered_with_prior_db"
      fi
    else
      log_json "ERROR" "clamav_recovery_health_failed"
      FINAL_EXIT=1
    fi
  fi
  exit "${FINAL_EXIT}"
}

on_signal() {
  local sig="$1"
  local code=143
  if [[ "${sig}" == "INT" ]]; then
    code=130
  fi
  log_json "ERROR" "clamav_update_interrupted_by_signal"
  FINAL_EXIT="${code}"
  if [[ -n "${CHILD_PID}" ]] && kill -0 "${CHILD_PID}" >/dev/null 2>&1; then
    # Use SIGTERM even on SIGINT: POSIX ignores SIGINT on non-interactive '&' children,
    # whereas SIGTERM allows timeout + docker compose to clean up child processes cleanly.
    kill -TERM "${CHILD_PID}" >/dev/null 2>&1 || true
  fi
  exit "${code}"
}

trap cleanup_on_exit EXIT
trap 'on_signal INT' INT
trap 'on_signal TERM' TERM

log_json "INFO" "clamav_update_started"

# 1. Inspect existing container state BEFORE stopping so we never blindly start an already-stopped scanner
AV_CID="$(compose_cmd ps -q clamav || true)"
if [[ -n "${AV_CID}" ]]; then
  RUNNING_STATE="$(docker inspect --format='{{.State.Running}}' "${AV_CID}" 2>/dev/null || echo "false")"
  if [[ "${RUNNING_STATE}" == "true" ]]; then
    WAS_RUNNING=true
  fi
fi

if [[ "${WAS_RUNNING}" == "true" ]]; then
  RECOVERY_NEEDED=true
  if ! compose_cmd stop clamav; then
    log_json "ERROR" "clamav_stop_failed"
    FINAL_EXIT=1
    exit 1
  fi
  STOPPED_BY_SCRIPT=true
else
  log_json "INFO" "clamav_was_already_stopped"
fi

# 2. Run bounded-timeout one-shot freshclam updating persistent inherit_clamav_db volume
set +e
timeout -k "${FRESHCLAM_KILL_AFTER_SECONDS}" "${FRESHCLAM_TIMEOUT_SECONDS}" \
  docker compose --env-file "${ENV_FILE}" -f "${COMPOSE_FILE}" run --rm --no-deps \
  -e CLAMAV_NO_FRESHCLAMD=false \
  --entrypoint freshclam \
  clamav --config-file=/etc/clamav/freshclam.conf &
CHILD_PID=$!
wait "${CHILD_PID}"
FC_EXIT=$?
CHILD_PID=""
set -e

if [[ "${FC_EXIT}" -ne 0 ]]; then
  if [[ "${FC_EXIT}" -eq 124 ]]; then
    log_json "ERROR" "clamav_freshclam_timed_out"
  else
    log_json "ERROR" "clamav_freshclam_failed"
  fi
  FINAL_EXIT="${FC_EXIT}"
  exit "${FC_EXIT}"
fi

# 3. Validate non-empty signature database files exist on persistent volume
if ! compose_cmd run --rm --no-deps --entrypoint sh clamav -c \
  'test -s /var/lib/clamav/main.cvd -o -s /var/lib/clamav/main.cld && (test -s /var/lib/clamav/daily.cvd -o -s /var/lib/clamav/daily.cld)'; then
  log_json "ERROR" "clamav_signature_db_missing_or_empty"
  FINAL_EXIT=1
  exit 1
fi

# 4. Restart scanner ONLY if it was running before the update began, and verify health (PING -> PONG)
if [[ "${WAS_RUNNING}" == "true" ]]; then
  if ! compose_cmd up -d clamav; then
    log_json "ERROR" "clamav_start_failed"
    FINAL_EXIT=1
    exit 1
  fi
  STOPPED_BY_SCRIPT=false
  RECOVERY_NEEDED=false
  if ! wait_for_clamav_healthy; then
    log_json "ERROR" "clamav_update_health_timeout"
    FINAL_EXIT=1
    exit 1
  fi
fi

log_json "INFO" "clamav_update_succeeded"
exit 0
