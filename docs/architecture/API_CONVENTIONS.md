# INHERIT — API Conventions

**Namespace:** `/api/v1`  
**Framework:** FastAPI + Pydantic v2

## 1. Endpoint Structure

- Health: `GET /api/v1/health`
- Auth & Current User: `/api/v1/auth/...`
- Organizations: `/api/v1/organizations`
- Organization Members & Audit Logs: `/api/v1/organizations/{organization_id}/members`, `/api/v1/organizations/{organization_id}/audit-logs`
- Projects & Members: `/api/v1/organizations/{organization_id}/projects`, `/api/v1/organizations/{organization_id}/projects/{project_id}/members`
- Project Resources (all scoped under `/api/v1/organizations/{organization_id}/projects/{project_id}/...`):
  - `tasks`, `conversations`, `documents`, `decisions`, `questions`, `code-map`, `knowledge`, `assistant`, `member-cards`, `handovers`, `integrations`
- Notifications: `/api/v1/notifications`

## 3. Prompt 14 — Assistant & Provenance Endpoints

- `POST /api/v1/organizations/{organization_id}/projects/{project_id}/assistant/ask` accepts optional `conversation_id`, `question`, and optional `idempotency_key` (enforced per project/user/conversation; replays without duplicate billing), returning enriched grounded metadata: `answer`, `abstained`, `support_classification` (`directly_supported`, `partially_supported`, `ai_generated_interpretation`, `conflicting_evidence`, `insufficient_evidence`), `uncertainty_note`, `citations`, `claims`, `follow_up_prompts`, `semantic_support_proven` (always `false`), `evidence_count`, and `replayed`.
- `GET /api/v1/organizations/{organization_id}/projects/{project_id}/assistant/conversations/{conversation_id}/citations/{record_id}` re-validates conversation access (`owner_user_id` privacy for `private_ai` threads), project membership, and current source validity (marking superseded/quarantined/deleted/unreadable records safely rather than leaking stale private source bodies).
- `GET /api/v1/organizations/{organization_id}/projects/{project_id}/assistant/diagnostics` (strictly disabled outside `development`/`test` via `404`) exposes non-secret planner intent, candidate counts, exclusion counts, and timing breakdowns for local debugging.

## 2. Request, Response, and Error Standards

- **Request ID:** Every response includes `X-Request-ID` propagated into structured logs.
- **Consistent Error Envelope:**
  ```json
  {
    "error": {
      "code": "forbidden",
      "message": "Human-readable safe error message",
      "request_id": "..."
    }
  }
  ```
- **No Existence Leakage:** Cross-organization or unauthorized resource lookups return `403` or `404` consistently without leaking whether records exist in another tenant.
- **Pagination:** List endpoints accept `limit` (bounded, default 50, max 200) and `offset` (default 0) and return `{ "items": [...], "total": int, "limit": int, "offset": int }`.
- **No Stack Traces or Secrets:** Unhandled exceptions return a sanitized `500` envelope with `request_id`.

## 4. Prompt 15 — GitHub Contribution Intelligence & Code Map Endpoints

- `/api/v1/organizations/{organization_id}/projects/{project_id}/github/...`:
  - `GET /repositories`, `POST /repositories`, `DELETE /repositories/{repository_id}` (soft-archive / disconnect preserving knowledge history), `POST /repositories/{repository_id}/sync` (`202` idempotent queued/inline worker sync), `GET /repositories/{repository_id}/sync-runs`
  - `GET /contributions`, `GET /contributions/commits/{commit_id}`, `GET /contributions/pull-requests/{pr_id}`
  - `POST /links` (suggest link), `POST /links/{link_id}/review` (`confirm` / `reject` / `supersede` human review), `POST /contributions/{contribution_type}/{contribution_id}/interpret` (strictly unverified `ai_generated_interpretation`), `GET /risk-signals`
- `GET /api/v1/organizations/{organization_id}/projects/{project_id}/code-map` accepts `q`, `component_type`, `verification_status`, and `repository_id` filters and returns enriched structural nodes, provenance edges, knowledge-risk signals, and explicit static-analysis limitations.

## 5. Prompt 16 — Member Knowledge Cards, Handover Lifecycle & Onboarding Endpoints

- **Member Cards:** `GET /api/v1/organizations/{organization_id}/projects/{project_id}/member-cards/{target_user_id}` and `POST .../dispute` return evidence-linked responsibilities, completed/open/blocked/overdue work, dependencies, decisions, open questions, clean documents, shared conversations (`private_ai` excluded), GitHub activity (`commit author != current owner`), deterministic Knowledge Coverage, and dispute notes.
- **Handover Initiation & Review Lifecycle:**
  - `POST /handovers` accepts `handover_reason`, `expected_transition_date`, optional `incoming_user_id`, optional `reviewer_user_id`, `relevant_responsibilities`, `initiator_notes`, and `defer_generation`.
  - `POST /handovers/{handover_id}/regenerate`, `POST /handovers/{handover_id}/versions` (supports `proposed_owner_user_id`, `required_next_action`, `flagged_claims`, `clarifications`), `POST .../submit-review`, `POST .../request-changes`, `POST .../approve`, `POST .../transfer-ownership` (explicit `confirm_reassignment=true` + `TaskHistory`), `POST .../publish-grant` (scoped expiring access), `POST .../grants/{grant_id}/revoke`.
- **Onboarding & Scoped Q&A ("Ask the Previous Owner"):**
  - `GET /handovers/{handover_id}/onboarding` & `PATCH .../onboarding` (admin adjustments without mutating immutable versions) enforce active, unrevoked, unexpired `HandoverAccessGrant` checks for `incoming_member`.
  - `POST /handovers/{handover_id}/ask`, `GET /handovers/{handover_id}/conversations/{conversation_id}/citations/{record_id}`, and `POST /handovers/{handover_id}/questions` (open-question escalation on abstention) enforce grant scope, exclude `private_ai` chats, and disclose AI attribution explicitly.
