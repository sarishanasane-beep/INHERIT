# INHERIT — Managed OIDC Integration Guide (Gate G4)

**Backend Adapter Inspected:** `OIDCJwksAuthProvider` in [auth.py](file:///D:/Projects/INHERIT/backend/app/security/auth.py#L94-L143)  
**Dependency Injection:** `get_current_user` in [deps.py](file:///D:/Projects/INHERIT/backend/app/api/deps.py)  
**Current Gate Status:** **PARTIALLY VERIFIED** (Code-level startup validation & token failure handling **VERIFIED**; Live IdP JWKS + login/callback end-to-end **NOT VERIFIED**)

---

## 1. Code-Level Verification vs. Live IdP Gap

| Check | Code Behavior Observed (`auth.py` & `deps.py`) | Code-Level Status | Live IdP Status |
| --- | --- | --- | --- |
| **Fail-closed `dev_jwt` rejection** | `DevJwtAuthProvider.__init__` raises `RuntimeError` when `inherit_env in {"staging", "production"}`; `/auth/dev-login` raises `403`. | **VERIFIED** (`test_production_fails_closed_on_dev_jwt`) | **NOT VERIFIED** on live staging deploy |
| **Issuer (`iss`) & Audience (`aud`) check** | `OIDCJwksAuthProvider.__init__` requires `AUTH_JWKS_URL`, `AUTH_ISSUER`, and `AUTH_AUDIENCE` in `staging`/`production`; `jwt.decode` enforces `verify_iss=True`, `verify_aud=True`. | **VERIFIED** (`test_oidc_staging_fail_closed_nbf_and_upload_size_limit`) | **NOT VERIFIED** against real IdP tokens |
| **JWKS signature & algorithms** | Uses `jwt.PyJWKClient(settings.auth_jwks_url).get_signing_key_from_jwt(token)` restricting algorithms strictly to `["RS256", "ES256"]` (`alg=none` / `HS256` rejected). | Inspected (`PyJWT` / `PyJWKClient`); **PARTIALLY VERIFIED** (`alg=none` tested via DevJwt suite) | **NOT VERIFIED** (live JWKS fetch + RS256/ES256 verification untested) |
| **Expiration (`exp`) & Not-Before (`nbf`)** | `options={"require": ["exp", "sub"], "verify_exp": True, "verify_nbf": True, ...}` rejects expired, missing-`exp`, and future-`nbf` tokens (`401`). | **VERIFIED** (`test_jwt_verification_edge_cases`, `test_oidc_staging_fail_closed_nbf_and_upload_size_limit`) | **NOT VERIFIED** with live clock-skew behavior |
| **Key rotation (`kid` miss/refresh)** | `PyJWKClient` caches JWKS keys by default (`lifespan=300s`) and refreshes when an unknown `kid` appears. Needs live key-rotation test in staging and graceful handling of network errors to `AUTH_JWKS_URL`. | Static inspection only (**NOT VERIFIED** live) | **NOT VERIFIED** |
| **Inactive user handling** | `get_current_user` looks up `User` by `external_subject = auth_user.subject` (or creates on first valid token) and denies `if not user.is_active` with HTTP `401`. | **VERIFIED** (`test_jwt_verification_edge_cases`) | **NOT VERIFIED** for IdP deactivation propagation |
| **Account-to-org membership behavior** | Verified users have **zero** implicit org or project access (`OrganizationMember` & `ProjectMember` rows are explicit and scoped by RLS + RBAC). Cross-tenant assignment or escalation fails (`403`/`404`). | **VERIFIED** (`test_security_hardening.py`, Playwright `authorization.spec.ts`) | **NOT VERIFIED** end-to-end with OIDC sign-in |
| **Frontend OIDC SPA login/callback flow** | Frontend currently displays Dev Login form (`LoginPage.tsx`) using `dev-login` / pasted bearer token; **no hosted OIDC PKCE redirect/callback client is wired in the SPA yet**. | **GAP IDENTIFIED** (Backend bearer verifier ready; SPA PKCE flow not implemented) | **NOT VERIFIED** |

---

## 2. Important Implementation Observation Before Live Staging OIDC

1. **Email Claim Requirement:** `OIDCJwksAuthProvider.verify_token` rejects tokens missing either `sub` or `email` (`if not subject or not email: raise AuthError(...)`). Your managed OIDC provider **MUST** include a verified `email` claim in the access token (via an IdP custom claim/action rule if the IdP omits `email` from access tokens by default) — **or** `frontend` should exchange an ID/access token configured with the `email` scope/claim.
2. **Frontend PKCE Flow:** Before inviting external beta users through a browser, configure the OIDC SPA SDK (e.g., Auth0 React SDK, Clerk React, or `oidc-client-ts`) in `frontend/` using **Authorization Code + PKCE** (`redirect_uri` strictly allowlisted to exact staging/production origin; never implicit flow and never client secrets in frontend env).

---

## 3. Managed OIDC Staging Checklist (User-Controlled — Do Not Execute Unapproved)

1. Choose one provider (e.g., Auth0, Clerk, or Supabase Auth) and create a **disposable staging tenant** (no external account created here).
2. Register a Single-Page Application (PKCE, exact allowed callback/logout URLs for staging HTTPS domain — no wildcards).
3. Register an API resource identifier (`AUTH_AUDIENCE`, e.g., `https://api-staging.inherit.example`).
4. Ensure issued JWT access tokens use `RS256` or `ES256` and include non-empty `sub`, `email`, and optional `name` claims.
5. Set staging backend secrets/env:
   - `INHERIT_ENV=staging`
   - `AUTH_PROVIDER_MODE=oidc_jwks`
   - `AUTH_JWKS_URL=https://<tenant>/.well-known/jwks.json`
   - `AUTH_ISSUER=https://<tenant>/`
   - `AUTH_AUDIENCE=<registered-api-audience>`
6. Verify live rejection & acceptance against staging API:
   - `POST /api/v1/auth/dev-login` returns HTTP `403`.
   - `GET /api/v1/auth/me` with expired token, wrong `aud`, wrong `iss`, and valid OIDC token behaves (`401`, `401`, `401`, `200`).
   - Trigger IdP signing-key rotation and verify valid tokens signed by the new `kid` authenticate seamlessly.
   - Set `user.is_active = false` in DB and confirm existing valid OIDC token immediately receives HTTP `401`.
