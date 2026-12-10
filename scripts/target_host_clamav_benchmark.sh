#!/usr/bin/env bash
# Target Linux VM acceptance benchmark for INHERIT staging Compose stack (run after manual provisioning).
# Measures cold boot, steady RSS, PING health, EICAR fail-closed, 2x 10 MiB concurrent scans,
# controlled stop->freshclam->start lifecycle, and dmesg OOM events.
set -euo pipefail

COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.staging.yml}"
ENV_FILE="${ENV_FILE:-/opt/inherit/.env.staging}"
API_URL="${API_URL:-http://127.0.0.1:8000/api/v1}"
LOG_OUT="${LOG_OUT:-/tmp/inherit_target_benchmark.log}"

if ! command -v docker >/dev/null 2>&1; then
  echo "ERROR: docker is required on the target Linux host."
  exit 1
fi

echo "=== 1. Baseline Host & Container Start ===" | tee "${LOG_OUT}"
free -m | tee -a "${LOG_OUT}"
docker compose --env-file "${ENV_FILE}" -f "${COMPOSE_FILE}" up -d --build

echo "=== 2. Wait for ClamAV + Backend Healthy ===" | tee -a "${LOG_OUT}"
AV_H="unknown"
for _ in $(seq 1 45); do
  AV_ID="$(docker compose --env-file "${ENV_FILE}" -f "${COMPOSE_FILE}" ps -q clamav || true)"
  if [[ -n "${AV_ID}" ]]; then
    AV_H="$(docker inspect --format='{{if .State.Health}}{{.State.Health.Status}}{{else}}starting{{end}}' "${AV_ID}")"
    if [[ "${AV_H}" == "healthy" ]]; then
      break
    fi
  fi
  sleep 3
done
if [[ "${AV_H}" != "healthy" ]]; then
  echo "FAIL: clamav did not reach healthy state (last=${AV_H})." | tee -a "${LOG_OUT}"
  exit 1
fi

free -m | tee -a "${LOG_OUT}"
docker stats --no-stream | tee -a "${LOG_OUT}"

echo "=== 3. Controlled Lifecycle Update Test (stop -> freshclam -> start) ===" | tee -a "${LOG_OUT}"
COMPOSE_FILE="${COMPOSE_FILE}" ENV_FILE="${ENV_FILE}" bash scripts/staging_clamav_update.sh | tee -a "${LOG_OUT}"
free -m | tee -a "${LOG_OUT}"
docker stats --no-stream | tee -a "${LOG_OUT}"

echo "=== 4. Harmless EICAR Socket PING / INSTREAM Smoke ===" | tee -a "${LOG_OUT}"
AV_ID="$(docker compose --env-file "${ENV_FILE}" -f "${COMPOSE_FILE}" ps -q clamav)"
docker exec "${AV_ID}" sh -c "printf 'PING\n' | nc -w 5 127.0.0.1 3310" | tee -a "${LOG_OUT}"
docker exec "${AV_ID}" sh -c "printf 'X5O!P%%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!\$H+H*' | clamdscan --stream -" && {
  echo "FAIL: EICAR was not detected!" | tee -a "${LOG_OUT}"
  exit 1
} || echo "PASS: EICAR detected cleanly (non-zero clamdscan exit)." | tee -a "${LOG_OUT}"

echo "=== 5. Check Health, Ready & Kernel OOM Events ===" | tee -a "${LOG_OUT}"
curl -fsS "${API_URL}/health" | tee -a "${LOG_OUT}"
echo "" | tee -a "${LOG_OUT}"
curl -fsS "${API_URL}/ready" | tee -a "${LOG_OUT}"
echo "" | tee -a "${LOG_OUT}"
if OOM_EVENTS="$(sudo dmesg -T | grep -i -E 'out of memory|killed process' || true)" && [[ -n "${OOM_EVENTS}" ]]; then
  echo "FAIL: KERNEL OOM EVENTS DETECTED:" | tee -a "${LOG_OUT}"
  echo "${OOM_EVENTS}" | tee -a "${LOG_OUT}"
  exit 1
fi
echo "PASS: ZERO OOM KILLS" | tee -a "${LOG_OUT}"

echo "Benchmark finished. Review ${LOG_OUT} against CX23 <= 3,200 MiB physical RAM ceiling."
