# Post-Prompt 12.9 Report: Deterministic ClamAV Signal Test & Ubuntu CI Readiness

- **Date:** 2026-12-10
- **Repository:** `D:\Projects\INHERIT`
- **Branch:** `master`
- **Committed Baseline (`HEAD` and `origin/master`):** `eb81b2718d6c59ddef4487962163665205800589`
- **Status:** `READY FOR UBUNTU CI` (local changes uncommitted per Prompt 12.9 boundaries)

---

## 1. Why Prompt 12.8 Stalled & What Was Canceled

### GitHub Actions Run Root Cause (`assert rc_b == 2` -> `0 == 2`)
In `backend/tests/test_infrastructure_remediation.py`, the mock `docker` executable in `mock_bin` was previously written via `Path.write_text(...)` without `chmod(0o755)` (`0644` on Linux) and invoked with non-portable path handling. On Ubuntu GitHub Actions runners (`ubuntu-24.04`), `command -v docker` skips non-executable files and resolves `/usr/bin/docker`, running a real `freshclam` container against `docker.sock` (`exit 0`) instead of `mock_bin/docker`, ignoring `MOCK_WAS_RUNNING` and `MOCK_FRESHCLAM_EXIT=2`. A second latent Linux bug invoked `scripts/staging_clamav_update.sh` directly despite mode `100644` instead of invoking `"${bash_path}" "${script_posix}"`.

### Why Prompt 12.8 Local Experiments Stalled
Subsequent Prompt 12.8 experimentation attempted to validate POSIX `SIGINT` propagation across nested Windows Git Bash background jobs (`bash -c` vs `bash -m -c` on MSYS2). Under POSIX non-interactive `sh`/`bash`, backgrounded `cmd &` children inherit `SIG_IGN` for `SIGINT`, while `bash -m -c` in MSYS2 caused subprocess pipe/wait hangs when `sleep` remained open. Prompt 12.9 terminated those experiments:
- Confirmed `manage_task list` reported zero active background tasks.
- Confirmed zero lingering `bash`, `sleep`, `timeout`, or `sh` processes.
- Removed experimental Git Bash `SIGINT` workarounds and multi-iteration soak loops.

---

## 2. Final Signal & Lifecycle Contract (`scripts/staging_clamav_update.sh`)

| Scenario | Behavior | Exit Status |
| --- | --- | --- |
| Normal update & recovery | Updates signatures; recovers `clamav` only if running initially and waits until healthy | `0` |
| `SIGINT` during active update | `on_signal INT` sends `SIGTERM` to `CHILD_PID`; `cleanup_on_exit` recovers `clamav` if stopped by script | `130` |
| `SIGTERM` during active update | `on_signal TERM` sends `SIGTERM` to `CHILD_PID`; `cleanup_on_exit` recovers `clamav` if stopped by script | `143` |
| FreshClam failure | Preserves non-zero FreshClam status; recovers `clamav` if running initially | Non-zero (e.g., `2`) |
| FreshClam timeout | Bounded by `FRESHCLAM_TIMEOUT_SECONDS` and `FRESHCLAM_KILL_AFTER_SECONDS` | Non-zero (`124` / timeout code) |
| Scanner recovery failure | `wait_for_clamav_healthy` fails closed when recovery fails | `1` (non-zero) |
| Scanner initially stopped | Never starts `clamav` as a side effect | `0` (update status) |

### Confirmed Script Improvements Preserved
- Added `FRESHCLAM_KILL_AFTER_SECONDS="${FRESHCLAM_KILL_AFTER_SECONDS:-10}"`.
- Cleared traps (`trap - EXIT INT TERM`) at entry to `cleanup_on_exit()` to prevent re-entrant signal loops; waits briefly after `SIGTERM` to `CHILD_PID` and escalates to `SIGKILL` to prevent orphan children.
- `on_signal()` always sends `kill -TERM "${CHILD_PID}"` on both `INT` (`130`) and `TERM` (`143`) because POSIX non-interactive `&` children ignore `SIGINT`.
- Line endings verified as LF (`\n`).

---

## 3. Deterministic Mock Test & CI Changes

