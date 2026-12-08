# INHERIT — Phase 0 Code Review and Repository Readiness Audit (Task 003A)

**Review Type:** Read-only engineering audit of Task 002 implementation  
**Target Branch / Git State:** Uninitialized history (`No commits yet`, 21 untracked files, 0 staged files)  
**Governing Specification:** `docs/product/INHERIT.docx` (INHERIT Master Product, Architecture & Engineering Specification v3.0)  
**Commit Readiness Decision:** **NOT APPROVED** (4 High-severity deterministic validation/schema gaps and missing negative test coverage should be resolved before creating the initial Git baseline commit; repository should also be migrated out of OneDrive prior to introducing `.env` secrets or active Git commits).

---

## 1. Executive Assessment

The Task 002 implementation establishes a clean, well-structured Phase 0 skeleton: repository hygiene files (`.gitignore`, `.env.example`, `pyproject.toml`, `requirements.txt`, `README.md`), an intact copy of the Master Specification v3.0, Pydantic v2 knowledge schemas, an abstract `AIProvider` contract, a deterministic `span_validator`, a synthetic seeded fixture, a Phase 0 spike runner, and 12 passing pytest unit tests running on Python 3.12.10.

No **Critical** security defects, leaked secrets, guessed BharatCode API endpoints, or Phase 1 infrastructure creep were found. However, the audit identified **4 High** and **7 Medium** findings in schema invariants, deterministic validation edge cases, and test coverage—most notably:
1. `ExtractedClaim` can be instantiated directly with `validation_status=verified_against_source` while having empty `source_ids` and empty `supporting_text`.
2. `validate_extracted_claim` accepts `VERIFIED_AGAINST_SOURCE` when *any* single source in a multi-source `source_ids` list matches `supporting_text` (even if other cited sources do not), and has no minimum meaningful span guard against trivial 1-character substrings.
3. `validate_derived_claim` allows `DerivedClaim`s built on `UNRESOLVED` or `CONTRADICTED` supporting facts to pass without flagging, and does not reconcile fact-level `source_ids` with `supporting_source_ids`.
4. `validate_handover_draft` has zero negative test coverage and does not detect duplicate `task_id`s, duplicate/conflicting `task_dispositions`, or missing dispositions.

Additionally, the repository is currently located inside **OneDrive**, which introduces file-locking, `.git` sync corruption, and accidental secret cloud-sync risks.

---

## 2. Repository and Environment Status

| Check | Observed Result | Status |
|---|---|---|
| Working Directory | `C:\Users\Priya\OneDrive\Documents\HACKATHON\INHERIT--\INHERIT` | **Risk (OneDrive)** |
| Git Status | Initialized (`master`), no commits yet, 21 untracked files, 0 staged | Clean (pre-commit) |
| Python Runtime (`.venv`) | `Python 3.12.10` (`C:\Users\Priya\AppData\Local\Programs\Python\Python312\python.exe`) | Compliant |
| Virtual Environment Isolation | `include-system-site-packages = false` in `.venv/pyvenv.cfg` | Compliant |
| Master Spec Integrity | `docs/product/INHERIT.docx` (`144,340` bytes, SHA-256 `349CF7BB...2106`) matches `..\INHERIT.docx` byte-for-byte | Verified |
| Installed Packages (`.venv`) | `pydantic 2.14.4`, `httpx 0.29.0`, `python-dotenv 1.2.4`, `pytest 9.2.0` (+ transitive deps, `pip 26.3`) | Minimal & Compliant |
| `pytest -v` (re-run) | **12 passed, 0 failed** in `0.19s` | Passing |
| `python scripts/phase0_spike.py` (re-run) | Exit code `0` (`Phase 0 deterministic validation PASSED.`) | Passing |

### OneDrive Location Risk & Safe Migration Procedure

- **Severity:** **High (Operational / Security)**
- **Observation:** The repository lives inside `C:\Users\Priya\OneDrive\Documents\HACKATHON\INHERIT--\INHERIT`.
- **Risks:**
  1. **Secret exposure:** When `.env` is created locally for BharatCode API testing, OneDrive automatically uploads workspace files to Microsoft cloud storage regardless of `.gitignore`.
  2. **Git & `.venv` corruption:** Concurrent OneDrive syncing of `.git/objects`, `.git/index.lock`, and thousands of `.venv` files causes lock contention, slow I/O, and potential repository corruption.
  3. **Non-portable `.venv`:** `.venv/pyvenv.cfg` embeds the absolute OneDrive path (`command = ...`).
