# INHERIT — Part 20.5.1: End-to-End User Journey Validation

**Date:** 2026-12-20  
**Repository:** `D:\Projects\INHERIT`  
**Verification Basis:** Part 20.4.4 fresh runs — Backend pytest (`109 passed, 1 skipped`, `AI_PROVIDER_MODE=mock`), Frontend Vitest (`18/18 passed`), Playwright E2E (`17/17 passed`, `1.4m`, mock AI mode), plus Part 20.4.2 live BharatCode `glm-5.3-flash` (`5/5` Project Intelligence checks).

| Journey | Scope | Automated / Live Evidence | Mode | Status | Notes |
|---|---|---|---|---|---|
| **A — New user** | Auth, org creation, project creation, workspace load | Playwright `authorization.spec.ts` + `journeys.spec.ts`, Vitest `App.test.tsx` | Local / Mock | **PASS** | Unauthenticated API/UI fail closed (`401`). |
| **B — Knowledge ingestion** | PDF/DOCX/CSV/MD/TXT parsing, chunks, provenance, error/duplicate guards | `test_knowledge_ingestion_pipeline.py`, `test_part20_4_1_remediation.py`, live PG Spec v3.0 (`256` chunks, `253/256` `section_title`) | Local / Real DOCX | **PASS** | XML-order DOCX table fix verified on real Spec v3.0. |
| **C — General AI** | Mode lock, persistence, rename/delete, edit-and-resend, regenerate, Markdown, private isolation | `test_assistant_reliability_and_modes.py`, `AssistantPanel.test.tsx`, Playwright | Mock AI | **PASS** | Private general convos never retrieved into Project Intelligence. |
| **D — Project Intelligence** | Retrieval, citations, abstention, unsupported-claim stripping | `test_assistant_intelligence.py`, `test_part20_4_evidence_quality.py`, Part 20.4.2 live `glm-5.3-flash` (`A1`/`A3`/`A4`/`C1`/`D1` `5/5`) | Mock + Live GLM | **PASS** | 24/24 live claims valid ID & span; semantic review `DEVELOPER_CONFIRMATION_REQUIRED`. |
| **E — GitHub intelligence** | Public repo sync, file classification, provenance, link confirmation, error handling | `test_github_contribution_intelligence.py`, Vitest, Playwright Journey I | Synthetic / Mocked HTTP | **PASS** | No external GitHub credentials used. |
| **F — Handover & onboarding** | Draft/review/approve/transfer, immutable versions, Day 1/Week 1 onboarding, scoped grants, expiration | `test_prompt16_handover_onboarding.py`, Vitest, Playwright Journey J | Local / Mock | **PASS** | Incoming member denied full tasks (`403`) & general assistant (`403`). |
| **G — Proactive intelligence** | Risks, dependencies, health, recommendations, alerts, idempotency, worker | `test_knowledge_risk_engine.py`, `test_proactive_intelligence_e2e.py`, `ProjectIntelligencePanel.test.tsx`, `RisksPanel.test.tsx` | Local / Mock | **PASS** | Deterministic engines verified end to end. |
| **H — Multi-user collaboration** | Owner/admin/member/incoming roles, org vs project membership, restricted handover, private convos | `authorization.spec.ts` (`403` org-owner without project membership), `test_security_hardening.py` | Local / Mock | **PASS** | Live PG non-superuser RLS verified in CI at `6afdf4e`; pending push for Parts 20.1–20.4.x. |

**Overall Journey Validation:** All 8 journeys (`A`–`H`) **PASS** in automated local/mock verification; live AI validation specifically covers `D` (`A1`, `A3`, `A4`, `C1`, `D1`).
