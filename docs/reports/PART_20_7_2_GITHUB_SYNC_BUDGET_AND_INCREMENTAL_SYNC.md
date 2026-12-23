# INHERIT — Part 20.7.2: GitHub Sync Byte-Budget & Incremental Sync Reliability Fix

**Date:** 2026-12-20  
**Repository:** `sarishanasane-beep/INHERIT` (branch `master`)

## 1. Exact Root Cause
1. **Tight `github_sync_max_total_bytes = 512_000` (500 KiB)** in `backend/app/core/config.py:78`. Large feature commits include full inline patches in GitHub's `/commits/{sha}` JSON response, exhausting 500 KiB after only ~2–3 commits (37 files).
2. **Duplicate budget warnings:** `_budget_ok()` in `github_public.py:436–450` appended `"Reached configured byte budget cap for single sync."` on *every* remaining loop iteration.
3. **No `known_commit_shas` skip on retries:** Retrying a partial sync re-downloaded full `/commits/{sha}` details for already-synchronized commits instead of advancing through the remaining commits.

## 2. Minimal Fixes Applied
- **`backend/app/core/config.py`:** Raised default `github_sync_max_total_bytes` conservatively from `512_000` to **`1_500_000`** (~1.5 MB, still strictly bounded within `le=5_000_000`). All other bounds unchanged (`max_commits=20`, `max_pulls=15`, `max_files_per_commit=40`, `max_diff_bytes_per_file=8_192`, `max_api_requests=45`, `max_duration_seconds=20.0`, `http_timeout_seconds=10.0`).
- **`backend/app/integrations/github_public.py`:**
  - Deduplicated budget warnings via `_warn_once()` so each cap warning appears **at most once**.
  - Added optional `known_commit_shas: set[str] | None = None` to `sync_repository()` to skip re-fetching `/commits/{sha}` detail JSON for already-synced commits.
- **`backend/app/services/github_sync_service.py`:**
  - Queries tenant-scoped `RepositoryCommit.sha` values where `changed_files_count > 0` and passes them as `known_commit_shas`.
  - Preserves existing `classification_tags_json`, `changed_files_count`, and `SourceRecordModel.content` when `existing_c is not None and not c_sum.files`.
- **`backend/tests/test_github_sync_budget.py`:** Added 3 regression tests for warning deduplication, incremental `known_commit_shas` retry advancement, and bounded default byte budget.

## 3. Partial-Commit Retry Correctness Review & Fix
Two subtle defects were caught during the partial-commit retry review:
1. **Using `changed_files_count > 0` as a completion proxy:** A 10-file commit capped/truncated to 4 files would have been added to `known_commit_shas` and permanently skipped on retry.
2. **Unconditional `sync_cursor_sha` advancement:** `execute_repository_sync()` updated `repo.sync_cursor_sha = payload.commits[0].sha` even when `payload.partial` was `True`.

**Smallest safe zero-migration fix:**
- Added `detail_complete: bool = False` and `total_files_available: int = 0` on `PublicCommitSummary` (`github_public.py`). `detail_complete` is `True` only when all available files were returned without capping, diff truncation, or HTTP/budget errors.
- Persisted `detail_complete` and `total_files_available` inside `RepositoryCommit.raw_metadata_json` (`github_sync_service.py`).
- Built `known_commit_shas` **only** from commits with `detail_complete is True` in `raw_metadata_json` (tenant-scoped).
- Guarded checkpoint advancement: `if payload.commits and not payload.partial: repo.sync_cursor_sha = payload.commits[0].sha`.
- Preserved existing `files`/`tags` whenever `existing_c is not None and not c_sum.files`.

## 4. Verification
Executed offline with mocked GitHub HTTP (zero live API calls):
- `backend/tests/test_github_sync_budget.py` + `test_github_branch_not_found.py` + `test_github_contribution_intelligence.py` → **`8 passed, 1 warning in 15.82s`** (`PYTEST_EXIT=0`).
  - Covers 10-file commit capped to 4 on sync 1 (`detail_complete=False`) followed by sync 2 fetching and storing all 10 (`detail_complete=True`).
  - Covers HTTP 500 interruption during commit detail preserving `sync_cursor_sha` and `detail_complete=False`.
- No `.env`, credentials, remotes, migrations, or Git history modified. Nothing staged, committed, or pushed.
*(Live UI re-sync confirmation pending user check in the INHERIT UI.)*