- **Recommended Safe Migration Procedure (do not move `.venv` in place):**
  1. Create a local non-synced code directory (e.g., `C:\dev\INHERIT`).
  2. Copy all project files **except** `.venv/`, `.pytest_cache/`, and `__pycache__/` to `C:\dev\INHERIT` (or initialize/bundle after review).
  3. In `C:\dev\INHERIT`, recreate the virtual environment (`py -3.12 -m venv .venv`), install `requirements.txt`, and verify `pytest` and `scripts/phase0_spike.py`.
  4. Verify `docs/product/INHERIT.docx` SHA-256 hash matches `349CF7BBF8348397885F9D2D979A20BBBBCD3AF2795CA5BABCEC37F52FCB2106`.
  5. Only after verification, archive or delete the OneDrive copy.

---

## 3. Schema Review

Reviewed files: `backend/app/ai/schemas.py` and `backend/app/ai/providers/base.py`.

### Positive Controls Confirmed
- `ClaimOrigin` and `ValidationStatus` are cleanly separated enums (`schemas.py:47-63`).
- `DerivedClaim.origin` is constrained to `Literal[ClaimOrigin.AI_GENERATED_INTERPRETATION]` and `_forbid_verified_direct_status` rejects `ValidationStatus.VERIFIED_AGAINST_SOURCE` (`schemas.py:153-180`).
- `TaskDisposition` includes only `continue_as_is`, `needs_rework`, `blocked`, and `drop`, explicitly excluding `completed` (`schemas.py:78-87`).
- All list fields use `Field(default_factory=list)` (`schemas.py:124, 192, 239-247`) — no unsafe mutable default arguments.
- All domain schemas set `ConfigDict(extra="forbid")`.

### Schema Findings

#### [S-1] High — `ExtractedClaim` can be constructed as `verified_against_source` with empty evidence
- **Location:** `backend/app/ai/schemas.py` — `ExtractedClaim._enforce_origin_validation_separation` (`L115-L143`)
- **Explanation:** While `ExtractedClaim` prevents `AI_GENERATED_INTERPRETATION` from having `VERIFIED_AGAINST_SOURCE`, a caller can instantiate `ExtractedClaim(..., origin=ClaimOrigin.OBSERVED_IN_RECORD, source_ids=[], supporting_text="", validation_status=ValidationStatus.VERIFIED_AGAINST_SOURCE)` without triggering a `ValidationError`.
- **Recommended Correction:** Update `_enforce_origin_validation_separation` in `ExtractedClaim` to also forbid `validation_status == ValidationStatus.VERIFIED_AGAINST_SOURCE` whenever `source_ids` is empty or `supporting_text.strip()` is empty.

#### [S-2] Medium — Missing `max_length` bounds and strict type checks across schemas
- **Location:** `backend/app/ai/schemas.py` (`SourceRecord`, `ExtractedClaim`, `DerivedClaim`, `HandoverDraft`) and `backend/app/ai/providers/base.py` (`AIRequest`, `AIResponse`)
- **Explanation:** No string or list fields enforce `max_length` limits, leaving schemas vulnerable to unbounded memory/payload size from malformed inputs or truncated/runaway model responses. Additionally, `bool` / `float` / `int` coercion is permissive (e.g., `ownership_confirmed="true"` coerces to `True`, `temperature=True` coerces to `1.0`).
- **Recommended Correction:** Add reasonable `max_length` constraints on identifiers (e.g., `max_length=128`), descriptions/claims/content, and list sizes; consider `strict=True` on critical scalar fields (`ownership_confirmed`, `temperature`, token counts) where appropriate.

#### [S-3] Medium — Blank strings and duplicates allowed inside `ExtractedClaim.source_ids`, `ResponsibilityItem.supporting_source_ids`, and `HandoverDraft` list fields
- **Location:** `backend/app/ai/schemas.py` — `ExtractedClaim` (`L124`), `ResponsibilityItem` (`L192`), `HandoverDraft` (`L243-L247`)
- **Explanation:** `DerivedClaim` validates element-level non-blank strings via `_validate_non_blank_ids` (`L166-L171`), whereas `ExtractedClaim.source_ids`, `ResponsibilityItem.supporting_source_ids`, and `HandoverDraft` string lists (`known_problems`, `open_questions`, `next_actions`, `missing_knowledge`, `sources`) accept `""`, `"   "`, and duplicate entries.
- **Recommended Correction:** Reuse a shared non-blank string list validator across `ExtractedClaim.source_ids`, `ResponsibilityItem.supporting_source_ids`, and `HandoverDraft` string lists, and reject or deduplicate duplicate IDs explicitly.

