# INHERIT — Part 20.6.10: Final Blocker Register

**Date:** 2026-12-20  
**Repository:** `D:\Projects\INHERIT`

| ID | Description | Severity | Category | Evidence | Status | Approval Needed |
|---|---|---|---|---|---|---|
| `B-01` | 3 public PG tables without RLS (`alembic_version`, `users`, `organizations`) | Medium | Security / RLS | All 3 formally classified & justified; 40/40 tenant tables have `RLS+FORCE` | **`CLOSED`** | None |
| `B-02` | `A4` DOCX Section 46 table separation | High | Retrieval | Fixed via XML body order; `Table 2` co-located in chunk `242`; live `A4` passed | **`CLOSED`** | None |
| `B-03` | `C1` `output_budget_exhausted` at `3072` tokens | High | AI Quality | Fixed via compact `v2.2-assistant` prompt; live `C1` passed in `6.7s` | **`CLOSED`** | None |
| `B-04` | Developer personal confirmation of 24 proposed claim adjudications (`20 SUPPORTED`, `4 PARTIALLY_SUPPORTED`) | Medium | Approval / Citations | `PART_20_4_5_DEVELOPER_ADJUDICATION_CONFIRMATION.md` | **`DEVELOPER_APPROVAL_REQUIRED`** | Yes |
| `B-05` | Push uncommitted Parts 20.1–20.6 & verify remote GitHub Actions CI (PG16 `NOBYPASSRLS`) | High | Operations / CI | Local suites green (`109` pytest, `18` Vitest, `17` Playwright) | **`DEVELOPER_APPROVAL_REQUIRED`** | Yes |
| `B-06` | Commercial AI provider agreement / adapter (outside dev/test) | High | Provider / Commercial | `BharatCodeDevProvider` blocked outside dev/test | **`EXTERNAL_DEPENDENCY`** | Yes |
| `B-07` | Cloud staging host, TLS, OIDC IdP, ClamAV daemon & live backup drill | High | Deployment | Budget/infra boundary | **`EXTERNAL_DEPENDENCY`** | Yes |
| `B-08` | Local PG has only `postgres` superuser role | Low | Security Testing | Verified in CI on PG16 `NOBYPASSRLS` at `6afdf4e`; pending push | **`ACCEPTED_LIMITATION`** | Covered by `B-05` |
| `B-09` | Live LLM eval covers 5/22 questions (not all 22) | Low | AI Quality | Part 20.4.2 free-tier scope | **`ACCEPTED_LIMITATION`** | Optional |
| `B-10` | `answer_preview` truncated at 400 chars in original Part 20.4.2 JSON | Low | Artifact | All 24 full claim texts & excerpts preserved verbatim | **`ACCEPTED_LIMITATION`** | None |
