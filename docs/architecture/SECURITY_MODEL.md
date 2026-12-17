# INHERIT — Security Model

## 1. Defense-in-Depth Layers

1. **Managed Authentication Boundary:** Authentication is abstracted behind an `AuthProvider` interface (`backend/app/security/auth.py`). Production deployments verify signed JWTs/sessions from a managed provider; local development supports an explicit dev-only signed token adapter disabled in staging/production.
2. **Backend RBAC Authorization:** Every endpoint explicitly checks organization membership and project role (`project_owner`, `project_admin`, `member`, `viewer`, `incoming_member`).
3. **Database RLS Defense-in-Depth:** PostgreSQL Row-Level Security policies enforce `organization_id = NULLIF(current_setting('app.current_organization_id', true), '')::uuid` within transaction scope.
4. **Privacy Separation:**
   - Organization owners/admins do NOT automatically gain access to private project conversations or member-to-AI chats.
   - Member-to-AI assistant conversations are scoped to `owner_user_id == current_user.id` unless explicitly shared; frontend sign-out also clears React Query cache and `inherit_assistant_convo_*` session keys.
   - Citation provenance lookups (`GET .../assistant/conversations/{conversation_id}/citations/{record_id}`) re-verify thread ownership and live source validity (excluding quarantined, deleted, tampered, or cross-tenant sources).
   - Incoming handover recipients receive temporary, `HandoverAccessGrant`-scoped read access (`expires_at`, `revoked_at`, `scope_json`) only to published/approved handover versions and scoped Q&A; expired or revoked grants fail closed across handover listing, versions, onboarding, scoped `/ask`, and citation lookups.
   - Explicit human confirmation (`confirm_reassignment=true` + admin role + approved/published version) is required before handover task ownership transfers mutate `Task.assignee_user_id`.
5. **Upload & Markdown Security:**
   - Allowlisted extensions and MIME types, strict file size caps, randomized UUID storage keys (never trust client filenames or expose local filesystem paths), and `Content-Disposition: attachment` / `X-Content-Type-Options: nosniff` on downloads.
   - Malware scanning hook interface before marking documents processed.
   - Strict Markdown/HTML sanitization on the frontend via DOMPurify.
6. **AI & Prompt Security:**
   - Uploaded documents, retrieved chunks, and prior chat messages are strictly isolated inside `<permitted_evidence>` and `<conversation_history>` data blocks separate from system instructions and `<user_question>`, with prompt-injection-like directives filtered/marked untrusted before synthesis.
   - Per-organization AI usage limits and audit logging.
   - Personal BharatCode credentials are restricted to dev-only adapters until commercial multi-tenant agreement is verified.
7. **SSRF Protection:** Repository/external URL validators allow only `https://github.com/<owner>/<repo>` patterns and reject private IPs, localhost, redirects to internal networks, and non-HTTPS schemes. Public GitHub API outbound calls (`github_public.py`) enforce allowlisted `api.github.com` hosts, redirect host verification (max 2 hops), DNS public-IP resolution checks, per-response size caps (2 MiB), cumulative sync byte/request/time budgets, rate-limit handling, and zero-execution static AST inspection (`ast.parse` only). Commit messages, PR bodies, and bounded diffs are isolated inside `<permitted_evidence>` and sanitized against prompt-injection lines.