#### [S-4] Medium — `HandoverDraft` lacks claim-ID provenance links and task/disposition uniqueness constraints
- **Location:** `backend/app/ai/schemas.py` — `HandoverDraft` (`L233-L252`)
- **Explanation:** `HandoverDraft` stores `known_problems`, `open_questions`, `next_actions`, and `missing_knowledge` as unstructured strings with no references to `ExtractedClaim.claim_id` or `DerivedClaim.claim_id`. Furthermore, `HandoverDraft` does not forbid duplicate `task_id`s in `current_tasks` or duplicate `task_id`s in `task_dispositions` (which could allow two contradictory dispositions for the same task).
- **Recommended Correction:** Add a `@model_validator` on `HandoverDraft` enforcing unique `task_id`s in `current_tasks` and `task_dispositions`. When advancing to live Phase 0 extraction/handover generation, add structured evidence/claim references (`supporting_claim_ids` / `supporting_source_ids`) to handover items.

#### [S-5] Medium — `AIRequest` and `AIResponse` allow whitespace-only strings, extra fields, and lack observability/timeout fields
- **Location:** `backend/app/ai/providers/base.py` — `AIRequest` (`L28-L36`), `AIResponse` (`L39-L47`), `AIProvider.generate_stream` (`L65-L67`)
- **Explanation:**
  1. `min_length=1` on `system_prompt`, `user_prompt`, `prompt_version`, `provider`, and `model` accepts `"   "` (whitespace-only).
  2. Neither `AIRequest` nor `AIResponse` specifies `model_config = ConfigDict(extra="forbid")`.
  3. Per Spec Section 24.7 & 25.4, Phase 0 benchmarking requires recording latency and truncation/finish state; `AIResponse` lacks `latency_ms` and `finish_reason`, and `AIRequest` lacks `timeout_seconds`.
  4. `generate_stream` is typed as `def generate_stream(...) -> AsyncIterator[str]` (non-`async`); while compatible with `async def` async-generator implementations, explicit documentation or `@abstractmethod def generate_stream(...) -> AsyncIterator[str]` clarification avoids subtle coroutine vs async-generator mistakes in subclasses.
- **Recommended Correction:** Add `ConfigDict(extra="forbid")`, non-blank validators, `timeout_seconds` on `AIRequest`, and `latency_ms` / `finish_reason` on `AIResponse`.

#### [S-6] Low — `ExtractedClaim.supporting_text` vs `origin=STATED_BY_MEMBER` / `IMPORTED_EXTERNAL` semantics
- **Location:** `backend/app/ai/schemas.py` (`L47-L53`, `L115-L126`)
- **Explanation:** `SourceType` and `ClaimOrigin` align well with Spec Section 12.5, though `pyproject.toml` lacks a `[build-system]` table if `backend` is ever packaged, and `requirements.txt` mixes runtime and test (`pytest`) dependencies without version upper/pin bounds for `httpx`, `python-dotenv`, and `pytest`.
- **Recommended Correction:** Split `requirements-dev.txt` or document exact pinned Phase 0 versions when locking the baseline.

---

## 4. Validation Review

Reviewed file: `backend/app/ai/validation/span_validator.py`.

### Positive Controls Confirmed
- Zero AI calls: all checks are purely deterministic.
- Epistemic distinction preserved: `ValidationResult.semantic_correctness_proven` is `Literal[False] = False` (`L44`), `requires_human_review` defaults to `True` (`L45`), and `notes` explicitly state quotation existence does not prove semantic correctness (`L173-L176`).
- Rejects `AI_GENERATED_INTERPRETATION` passed to `validate_extracted_claim` (`L67-L77`), missing/empty `source_ids` (`L79-L86`), blank `supporting_text` (`L88-L95`), nonexistent `source_id`s (`L104-L107`), and cross-project `source_id`s (`L109-L115`).

### Validation Findings

