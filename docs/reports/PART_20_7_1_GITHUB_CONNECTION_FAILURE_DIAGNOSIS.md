# INHERIT — Part 20.7.1: GitHub Repository Connection Failure Diagnosis

**Date:** 2026-12-20  
**Repository:** `sarishanasane-beep/INHERIT` (`https://github.com/sarishanasane-beep/INHERIT`)

## 1. Exact Root Cause
**Branch mismatch (`main` vs. `master`) masked by a generic 404 error message.**

- The repository **exists**, **is public** (`private: False`), and **is accessible without authentication** (`HTTP 200`).
- Its actual GitHub default branch is **`master`** — branch **`main` does not exist** (`HTTP 404`).
- `GithubIntelligencePanel.tsx` (`lines 25, 109`) and `connect_project_github_repository()` (`github_sync_service.py:113,136`) both default the branch to **`"main"`**.
- `sync_repository()` (`github_public.py:458–488`) fetched repo metadata successfully (`HTTP 200`, `default_branch="master"`), then requested `/commits?sha=main` (`HTTP 404`).
- `_safe_request()` (`github_public.py:322–323`) mapped *every* HTTP 404 to `"Public GitHub repository or resource was not found."` — misleadingly presenting a missing branch as a missing repository.

## 2. Live Unauthenticated GitHub API Evidence
| Endpoint | HTTP Status | Key Response |
|---|---:|---|
| `GET /repos/sarishanasane-beep/INHERIT` | **`200`** | `full_name=sarishanasane-beep/INHERIT`, `private=False`, **`default_branch=master`** |
| `GET /repos/sarishanasane-beep/INHERIT/branches/main` | **`404`** | Not Found |
| `GET /repos/sarishanasane-beep/INHERIT/branches/master` | **`200`** | `name=master` |
| `GET /repos/sarishanasane-beep/INHERIT/commits?sha=main&per_page=1` | **`404`** | Not Found *(exact failing request)* |
| `GET /repos/sarishanasane-beep/INHERIT/commits?sha=master&per_page=1` | **`200`** | `sha=6afdf4e710031408b417e938ef788c05f0efce46` |

## 3. Minimal Fix Applied
1. **`backend/app/integrations/github_public.py`** — Track `actual_default_branch` separately from the caller-supplied `branch`; when the initial `/commits?sha=<branch>` call returns `404`, raise `AppError("branch_not_found", "Branch '<branch>' was not found on public repository '<full_name>'. Repository default branch is '<actual_default_branch>'.", 404)` instead of the generic `repo_not_found`.
2. **`backend/tests/test_github_branch_not_found.py`** — Added regression test reproducing the exact `sarishanasane-beep/INHERIT` `main` vs. `master` 404 failure.

## 4. How to Reconnect in the INHERIT UI
Change the **Branch** field from `main` to **`master`** for `https://github.com/sarishanasane-beep/INHERIT`, reconnect/save, and click **Sync**.
*(No `.env`, credentials, Git history, or GitHub repository settings were modified.)*
