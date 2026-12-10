# Prompt 12.10 Final Pre-Commit Audit & Release Gate

- **Date:** 2026-12-10
- **Repository:** `D:\Projects\INHERIT`
- **Branch:** `master` (`master...origin/master`)
- **Local `HEAD` & `origin/master`:** `eb81b2718d6c59ddef4487962163665205800589`
- **Audit Verdict:** `READY FOR COMMIT APPROVAL`

---

## 1. Repository Baseline & Working-Tree State

- **`git status --short --branch`:** `## master...origin/master`
- **`git rev-parse HEAD`:** `eb81b2718d6c59ddef4487962163665205800589`
- **`git rev-parse origin/master`:** `eb81b2718d6c59ddef4487962163665205800589`
- **`git diff --name-only`:**
  1. `.github/workflows/ci.yml` (`+8` lines)
  2. `backend/tests/test_infrastructure_remediation.py` (`+216` / `-59` net in `git diff --stat`: `3 files changed, 182 insertions(+), 59 deletions(-)`)
  3. `scripts/staging_clamav_update.sh` (`17` line diff in `git diff --stat`)
- **`git ls-files --others --exclude-standard`:**
  4. `docs/reports/POST_PROMPT_12_9_DETERMINISTIC_SIGNAL_TEST.md`
- **`git diff --check`:** Exited `0` (clean whitespace, no conflict markers; Git CRLF autocrlf warnings only because these files use LF).
- **Scope confirmation:** Only the four intended Prompt 12.9 paths are modified or untracked; no unrelated edits or stray files exist, and no commit, push, amend, reset, deployment, or provisioning occurred.

---

## 2. Review Findings by File (No Concrete Defects Requiring Code Changes)

### A. `scripts/staging_clamav_update.sh` (189 lines, complete file inspected)
- **Exit contract & state preservation:**
  - Normal update and recovery returns `0` (`line 189`).
  - `SIGINT` (`on_signal INT`) sets `FINAL_EXIT=130`, sends `SIGTERM` to `CHILD_PID`, and exits `130`; `TERM` (`on_signal TERM`) exits `143` (`lines 98–112`).
  - FreshClam failure (`lines 154–162`) preserves `FC_EXIT` (and logs `clamav_freshclam_timed_out` when `FC_EXIT == 124`).
  - Recovery/restart failure (`lines 86–93`, `174–185`) sets `FINAL_EXIT=1` and exits non-zero (fail-closed).
  - Initially stopped scanner (`WAS_RUNNING=false`, `STOPPED_BY_SCRIPT=false`, `lines 58–60, 121–139, 173–186`) is never started on success, failure, or signal exit.
  - Database validation (`lines 165–170`) checks for non-empty `main.cvd`/`main.cld` and `daily.cvd`/`daily.cld` while `clamd` remains stopped, preventing partial-database reloads.
- **Traps & child cleanup:** `cleanup_on_exit()` clears traps (`trap - EXIT INT TERM`, `line 66`) to prevent re-entrant loops, sends `SIGTERM` then waits up to `1.0s` before `SIGKILL` escalation and `wait "${CHILD_PID}"` (`lines 70–83`).
- **Non-blocking operational observations:**
  1. *Zombie polling on POSIX:* When a child has already terminated as an unreaped zombie before `cleanup_on_exit` runs, `kill -0 "${CHILD_PID}"` still returns `0` until `wait`, adding up to `1.0s` (`5 x 0.2s`) before `wait "${CHILD_PID}"` reaps it (`lines 70–83`). Correctness and exit codes are unaffected.
  2. *Docker daemon stop vs `timeout` escalation:* `timeout -k "${FRESHCLAM_KILL_AFTER_SECONDS}"` defaults to `10s`, whereas `cleanup_on_exit` escalates to `SIGKILL` on `CHILD_PID` (`timeout`) after `1.0s` (`lines 12, 72–80, 143`). On a real host, killing the `timeout` CLI wrapper at `1.0s` does not guarantee immediate container termination inside `dockerd` if `docker compose run --rm` cleanup lags behind `up -d clamav`.
  3. *Micro-window between `compose_cmd stop clamav` (`line 131`) and `STOPPED_BY_SCRIPT=true` (`line 136`):* Standard sequential bash state tracking; no code defect.

### B. `backend/tests/test_infrastructure_remediation.py` (`lines 1100–1392` inspected)
- **Mock hygiene & shadowing protection:** `mock_bin/docker` is written with LF endings, `chmod(0o755)`, checked with `os.access(..., os.X_OK)`, and verified on every invocation via `assert "MOCK_DOCKER_CALL:" in calls_log` (`lines 1228–1230, 1261, 1337`).
- **Synchronization, timeouts & cleanup:**
  - Startup uses explicit readiness markers (`MOCK_READY_FILE`) instead of fixed startup sleeps (`lines 1207–1209, 1301–1306, 1320–1321`).
  - All subprocesses have bounded timeouts (`15s` in `_run_update` / Windows wrapper, `5s` readiness + `10s` communicate + `kill`/`5s` fallback in POSIX `Popen`).
  - `_assert_no_orphan_pid` checks only the exact child `$SPID` recorded in `MOCK_SLEEP_PID_FILE` (`lines 1214, 1232–1237`).
  - `Case E` (stopped stays stopped, `0`), `Case C` (FreshClam `2` + recovery, `2`), `Timeout` (`124` + no orphan), `Case D` (unhealthy recovery fail-closed, `1`), and `Case A` (`SIGTERM` -> `143` + recovery + no orphan) run across platforms; `Case B` (`SIGINT` -> `130` + recovery + no orphan) runs exclusively under `os.name == "posix"` with `start_new_session=True` (`lines 1289–1314, 1340–1392`), avoiding false Windows Git Bash representation.
