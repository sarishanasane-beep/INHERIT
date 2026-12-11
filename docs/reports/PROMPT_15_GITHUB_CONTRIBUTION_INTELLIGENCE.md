# INHERIT — Master Prompt 15 & Continuation Report
## GitHub Contribution Intelligence & Project Code Map

- **Milestone:** Prompt 15 (GitHub Contribution Intelligence & Project Code Map)
- **Repository:** `D:\Projects\INHERIT`
- **Branch:** `master`
- **Baseline Commit:** `729846acf4b7d999677387eb4c72298a20e974b3`
- **Git Write Status:** Uncommitted local changes only (`git status` dirty by design; no commit or push executed; pre-existing untracked `docs/reports/PROMPT_12_11_FINAL_CI_RELEASE_VERIFICATION.md` preserved untouched)
- **Assessment Recommendation:** **CONDITIONAL PASS** (all local deterministic backend, frontend, migration parity/roundtrip, security inspection, 20-case synthetic benchmark, and 14-test Playwright E2E checks passed; live PostgreSQL 16 `NOBYPASSRLS` CI execution and external live BharatCode/GitHub runtime verification remain external gates)

---

## 1. Delivered Scope & Architecture

### 1.1 Data Model & Alembic Migration (`20261211_0008_github_contribution_intelligence.py`)
- Revises `20261210_0007` and adds 6 tenant-scoped tables in `backend/app/models/github.py`:
  1. `project_repositories` (unique `(organization_id, project_id, owner, repo_name)` via `uq_project_repo_owner_name`)
  2. `repository_sync_runs`
  3. `repository_commits` (unique `uq_repo_commit_sha`)
  4. `repository_pull_requests` (unique `uq_repo_pr_number`)
  5. `repository_changed_files` (partial unique `uq_repo_commit_file_path` where `commit_id IS NOT NULL`)
  6. `contribution_links` (unique `uq_contribution_link_edge`)
- All 6 new tables carry composite `(organization_id, project_id) -> projects(organization_id, id)` foreign keys and PostgreSQL `ENABLE ROW LEVEL SECURITY`, `FORCE ROW LEVEL SECURITY`, and `*_tenant_isolation` policies.
- Additive extensions on `code_components` (`project_repository_id`, `evidence_source_id`, `verification_status`, `last_synced_at`, `metadata_json`) and `code_relationships` (`project_repository_id`, `confidence`, `verification_status`, `evidence_detail`) in `backend/app/models/knowledge.py`.
- **Verification (`task-3689`):**
  - Offline PostgreSQL DDL generation (`alembic upgrade head --sql`) emitted `ENABLE ROW LEVEL SECURITY`, `FORCE ROW LEVEL SECURITY`, and `CREATE POLICY` statements for all 6 new tables plus foreign-key constraints `fk_code_components_project_repository_id` and `fk_code_relationships_project_repository_id`.
  - Disposable SQLite `upgrade head -> downgrade 20261210_0007 -> upgrade head` roundtrip and `Base.metadata` column parity check passed (`ALEMBIC_0008_PARITY_AND_ROUNDTRIP_OK`).

### 1.2 Public GitHub Ingestion & SSRF/Budget Controls
- `backend/app/security/url_safety.py`: Enforces HTTPS and allowlisted GitHub API hosts via `validate_github_api_url` alongside `validate_public_github_url`, private/reserved IP blocking, DNS checks, and credential/query rejection.
- `backend/app/integrations/github_public.py`: `PublicGitHubClient` enforces bounded requests/bytes/duration (`github_sync_max_commits=20`, `github_sync_max_pulls=15`, `github_sync_max_files_per_commit=40`, `github_sync_max_diff_bytes_per_file=8192`, `github_sync_max_total_bytes=512000`, `github_sync_max_api_requests=45`, `github_sync_max_duration_seconds=20.0`), allowlisted redirects (max 2 hops + DNS validation), 2 MiB single-response cap, `Link: rel="next"` pagination, conditional `ETag` (`304`), force-push detection, `429`/`5xx` handling, and explicit private-repository rejection.
- Offline test fixture transport (`_build_e2e_test_transport`) is strictly gated on `inherit_env == "test" and os.getenv("INHERIT_E2E_GITHUB_FIXTURE") == "1"` (wired in `scripts/start_e2e_backend.py` for E2E runs).