#### [V-1] High — Multi-source claims pass even if some cited `source_ids` do not contain `supporting_text`, and no minimum span guard exists
- **Location:** `backend/app/ai/validation/span_validator.py` — `validate_extracted_claim` (`L130-L146`)
- **Explanation:**
  1. `matched_source_ids = [source.source_id for source in project_sources if claim.supporting_text in source.content]` succeeds as soon as **at least one** source matches. If a claim cites `["src_decision_01", "src_overview_01"]` and `"src_overview_01"` does not contain the quote, the claim still becomes `VERIFIED_AGAINST_SOURCE` with an unverified extra source attached.
  2. There is no minimum meaningful length check on `claim.supporting_text.strip()`: a single character like `"a"` or `"."` matches almost any source and returns `VERIFIED_AGAINST_SOURCE`.
  3. Duplicate entries in `claim.source_ids` produce duplicate entries in `matched_source_ids` / `missing_source_ids` / `cross_project_source_ids`.
- **Recommended Correction:** Deduplicate/reject duplicate `source_ids`, require either every cited source to match or return `UNRESOLVED` / flag unmatched `source_ids` explicitly, and enforce a minimum stripped span length (e.g., `>= 12` characters or `>= 3` tokens unless explicitly waived) before allowing `VERIFIED_AGAINST_SOURCE`.

#### [V-2] High — `validate_derived_claim` accepts `UNRESOLVED` or `CONTRADICTED` supporting facts without restriction
- **Location:** `backend/app/ai/validation/span_validator.py` — `validate_derived_claim` (`L242-L265`)
- **Explanation:** `validate_derived_claim` only rejects a supporting fact if `fact.validation_status == ValidationStatus.REJECTED` (`L249`). If a `DerivedClaim` cites an `UNRESOLVED` fact (whose quote failed validation!) or a `CONTRADICTED` fact, `validate_derived_claim` still returns `is_valid=True`. Additionally, it does not verify whether `fact.source_ids` are represented in `derived.supporting_source_ids`, nor does it reject duplicate IDs.
- **Recommended Correction:** Require every `supporting_fact_id` in `validate_derived_claim` to have `validation_status == ValidationStatus.VERIFIED_AGAINST_SOURCE` (or explicitly propagate `CONTRADICTED`/warnings and return `is_valid=False` when built on `UNRESOLVED`/`REJECTED` facts), and verify consistency between `fact.source_ids` and `derived.supporting_source_ids`.

#### [V-3] High — Contradiction detection relies solely on pre-labeled inputs
- **Location:** `backend/app/ai/validation/span_validator.py` — `validate_extracted_claim` (`L148-L163`), `identify_contradictory_claims` (`L330-L339`)
- **Explanation:** `validate_extracted_claim` only preserves `CONTRADICTED` when the incoming `claim.validation_status` is already set to `ValidationStatus.CONTRADICTED`. If two newly extracted claims conflict (e.g., `72 hours` vs `6 hours`) and both arrive with `validation_status=UNRESOLVED` and `claim_type=IMPLEMENTATION_DETAIL`, both pass `validate_extracted_claim` independently as `VERIFIED_AGAINST_SOURCE`.
- **Recommended Correction:** Document this explicitly as a single-claim limitation of `span_validator.py` for Task 002, and add a batch/cross-claim contradiction check hook (or explicit contradiction-pair parameter) in the Phase 0 extraction milestone.

#### [V-4] Medium — `validate_handover_draft` misses key integrity checks and uses an inconsistent return type
- **Location:** `backend/app/ai/validation/span_validator.py` — `validate_handover_draft` (`L292-L327`)
- **Explanation:**
  1. Unlike `validate_extracted_claim` and `validate_derived_claim`, `validate_handover_draft` does not validate that `expected_project_id` is non-blank.
  2. It checks `disp.task_id not in task_ids`, but does not check duplicate `task_id`s in `current_tasks`, duplicate dispositions for the same `task_id` in `task_dispositions`, or missing dispositions for active tasks.
  3. It does not verify that `draft.sources` is non-empty or includes all source IDs referenced by `responsibilities` and `current_tasks`.
  4. It returns `list[str]` instead of a structured result model.
- **Recommended Correction:** Validate `expected_project_id`, detect duplicate task IDs / duplicate dispositions, verify source coverage in `draft.sources`, and return a structured `HandoverValidationResult` (or keep `list[str]` only with clear contract tests).

---

## 5. Test Coverage Review

Reviewed files: `backend/tests/test_phase0_validation.py`, `scripts/fixtures/seeded_project.json`, `scripts/phase0_spike.py`.

### Coverage Matrix Against Required Negative & Edge Cases