### `backend/tests/test_infrastructure_remediation.py`
- Writes LF-normalized `mock_bin/docker` via `write_bytes(...encode("utf-8"))`, applies `chmod(0o755)`, and asserts `os.access(docker_script, os.X_OK)`.
- Logs `MOCK_DOCKER_CALL:` and asserts it in `_run_update` and `_run_update_with_signal` so accidental fallback to system `/usr/bin/docker` fails loudly.
- Uses explicit readiness (`MOCK_READY_FILE`) and child PID (`MOCK_SLEEP_PID_FILE`) synchronization with strict outer timeouts and `_assert_no_orphan_pid` checks (replacing arbitrary sleeps).
- Separates test cases inside the ClamAV lifecycle harness:
  - **Case E:** Scanner initially stopped (`clamav` never started).
  - **Case C:** FreshClam exits non-zero (`exit 2`, `clamav` recovered and health-checked).
  - **Bounded timeout:** FreshClam exceeds timeout (`clamav` recovered).
  - **Case D:** Scanner recovery fails (`exit != 0`, fail-closed).
  - **Case A (`SIGTERM`):** Deterministic termination across Windows Git Bash and POSIX, `exit == 143`, `clamav` recovered, no orphan child.
  - **Case B (`SIGINT`):** Runs via `Popen(..., start_new_session=True)` on `os.name == "posix"` (Ubuntu CI) to verify `exit == 130`, `clamav` recovered, and no orphan child.

### `.github/workflows/ci.yml`
- Added `timeout-minutes: 15` on `backend-and-rls`.
- Added step `Verify ClamAV lifecycle script syntax and Ubuntu POSIX signal handling` (`timeout-minutes: 3`) executing `bash -n` across `scripts/*.sh` and `python -m pytest -v -s --tb=long backend/tests/test_infrastructure_remediation.py -k "clamav" 2>&1 | tee clamav-signal-test.log`.
- Added `clamav-signal-test.log` to failure diagnostic artifact upload paths.

---

## 4. Verification Results (Bounded Local Run Only)

| Check | Result | Duration | Notes |
| --- | --- | --- | --- |
| `bash -n` on shell scripts (`staging_backup.sh`, `staging_clamav_update.sh`, `target_host_clamav_benchmark.sh`) | Passed (`exit 0`) | <1s | Run under `C:\Program Files\Git\bin\bash.exe` |
| YAML syntax validation (4 files: `docker-compose.yml`, `docker-compose.staging.yml`, `.github/workflows/*.yml`) | Passed (`YAML_VALIDATION_OK 4`) | <1s | Python `yaml.safe_load` |
| Focused ClamAV pytest (`pytest -v -s backend/tests/test_infrastructure_remediation.py -k "clamav"`) | `3 passed, 6 deselected, 1 warning` (`exit 0`) | `12.65s` (pytest) / `13.86s` (wall) | `Case B (SIGINT)` gated to `os.name == "posix"` |
| Full backend pytest (`pytest -v -rs backend/tests`) | `54 passed, 1 skipped, 1 warning` (`exit 0`) | `70.71s` (pytest) / `71.83s` (wall) | Skipped: `test_live_postgresql_rls_non_superuser_isolation` (`TEST_DATABASE_URL` not set locally) |
| `git diff --check` | Passed (`exit 0`) | <1s | Clean whitespace / no conflict markers |
| Secret scan over `git diff` | Passed (`SECRET_SCAN_HITS=0`) | <1s | Regex check for key/token patterns |
| Orphan process check (`bash`, `sleep`, `timeout`, `sh`) | Passed (none running) | <1s | Verified clean process table |

### Platform & Remaining Limitations
- **Native Linux Validation:** **NOT RUN LOCALLY** (`wsl --status` confirmed WSL is unavailable on this Windows host; all local shell checks ran on Windows + Git Bash).
- **POSIX `Case B (SIGINT)`:** Skipped on `win32` because background Git Bash jobs lack native console `SIGINT` delivery; scheduled to run natively on `ubuntu-24.04` in GitHub Actions upon user-approved push.
- **Live PostgreSQL 16 RLS:** Skipped locally (`TEST_DATABASE_URL` not set); enforced on GitHub Actions CI via `INHERIT_REQUIRE_PG_RLS: "1"`.

---

## 5. Git State & Next Step

- **Working tree (`git status --short`) before report creation:**
  - `M .github/workflows/ci.yml`
  - `M backend/tests/test_infrastructure_remediation.py`
  - `M scripts/staging_clamav_update.sh`
- **Untracked deliverable added:** `docs/reports/POST_PROMPT_12_9_DETERMINISTIC_SIGNAL_TEST.md`
- **No commit, push, amend, deployment, or infrastructure provisioning was performed.**

**Verdict:** `READY FOR UBUNTU CI` — awaiting explicit user approval to commit and push these changes so GitHub Actions `ubuntu-24.04` validates `Case B (SIGINT)`, Linux `SIGTERM`, and live PostgreSQL 16 RLS end-to-end.