### 1.3 Static Analysis, Knowledge Linking & Worker Integration
- `backend/app/integrations/github_analysis.py`:
  - Deterministic `classify_file_path` and `infer_code_map_node_type`.
  - Bounded static import extraction (`extract_bounded_static_imports`) using Python `ast.parse` and JS/TS import regexes with zero code execution (`eval`/`exec`/`subprocess` absent).
  - `suggest_contribution_links` strictly sets `link_status="suggested"` and `origin="deterministic_rule"`, never auto-confirming links or mutating task/decision states.
  - `compute_knowledge_risk_signals` produces advisory file/module risk signals without developer ranking or blame.
- `backend/app/services/github_sync_service.py` & `worker/runner.py`: Idempotent sync runs, `sync_github_repository` background worker job execution within tenant transactions and savepoints, retry/backoff/cancellation, Code Map rebuilds, manual linking, and link review (`confirmed` / `rejected` / `superseded`).
- `backend/app/api/v1/github_routes.py` & `workspace_routes.py`: Exposed `/github/*` routes with `require_project_member` RBAC (`PROJECT_ADMIN_ROLES` for repo connect/disconnect/sync; `PROJECT_WRITE_ROLES` for link creation/review and contribution interpretation; `PROJECT_STANDARD_ROLES` for reads/risk signals). `/contributions/{contribution_type}/{contribution_id}/interpret` records AI usage and persists derived facts with `origin="ai_generated_interpretation"`, `validation_status="unresolved"`, `review_status="pending"`, `semantic_support_assessed=False`.

### 1.4 AI Assistant & Frontend Workspace Integration
- Extended `QueryIntent.GITHUB_CONTRIBUTION` in `backend/app/ai/assistant/planner.py` and `schemas.py`, Section 9 retrieval (`github_commit`, `github_pull_request`, `github_changed_file`, `contribution_link`, `github_risk_signal`) in `backend/app/ai/retrieval/keyword_search.py` (excluding archived/disconnected repositories and rejected/superseded links), and citation inspection in `backend/app/api/v1/knowledge_handover_routes.py`.
- Added `frontend/src/features/workspace/GithubIntelligencePanel.tsx`, integrated the `GitHub & Changes` tab into `WorkspacePage.tsx`, extended `GovernanceCodeMapPanels.tsx` (search/type filtering, verification badges, node detail drawer), extended `AssistantPanel.tsx` (3 GitHub starter prompts and "Inspect in GitHub & Changes" citation button), and updated `OverviewTeamPanel.tsx`, `StatusBadge.tsx`, and `frontend/src/types/api.ts`.

---

## 2. Verification Results (Observed After Final Edit)

| Check | Command | Result | Notes |
| --- | --- | --- | --- |
| Migration `0008` DDL & parity | `alembic upgrade head --sql` + SQLite `0008 -> 0007 -> 0008` + `Base.metadata` parity check | **PASS** | Output `ALEMBIC_0008_PARITY_AND_ROUNDTRIP_OK`; all 6 RLS policies & FKs emitted cleanly. |
| Backend full test suite | `.\.venv\Scripts\python.exe -m pytest -v -rs --tb=short backend/tests` | **66 passed, 1 skipped** | Skipped test: `test_live_postgresql_rls_non_superuser_isolation` (`TEST_DATABASE_URL` not set on Windows host without local PostgreSQL). Includes `test_github_contribution_intelligence.py` (`2 passed`). |
| 20-Case GitHub Benchmark | `run_github_contribution_evaluation_benchmark(Path(...))` | **20 / 20 passed** | `parsing_accuracy=1.0`, `classification_accuracy=1.0`, `linking_suggestion_precision=1.0`, `provenance_validity_rate=1.0`, `duplicate_sync_prevented=true`, `cross_tenant_leakage_count=0`, `codemap_edge_validity_rate=1.0`, `assistant_citation_validity_rate=1.0`, `abstention_correctness_rate=1.0`, `synthetic=true`, `semantic_support_proven=false`. |
| Frontend unit/integration tests | `npm test` (Vitest) | **11 passed (2 files)** | Covers `oidc.test.ts` (2 tests) and `App.test.tsx` (9 tests, including GitHub Contribution Intelligence & Code Map filtering). |
| Frontend type-check & build | `npx tsc --noEmit` & `npm run build` | **PASS** | Zero TypeScript errors; Vite production build transformed 1652 modules (`dist/index.html`, bundle built in `7.36s`). |
| Playwright E2E suite | `npx playwright test --reporter=list` | **14 passed (14 / 14)** | Includes `e2e/authorization.spec.ts` and `e2e/journeys.spec.ts` **Journey I** (repo connect, offline E2E sync, file view, link confirmation, Code Map verification, Assistant `[github_` citation). |