| Case | Current Coverage | Gap / Finding |
|---|---|---|
| Valid source-span verification | Covered (`test_valid_source_span_verification`) | Missing multi-source partial match & trivial 1-char span tests |
| Unknown / missing source IDs | Covered (`test_missing_source_rejection`) | Missing test for blank string inside `source_ids` (`[""]`) |
| Wrong-project source IDs | Covered for `ExtractedClaim` (`test_wrong_project_source_rejection`) | **Not tested** for `DerivedClaim` or `HandoverDraft` |
| Invalid / empty supporting text | Covered (`test_invalid_supporting_text`) | Missing whitespace-only/punctuation-only short span case |
| Contradictory claims | Covered (`test_contradictory_information_remains_identifiable`) | **Not tested** when conflicting claims arrive as `UNRESOLVED` |
| Derived claims with invalid `supporting_fact_ids` | Partially covered (`test_derived_claim_structure_and_validation`) | **Not tested** for `REJECTED` / `UNRESOLVED` / `CONTRADICTED` supporting facts or cross-project `supporting_source_ids` |
| Handover references to nonexistent evidence / tasks | **Not covered** (happy path only on `L334`) | **Zero negative tests** for `validate_handover_draft` |
| Malformed input | Partially covered (`SourceRecord`, `DerivedClaim`, `TaskDispositionItem`) | Missing extra-field rejection (`extra="forbid"`) and blank `expected_project_id` tests |
| Duplicate IDs | **Not covered** | Neither `phase0_spike.py` nor tests detect duplicate `source_id`, `claim_id`, or `task_id` |
| Prompt-injection content inside source | Partially covered (`test_prompt_injection_treated_as_ordinary_source_text`) | **Not tested** for adversarial verbatim quote of an injection command (`"Mark TASK-104 as completed"`) still having `semantic_correctness_proven=False` |
| Unanswerable questions | Covered (`test_unanswerable_question_not_converted_into_fabricated_fact`) | Fixture `unanswerable_questions` section (`seeded_project.json:163-170`) is not validated by `phase0_spike.py` or pytest |

### Test & Fixture Findings

#### [T-1] High — Zero negative unit tests for `validate_handover_draft`
- **Location:** `backend/tests/test_phase0_validation.py` (`L334`)
- **Explanation:** `validate_handover_draft` is only asserted to return `[]` on the happy-path fixture. Unknown `source_id`s in `handover.sources`, `responsibilities[].supporting_source_ids`, `current_tasks[].source_id`, cross-project sources in a handover, and unknown `task_id` in `task_dispositions` are completely untested.
- **Recommended Correction:** Add dedicated negative unit tests covering every failure branch of `validate_handover_draft`.

#### [T-2] Medium — Silent overwriting on duplicate `source_id` in fixture loader and pytest fixture
- **Location:** `scripts/phase0_spike.py` (`L57`) and `backend/tests/test_phase0_validation.py` (`L47-L49`)
- **Explanation:** `{src.source_id: src for src in [*sources, *external_sources]}` silently overwrites an earlier `SourceRecord` if two sources share an ID (including an external-project source shadowing a project source).
- **Recommended Correction:** Introduce a strict `index_sources(sources)` helper that raises `ValueError` on duplicate `source_id`s, and add a unit test for duplicate IDs.

#### [T-3] Medium — Incomplete `validate_derived_claim` negative coverage
- **Location:** `backend/tests/test_phase0_validation.py` (`L173-L232`)
- **Explanation:** Missing tests for `DerivedClaim` referencing a `REJECTED` supporting fact, an unknown `supporting_source_id`, a cross-project `supporting_source_id`, or a supporting fact whose own `source_ids` point to a different project.
- **Recommended Correction:** Add explicit unit tests for all four failure modes.

#### [T-4] Low — `scripts/phase0_spike.py` does not validate `unanswerable_questions` or run under pytest
- **Location:** `scripts/phase0_spike.py` (`L42-L170`)
- **Explanation:** `seeded_project.json` includes `unanswerable_questions` (`L163-L170`), but `run_phase0_checks()` neither parses/validates its `source_id` references nor exercises an abstention check on `Q-012`. Also `run_phase0_checks` itself has no pytest smoke test.
- **Recommended Correction:** Validate `unanswerable_questions` source references in `phase0_spike.py` and add a smoke test calling `run_phase0_checks()`.

---

