# INHERIT — PART 19.1: Deterministic Knowledge Risk Engine

**Status:** Complete (Local verification passed; uncommitted, not pushed)  
**Branch:** `master`  
**Baseline Commit:** `9e37c0b83e1fab5f2f51451ff91f075b8dde36ca`  
**Migration Head:** `20261218_0011` (`project_risks` with composite tenant FK and PostgreSQL RLS)

---

## 1. Summary of Implementation

### 1.1 Data Model & Migration
- **`ProjectRisk` (`backend/app/models/knowledge.py`, exported in `backend/app/models/__init__.py`)**:
  - Table `project_risks` with `organization_id`, `project_id`, composite FK `fk_project_risks_org_project` (`["organization_id", "project_id"]` -> `["projects.organization_id", "projects.id"]`), and unique constraint `uq_project_risk_key` (`organization_id`, `project_id`, `risk_key`).
  - Tracks `risk_category`, `risk_type`, `severity`, `status` (`open`/`resolved`), `evidence_strength` (`explicit`/`inferred`/`insufficient`), `title`, `explanation`, `affected_entity_type`, `affected_entity_id`, `affected_entity_label`, `evidence_refs_json`, `rule_version`, `first_detected_at`, `last_evaluated_at`, and `resolved_at`.
- **Alembic Migration (`backend/migrations/versions/20261218_0011_project_risks.py`)**:
  - `revision = "20261218_0011"`, `down_revision = "20261218_0010"`.
  - Enables and forces PostgreSQL Row-Level Security (`ENABLE ROW LEVEL SECURITY`, `FORCE ROW LEVEL SECURITY`) with policy `project_risks_tenant_isolation` scoped to `app.current_tenant_id` (matching existing multi-tenant RLS migrations).
  - Includes clean `downgrade()`.
  - Updated `backend/tests/test_postgresql_rls.py` expected head assertion to `"20261218_0011 (head)"`.

### 1.2 Deterministic Risk Engine (`backend/app/services/risk_engine.py`)
Implements `RiskEngineConfig`, `detect_project_risk_candidates`, `evaluate_project_risks`, `list_project_risks`, and `serialize_project_risk` across all five required categories:
1. **Documentation (`documentation`)**: Reuses `compute_knowledge_risk_signals` (`undocumented_hotspot`, `migration_without_decision`, `security_change_without_decision`, `large_unlinked_change`) plus line-delta `large_unlinked_change` detection.
2. **Ownership (`ownership`)**: `unassigned_active_task`, `unowned_module` / `unowned_critical_component` (deduplicated), `single_member_concentration`, and `unclear_handover_ownership`.
3. **Knowledge Coverage (`knowledge_coverage`)**: `decision_without_supporting_sources`, `unresolved_open_question`, `fact_without_source_evidence`, `insufficient_area_documentation`, `incomplete_handover_coverage`, and the empty-corpus `insufficient_evidence` guard (no fabricated risks on empty projects).
4. **Freshness (`freshness`)**: `stale_decision`, `stale_documentation`, and `stale_knowledge_fact` using configurable `RiskEngineConfig` day thresholds.
5. **Consistency (`consistency`)**: `contradictory_knowledge_facts`, `pending_correction_request`, `unverified_ai_claims`, and `conflicting_decisions`.

Security & Persistence Guarantees:
- Strictly uses `_load_permitted_project_corpus` (enforcing clean-document checksum/scan checks and excluding `private_ai` conversations).
- Deterministic `risk_key` upsert with automatic resolution (`status = "resolved"`, `resolved_at`) when previously open risks are no longer detected.

### 1.3 API Endpoints & Schemas
- `backend/app/schemas/api.py`: Added `RiskEvaluateRequest` (`extra="forbid"`).
- `backend/app/api/v1/knowledge_handover_routes.py`:
  - `GET /api/v1/organizations/{organization_id}/projects/{project_id}/risks` (`PROJECT_STANDARD_ROLES`, excludes `incoming_member`, supports `category`, `severity`, `status`, `limit`, `offset`, and `activate_tenant_context`).
  - `POST /api/v1/organizations/{organization_id}/projects/{project_id}/risks/evaluate` (`PROJECT_WRITE_ROLES`, runs deterministic evaluation, activates tenant context, and calls `record_audit_log`).

### 1.4 Frontend UI
- `frontend/src/types/api.ts`: Added `RiskEvidenceRef`, `ProjectRiskItem`, `ProjectRiskListResponse`, and `ProjectRiskEvaluateResponse`.
- `frontend/src/features/workspace/RisksPanel.tsx`: Added Risks panel with category, severity, and status filters, `"Run Risk Evaluation"` action (hidden for `viewer` and `incoming_member`), loading/empty/error states, and evidence reference badges.
- `frontend/src/pages/WorkspacePage.tsx`: Added `"risks"` tab under Continuity & Handovers.

---

## 2. Verification Results

| Check | Command | Result |
|---|---|---|
| PostgreSQL 17.12 Migration | `alembic -c alembic.ini upgrade head` & `alembic current` | **PASS** — `20261218_0011 (head)` |
| Risk Engine & 10-Fixture Benchmark | `AI_PROVIDER_MODE=mock pytest backend/tests/test_knowledge_risk_engine.py -q` | **PASS** — `5 passed` (empty guard, all 5 categories + auto-resolution, tenant/private-AI/RBAC isolation, migration 0011 upgrade/downgrade, 10-fixture benchmark: `precision == 1.0`, `unsupported_risk_count == 0`, `duplicate_risk_count == 0`, `tenant_isolation_failures == 0`) |
| Full Backend Suite | `AI_PROVIDER_MODE=mock pytest -q` | **PASS** — `86 passed, 1 skipped` (live PostgreSQL RLS test skipped when `INHERIT_REQUIRE_PG_RLS` is unset) |
| Frontend Unit Tests | `npm test -- --run` | **PASS** — `4 test files passed, 17 tests passed` (includes `RisksPanel.test.tsx`) |
| TypeScript & Production Build | `npx tsc --noEmit && npm run build` | **PASS** |
| Playwright E2E Suite | `npx playwright test` | **PASS** — `15 passed` |
| Patch Hygiene | `git diff --check` | **PASS** — exit code 0 |

---

## 3. Scope & Git Hygiene Confirmation
- No changes were staged, committed, or pushed.
- `docs/reports/PROMPT_12_11_FINAL_CI_RELEASE_VERIFICATION.md` and `docs/reports/PART_19_0_ARCHITECTURE_AND_DATA_AUDIT.md` remain preserved and untouched.
- No live AI provider calls, notifications, dependency graph UI, or project health scores were added in Part 19.1.
