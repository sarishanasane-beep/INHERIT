# INHERIT — Managed OIDC Staging Setup (Backend + Frontend PKCE)

## 1. Backend Identity Verification & Permanent Mapping

- **Provider ([auth.py](file:///D:/Projects/INHERIT/backend/app/security/auth.py)):**
  - `OIDCJwksAuthProvider` verifies `RS256` / `ES256` JWT signatures via `AUTH_JWKS_URL`, strictly enforcing `exp`, `nbf`, `sub`, `AUTH_ISSUER`, `AUTH_AUDIENCE`, and `email_verified != false`.
  - `DevJwtAuthProvider` and `POST /api/v1/auth/dev-login` fail closed in `staging` and `production`.
- **Canonical `(issuer, subject)` User Resolution ([deps.py](file:///D:/Projects/INHERIT/backend/app/api/deps.py)):**
  - Users map permanently via `build_external_subject(auth_user)` -> `f"{issuer}|{sub}"` (`User.external_subject`).
  - Users are **never** matched solely by email address (`email` alone cannot link across issuers or merge separate accounts).
  - If a verified `(issuer, subject)` user changes their email or display name in the IdP, `resolve_or_provision_user` safely updates `User.email` unless another user row already owns that email (`401` conflict).
  - First-time OIDC logins create a `User` row **only** — no `Organization` or `org_owner` role is granted automatically.

---

## 2. Frontend Authorization Code + PKCE Flow

- **PKCE Client ([oidc.ts](file:///D:/Projects/INHERIT/frontend/src/features/auth/oidc.ts), [AuthContext.tsx](file:///D:/Projects/INHERIT/frontend/src/features/auth/AuthContext.tsx)):**
  - Enabled with `VITE_AUTH_MODE=oidc_pkce` (hides local dev-login form completely in [LoginPage.tsx](file:///D:/Projects/INHERIT/frontend/src/pages/LoginPage.tsx)).
  - Enforces HTTPS endpoints (`http://localhost`/`127.0.0.1` permitted only for local dev/testing), generates cryptographic `state`, `nonce`, and RFC 7636 `S256` `code_verifier`, binds a 10-minute authorization TTL, consumes single-use `sessionStorage` transaction state immediately on `/auth/callback` ([OidcCallbackPage.tsx](file:///D:/Projects/INHERIT/frontend/src/pages/OidcCallbackPage.tsx)) to reject replays, verifies the returned `id_token` `nonce`, and validates same-origin logout redirects via `buildSafeOidcLogoutUrl`.
  - Stores active tokens in tab-scoped `sessionStorage` rather than `localStorage` (eliminating cross-tab/persistent disk leakage; next-step defense is a BFF `HttpOnly` cookie session once gateway proxying is introduced).
  - Hydrates the user profile via `GET /api/v1/auth/me` and clears session on `401` (`inherit:unauthorized`).

---

## 3. Managed IdP Setup Steps

1. Create an **SPA / Public Client** application in Auth0 / Clerk / OIDC provider with **Authorization Code + PKCE** (`S256`, no client secret).
2. Register exact callback & logout URLs:
   - Callback URL: `https://<STAGING_FRONTEND_HOST>/auth/callback`
   - Allowed Web Origin: `https://<STAGING_FRONTEND_HOST>`
3. Configure API identifier / audience (`AUTH_AUDIENCE`) matching backend and `VITE_OIDC_AUDIENCE` (if required by your IdP so access tokens are RS256 JWTs rather than opaque strings).
4. Ensure tokens include `iss`, `sub`, `aud`, `exp`, `email`, and `email_verified`.
5. **Verification Status:** Tested offline with RSA/mocked JWKS decode + Vitest PKCE S256 & state-mismatch tests; live staging IdP browser login awaits Gate G4 provider provisioning.