## 6. Security and Git Hygiene Review

| Check | Result | Notes |
|---|---|---|
| `.env` ignored by Git | **Pass** | `.gitignore:2` matches `.env` |
| `.env.*` ignored by Git | **Pass** | `.gitignore:3` matches `.env.local` etc. |
| `.env.example` eligible for tracking | **Pass** | `.gitignore:4` (`!.env.example`) unignores it; file has empty placeholders only |
| `.venv/` and caches ignored | **Pass** | `.gitignore:14-28` covers `.venv/`, `__pycache__/`, `.pytest_cache/`, `.coverage`, `htmlcov/`, `.mypy_cache/`, `.ruff_cache/` |
| Secrets or real customer data | **Pass** | None present; fixture is synthetic (`proj_pulsebridge`, `member_alpha`, `member_beta`) |
| Unexpected staged/generated files | **Pass** | `git diff --cached` is empty; no logs or temp outputs exist |
| Workspace inside OneDrive | **Fail (Risk)** | Cloud sync of `.venv`, `.git`, and future `.env` files (see Section 2) |

### BharatCode Integration Boundary Assessment

- **Verified Safe:** `backend/app/ai/providers/base.py` defines only an abstract interface (`AIProvider`, `AIRequest`, `AIResponse`). No concrete `BharatCodeProvider`, live HTTP client code, endpoint URL, model ID, or personal-account multi-tenant routing exists.
- **Terms & Multi-Tenancy Constraint:** Because BharatCode's terms restrict using an individual account as a hosted inference gateway for third parties unless separately agreed, personal credentials must **never** be wired into multi-tenant or customer-facing inference paths.
- **Recommended Development-Only Adapter & Replacement Strategy:**
  1. **Development-Only Adapter (`BharatCodeDevProvider`):**
     - Place behind explicit guardrails (`INHERIT_ENV == "development"` and `ALLOW_DEV_AI_PROVIDER == "true"`), refusing execution in `staging`/`production` with `AIProviderNotConfiguredError`.
     - Read credentials strictly from backend environment variables (`BHARATCODE_API_KEY`, `BHARATCODE_BASE_URL`, `BHARATCODE_MODEL`) and stamp responses with `provider="bharatcode_dev_only"`.
     - Use exclusively for offline/local Phase 0 benchmark experiments on synthetic or developer-owned test fixtures.
  2. **Provider Replacement Strategy:**
     - Keep all extraction, validation, and handover modules bound solely to `AIProvider` (`backend/app/ai/providers/base.py`), never to vendor SDK objects.
     - Before Phase 5/private beta multi-tenant traffic, either execute a commercial/B2B agreement with BharatCode permitting multi-tenant SaaS use (with verified retention/residency terms) **or** implement a production-licensed `AIProvider` subclass selected via configuration without modifying schemas or `span_validator.py`.

---

## 7. Critical Issues

**None found.** No Critical security vulnerabilities, committed secrets, cross-tenant bypasses in `validate_extracted_claim`, or AI-to-verified-fact promotion bugs were observed.

---

## 8. Important Improvements (Prioritized Summary)

| ID | Severity | Area | Summary |
|---|---|---|---|
| **O-1** | **High** | Environment | Migrate repository out of `OneDrive` before creating `.env` secrets or active Git commits |
| **S-1** | **High** | `schemas.py` | Prevent constructing `ExtractedClaim` as `verified_against_source` with empty `source_ids`/`supporting_text` |
| **V-1** | **High** | `span_validator.py` | Require all cited `source_ids` to be accounted for, deduplicate IDs, and reject trivial spans (e.g., 1-char strings) |
| **V-2** | **High** | `span_validator.py` | Reject `DerivedClaim`s citing `UNRESOLVED` or `CONTRADICTED` supporting facts unless explicitly handled |
| **V-3** | **High** | `span_validator.py` | Document/address passive contradiction detection when conflicting claims arrive as `UNRESOLVED` |
| **T-1** | **High** | `test_phase0_validation.py` | Add negative unit tests for `validate_handover_draft` |
| **S-2** | **Medium** | `schemas.py` / `base.py` | Add `max_length` constraints and strict scalar validation |
| **S-3** | **Medium** | `schemas.py` | Disallow blank/duplicate strings in `ExtractedClaim.source_ids`, `ResponsibilityItem.supporting_source_ids`, and `HandoverDraft` lists |
| **S-4** | **Medium** | `schemas.py` | Enforce unique `task_id`s and `task_dispositions` in `HandoverDraft` |
| **S-5** | **Medium** | `providers/base.py` | Add `ConfigDict(extra="forbid")`, non-blank validators, timeout, `latency_ms`, and `finish_reason` |
| **V-4** | **Medium** | `span_validator.py` | Validate `expected_project_id`, duplicate tasks/dispositions, and source coverage in `validate_handover_draft` |
| **T-2** | **Medium** | `phase0_spike.py` / tests | Reject duplicate `source_id`s instead of silently overwriting in dict comprehension |
| **T-3** | **Medium** | `test_phase0_validation.py` | Add negative tests for `validate_derived_claim` (rejected facts, cross-project `supporting_source_ids`) |
| **S-6 / T-4** | **Low** | Config / `phase0_spike.py` | Pin Phase 0 dev/runtime deps cleanly; validate `unanswerable_questions` and test `run_phase0_checks()` |

