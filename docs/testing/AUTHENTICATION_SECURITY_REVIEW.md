# INHERIT — Authentication and Session Security Review (Workstream D)

## 1. Backend JWT Verification (`backend/app/security/auth.py`, `backend/app/api/deps.py`)
- **`DevJwtAuthProvider`:**
  - Restricted strictly to `inherit_env in {"development", "test"}`.
  - `create_app()` invokes `build_auth_provider(cfg)` at startup so staging/production misconfigured with `dev_jwt` **fails closed** (`RuntimeError`).
  - `/api/v1/auth/dev-login` explicitly rejects non-dev/test environments (`403`).
  - `verify_token` enforces `algorithms=["HS256"]` and `options={"require": ["exp", "sub"], "verify_exp": True}`.
- **`OIDCJwksAuthProvider`:**
  - Uses `jwt.PyJWKClient` for RS256/ES256 signature verification and key rotation (`kid` lookup).
  - Enforces `require: ["exp", "sub"]`, `verify_exp: True`, `verify_nbf: True`, and configurable `issuer`/`audience`.
  - **External Blocker:** Live OIDC verification has not been executed against an external Clerk/Auth0/Supabase tenant because no external auth tenant is provisioned.
- **Account Status Check:** `get_current_user` rejects deactivated accounts (`user.is_active is False`) with `401`.

## 2. Frontend Authentication (`frontend/src/features/auth/AuthContext.tsx`, `frontend/src/lib/api.ts`)
- Tokens are stored in `sessionStorage` (tab-scoped, cleared on tab close/logout) rather than `localStorage`.
- Any `401` API response dispatches `inherit:unauthorized`, clearing the client session and returning to `LoginPage`.
- Unauthenticated users cannot access workspace routes (`AppRoutes` renders `LoginPage`).

## 3. Verified Security Tests (`test_security_hardening.py`)
- `test_production_fails_closed_on_dev_jwt`: **PASSED**
- `test_jwt_verification_edge_cases` (expired, missing `exp`, `alg=none`, inactive user): **PASSED**
