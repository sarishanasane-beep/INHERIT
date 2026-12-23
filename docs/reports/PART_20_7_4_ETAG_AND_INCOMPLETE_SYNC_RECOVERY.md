# INHERIT — Part 20.7.4: ETag-Aware Recovery of Incomplete GitHub Synchronization

**Date:** 2026-12-20  
**Repository:** `sarishanasane-beep/INHERIT` (branch `master`)  
**Migration required:** None (uses existing `RepositoryCommit.raw_metadata_json`)

## 1. Root Cause
1. Incomplete run `bc9e910b` (`partial=True`) still persisted `etag_commits` and `etag_pulls`.
2. Subsequent runs (`5c9a46b7`, `2f237b59`) sent those ETags, received HTTP **`304 Not Modified`** on `/commits` and `/pulls`, returned `commits=[]` and `partial=False`, and flipped `repo.connection_status` to green `synced`.
3. `sync_repository()` had no recovery path for already-stored incomplete commits (including legacy rows where `detail_complete` was unset) when the commit-list returned `304`.

## 2. Minimal Zero-Migration Fixes
- **`backend/app/integrations/github_public.py`:**
  - Added optional `pending_commit_shas: list[str] | None = None` to `sync_repository()`.
  - Added step `2b`: for any SHA in `pending_commit_shas` not already returned in `raw_commit_heads` and not in `known_shas`, fetches `/repos/{owner}/{repo}/commits/{sha}` directly (subject to `_budget_ok()`), builds a full `PublicCommitSummary` with `detail_complete` and `total_files_available`, and sets `partial=True` on any budget/HTTP failure.
- **`backend/app/services/github_sync_service.py`:**
  - Computes BOTH `known_commit_shas` (`detail_complete is True`) and `pending_commit_shas` (`detail_complete is not True` — including legacy unset/`NULL` rows) strictly scoped to `(organization_id, project_id, project_repository_id)`.
  - Persists `repo.etag_commits` and `repo.etag_pulls` **only** when `not payload.partial`.
  - Re-checks remaining incomplete commits after persisting; `effective_partial = payload.partial or remaining_incomplete > 0` governs `repo.connection_status`, `conn.status`, `run.status`, and cursor advancement (`if payload.commits and not effective_partial and not payload.not_modified:`).

## 3. Regression Tests Added (`backend/tests/test_github_etag_recovery.py`)
- `test_partial_sync_does_not_persist_etags`
- `test_304_with_legacy_incomplete_commit_recovers_and_marks_complete`
- `test_304_with_no_pending_work_is_clean_noop_success`

Combined with existing tests in `test_github_sync_budget.py`, `test_github_branch_not_found.py`, and `test_github_contribution_intelligence.py`.

## 4. Verification & Existing Data Integrity
- No `.env`, credentials, migrations, or Git commits/pushes were performed.
- No live GitHub API calls were executed in this task; live backfill of the remaining `16` commits on `sarishanasane-beep/INHERIT` happens on the user's next click of **Sync** in the UI (now that `pending_commit_shas` bypasses the `304` short-circuit).