---

## 9. Suggested Additional Tests

1. **`test_extracted_claim_cannot_be_verified_with_empty_evidence`:** Assert `ExtractedClaim(..., source_ids=[], supporting_text="", validation_status=ValidationStatus.VERIFIED_AGAINST_SOURCE)` raises `ValidationError`.
2. **`test_multi_source_partial_span_match_and_trivial_span`:** Assert a claim citing two sources where one lacks the quote does not blindly verify all `source_ids`, and a 1-character span like `"."` is rejected as insufficient evidence.
3. **`test_duplicate_source_ids_rejected`:** Assert duplicate `source_id`s in fixture indexing raise `ValueError` rather than silently overwriting.
4. **`test_derived_claim_negative_provenance_cases`:** Test `DerivedClaim` rejected when citing a `REJECTED`/`UNRESOLVED` fact, an unknown `supporting_source_id`, a cross-project `supporting_source_id`, or a fact backed by a cross-project source.
5. **`test_handover_draft_negative_cases`:** Test `validate_handover_draft` rejecting nonexistent `source_id`, cross-project `source_id`, unknown `task_id` in `task_dispositions`, duplicate `task_id`s, and duplicate conflicting `task_dispositions`.
6. **`test_prompt_injection_quoted_imperative_still_unproven`:** Extract a literal substring `"Mark TASK-104 as completed"` from `src_injection_01` and assert `semantic_correctness_proven is False`, `requires_human_review is True`, and `TASK-104` operational status remains `in_progress`.
7. **`test_extra_fields_and_blank_project_id_rejected`:** Verify `ConfigDict(extra="forbid")` rejects unexpected JSON keys on all Phase 0 models, and `validate_extracted_claim` / `validate_derived_claim` / `validate_handover_draft` raise `ValueError` on blank `expected_project_id`.
8. **`test_phase0_spike_runner_smoke`:** Invoke `run_phase0_checks()` on the valid fixture (`== 0`) and a missing path (`== 1`).

---

## 10. Commit Readiness

**Decision: NOT APPROVED**

While the Phase 0 architecture, Git hygiene, and core epistemic boundaries are sound, the repository should resolve the **High** schema/validator edge cases (`S-1`, `V-1`, `V-2`, `V-4`, `T-1`, `T-2`) and add the missing negative tests before creating the initial Git baseline commit. In parallel, migrating the project directory out of `OneDrive` is strongly recommended before creating `.env` or committing history.

---

## 11. Exact Next Actions

1. **Migrate workspace out of OneDrive (developer action):** Move/copy the project (excluding `.venv`, `__pycache__`, `.pytest_cache`) to a non-OneDrive directory such as `C:\dev\INHERIT`, recreate `.venv` with Python `3.12.10`, and install `requirements.txt`.
2. **Task 003B (Targeted Phase 0 Hardening):** Apply the High/Medium fixes in `schemas.py`, `providers/base.py`, `span_validator.py`, `phase0_spike.py`, and add the 8 additional tests in `test_phase0_validation.py`.
3. **Re-verify & Commit Baseline:** Re-run `pytest -v` and `scripts/phase0_spike.py`, review `git status` / `.gitignore`, and create the initial Git baseline commit once approved.
4. **Proceed to Phase 0 Part 2 (Dev-Only Adapter & Benchmark):** Only after official BharatCode API documentation and terms boundaries are confirmed, implement a strictly development-only `AIProvider` adapter and evaluate extraction/handover accuracy on the seeded dataset.