- **Non-blocking test observations:**
  1. In `mock_bin/docker`, `MOCK_READY_FILE` is created at `line 1208` just before spawning `sleep` and setting `trap` at `lines 1211–1217`; with `50ms` polling this microsecond gap is practically unreachable.
  2. In the POSIX `Popen` timeout fallback (`lines 1311–1314`), `proc.kill()` sends `SIGKILL` (bounded by `MOCK_FRESHCLAM_SLEEP=15`).
  3. `_assert_no_orphan_pid` relies on fast builtin `kill -0` return without a `timeout=` argument on `subprocess.run`.

### C. `.github/workflows/ci.yml` (132 lines, complete file inspected)
- YAML parses cleanly and preserves all three existing jobs: `backend-and-rls` (`postgres:16`, `INHERIT_REQUIRE_PG_RLS: "1"`, Alembic, idempotent seed, PG role check, full pytest, Phase 0 spike), `frontend`, and `playwright-e2e`.
- Adds `timeout-minutes: 15` on `backend-and-rls` (`line 11`) and step `Verify ClamAV lifecycle script syntax and Ubuntu POSIX signal handling` (`timeout-minutes: 3`, `lines 56–61`).
- `set -o pipefail` guarantees non-zero `pytest` status propagates through `tee clamav-signal-test.log`, and `clamav-signal-test.log` matches the path listed under `Upload backend failure diagnostics` (`if: failure()`, `lines 66–78`).
- No secrets printed; no deployment or provisioning steps added.

### D. `docs/reports/POST_PROMPT_12_9_DETERMINISTIC_SIGNAL_TEST.md` (93 lines inspected)
- Matches commit baseline, signal contract, changes, and verification results accurately (`line 60` informally summarizes the three explicit `scripts/*.sh` files in `ci.yml`, which equal the complete set of `.sh` scripts in `scripts/`).

---

## 3. Verification Execution Log (Fresh Audit Run)

| # | Command / Check | Result | Exit Code | Notes |
| --- | --- | --- | --- | --- |
| 1 | `Get-ChildItem scripts\*.sh` + `& "C:\Program Files\Git\bin\bash.exe" -n scripts/staging_backup.sh scripts/staging_clamav_update.sh scripts/target_host_clamav_benchmark.sh` | Passed | `0` | All 3 `.sh` scripts in `scripts/` passed syntax check |
| 2 | `.\.venv\Scripts\python.exe -c "import yaml, glob; ..."` across `docker-compose.yml`, `docker-compose.staging.yml`, `.github/workflows/*.yml` | Passed (`4` files valid) | `0` | Validated `ci.yml` and `staging-deploy.yml` |
| 3 | `.\.venv\Scripts\python.exe -m pytest -v -s backend/tests/test_infrastructure_remediation.py -k "clamav"` | `3 passed, 6 deselected, 1 warning` | `0` | `13.66s` pytest (`15.47s` wall); `Case B (SIGINT)` skipped on `win32` |
| 4 | `.\.venv\Scripts\python.exe -m pytest -v -rs --tb=short backend/tests` | `54 passed, 1 skipped, 1 warning` | `0` | `71.04s` pytest (`72.43s` wall); skipped: `test_live_postgresql_rls_non_superuser_isolation` (`TEST_DATABASE_URL` unset) |
| 5 | `git diff --check` | Passed | `0` | No whitespace or conflict errors |
| 6 | Secret regex scan over `git diff` and all 4 modified/new paths | Passed (`SECRET_SCAN_HITS=0`) | `0` | AWS/GitHub/Bearer/private-key patterns checked |
| 7 | `Get-Process` check for `bash`, `sleep`, `timeout`, `sh` after tests | Passed (`PROCESS_LEAKS_FOUND=0`) | `0` | Zero orphan processes remaining |

---

## 4. Security, Reliability & Remaining Limitations

- **Security & fail-closed posture:** Quarantined/unhealthy recovery states remain fail-closed (`FINAL_EXIT=1`), `INHERIT_REQUIRE_PG_RLS: "1"` and `FORCE ROW LEVEL SECURITY` CI enforcement remain intact, and no credentials or real tokens appear in any change.
- **Outstanding validation limitations (MUST NOT BE CLAIMED PASSED YET):**
  1. **Native Ubuntu POSIX signal behavior (`Case B SIGINT` -> `130`, Linux `SIGTERM` -> `143`):** **NOT YET VERIFIED ON LINUX.** Local host is Windows without WSL; CI verification on `ubuntu-24.04` runs only after commit + user-approved push.
  2. **Live PostgreSQL 16 RLS under `NOBYPASSRLS` role:** **NOT RUN IN THIS AUDIT** (`TEST_DATABASE_URL` unset locally; `test_live_postgresql_rls_non_superuser_isolation` skipped in local full suite). Still enforced in GitHub Actions `backend-and-rls`.
  3. **Actual staging-host Docker + `clamd`/`freshclam` validation:** Separate, unprovisioned, and unauthorized in this milestone.

---

## 5. Final Verdict

**Verdict:** `READY FOR COMMIT APPROVAL`

All four Prompt 12.9 paths (`ci.yml`, `test_infrastructure_remediation.py`, `staging_clamav_update.sh`, and `POST_PROMPT_12_9_DETERMINISTIC_SIGNAL_TEST.md`) are strictly in scope, clean, secret-free, and verified locally. The changes are safe to submit for explicit user commit (and subsequent push to trigger Ubuntu CI for Linux signal and PostgreSQL 16 RLS verification).