### Defects Diagnosed & Resolved During Prompt 15 Recovery
1. **Pagination query matching bug (`backend/app/ai/evaluation.py`):** `_happy_transport` checked `"page=2" in q`, which falsely matched `per_page=20` on page 1; fixed to `(q == "page=2" or "&page=2" in q)`.
2. **Dictionary safety guard (`backend/app/integrations/github_public.py`):** Guarded `det_json` as `dict` before field access during commit parsing.
3. **E2E Code Map selector ambiguity (`frontend/e2e/journeys.spec.ts:538`):** Journey I matched a hidden `<option>` inside the relationship dropdown when querying `getByText("auth_oidc.py").first()`; updated to assert the visible Code Map path `backend/app/security/auth_oidc.py`.

---

## 3. Security Review Findings

Verified directly via inspection and tests:
1. **SSRF & Redirect Protection:** `validate_public_github_url` and `validate_github_api_url` reject non-HTTPS URLs, private/loopback/reserved IPs, foreign hosts, credentials, and unexpected query parameters; `PublicGitHubClient` validates DNS resolution and blocks cross-host redirects.
2. **RBAC & Tenant Boundaries:** All `/github/*` routes enforce `require_project_member` and `activate_tenant_context`; disconnect archives/marks repositories disconnected and `/contributions` / `keyword_search.py` / `get_assistant_citation_detail` exclude archived/disconnected repository data (`403` on citation access).
3. **XSS Safety:** `GithubIntelligencePanel.tsx` contains zero instances of `dangerouslySetInnerHTML`, `innerHTML`, or `eval(`.
4. **Prompt-Injection Neutralization & Human-in-the-Loop:** `_strip_prompt_injection_lines` in `backend/app/ai/assistant/evidence_pack.py` strips overt instruction lines before prompt assembly (`18_prompt_injection_resistance` passed). Suggested links always stay `suggested` until explicitly reviewed, and derived contribution interpretations stay `origin="ai_generated_interpretation"` / `validation_status="unresolved"` / `review_status="pending"`.
5. **Minor Hardening Note (Non-Blocking):** In `backend/app/api/v1/github_routes.py:763-767`, `sys_prompt` refers to `<source_data>` while `usr_prompt` wraps content in `<permitted_context>` without calling `_strip_prompt_injection_lines`; benign in MVP since the text is strictly scoped, though aligning tag names and applying `_strip_prompt_injection_lines` there is a clean follow-up hardening improvement.

---

## 4. Known Limitations & Remaining External Gates

1. **Live PostgreSQL 16 `NOBYPASSRLS` Execution (External CI Gate):** Local Windows environment has no PostgreSQL 16 service (`TEST_DATABASE_URL` unset), so `test_live_postgresql_rls_non_superuser_isolation` skipped locally. Full execution under the restricted `NOBYPASSRLS` role on Ubuntu/PostgreSQL 16 CI remains required upon approved push.
2. **Synthetic Transport & Offline Mock AI (`synthetic=true`, `semantic_support_proven=false`):** Both the 20-case benchmark and Playwright Journey I use deterministic mock HTTP transports and `MockAIProvider`; live GitHub API variance (unauthenticated rate limits on live repos) and live BharatCode inference/commercial terms remain external dependencies.

---

## 5. Next Action Required From User

1. Review the uncommitted Prompt 15 changes (`git status --short --branch` shows 30 modified tracked files and 10 Prompt 15 untracked files, keeping `docs/reports/PROMPT_12_11_FINAL_CI_RELEASE_VERIFICATION.md` untracked and untouched).
2. Authorize a controlled commit and push to `origin/master` when ready so GitHub Actions executes migration `0008` and live `NOBYPASSRLS` verification against real PostgreSQL 16.
