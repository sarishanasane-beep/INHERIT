"""Managed authentication adapter boundary for INHERIT.

Production deployments verify JWTs via a managed OIDC/JWKS provider.
Local development/testing supports an explicit HS256 dev-only JWT adapter
strictly disabled in staging and production environments.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timedelta, timezone

import jwt
from pydantic import BaseModel, ConfigDict

from backend.app.core.config import Settings, get_settings
from backend.app.core.errors import AppError

_DEV_FALLBACK_EPHEMERAL_SECRET = "inherit-local-dev-only-non-production-secret-key-32bytes"


class AuthUser(BaseModel):
    """Normalized authenticated identity returned by an AuthProvider."""

    model_config = ConfigDict(extra="forbid")

    subject: str
    email: str
    display_name: str
    issuer: str | None = None
    email_verified: bool = True
    nonce: str | None = None


def build_external_subject(auth_user: AuthUser) -> str:
    """Derive a stable canonical User.external_subject scoped by (issuer, subject)."""
    subject = auth_user.subject.strip()
    if not subject:
        raise AuthError("Authenticated token missing subject claim.")
    if auth_user.issuer and auth_user.issuer.strip():
        canonical = f"{auth_user.issuer.strip()}|{subject}"
    else:
        canonical = subject
    if len(canonical) > 255:
        raise AuthError("Authenticated subject identifier exceeds supported length.")
    return canonical


class AuthError(AppError):
    """Raised when authentication credentials are missing, expired, or invalid."""

    def __init__(self, message: str = "Authentication required.") -> None:
        super().__init__("unauthorized", message, status_code=401)


class AuthProvider(ABC):
    """Abstract authentication boundary."""

    @abstractmethod
    def verify_token(self, token: str) -> AuthUser:
        """Verify a bearer token and return the normalized AuthUser."""


class DevJwtAuthProvider(AuthProvider):
    """Development/test-only HS256 JWT verifier (disabled in staging/production)."""

    def __init__(self, settings: Settings) -> None:
        if settings.inherit_env not in {"development", "test"}:
            raise RuntimeError(
                "DevJwtAuthProvider is strictly forbidden in staging and production."
            )
        self._secret = settings.auth_jwt_secret or _DEV_FALLBACK_EPHEMERAL_SECRET

    def issue_dev_token(
        self,
        subject: str,
        email: str,
        display_name: str,
        expires_minutes: int = 120,
    ) -> str:
        """Issue a short-lived local dev JWT token."""
        now = datetime.now(timezone.utc)
        payload = {
            "sub": subject,
            "email": email,
            "name": display_name,
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=expires_minutes)).timestamp()),
        }
        return jwt.encode(payload, self._secret, algorithm="HS256")

    def verify_token(self, token: str) -> AuthUser:
        try:
            payload = jwt.decode(
                token,
                self._secret,
                algorithms=["HS256"],
                options={"require": ["exp", "sub"], "verify_exp": True, "verify_nbf": True},
            )
        except jwt.PyJWTError as exc:
            raise AuthError("Invalid or expired authentication token.") from exc

        subject = str(payload.get("sub", "")).strip()
        email = str(payload.get("email", "")).strip()
        display_name = str(payload.get("name", "")).strip() or email
        if not subject or not email:
            raise AuthError("Token missing required identity claims.")
        return AuthUser(subject=subject, email=email, display_name=display_name)


class OIDCJwksAuthProvider(AuthProvider):
    """Managed OIDC/JWKS JWT verifier for staging and production providers."""

    def __init__(self, settings: Settings) -> None:
        if not settings.auth_jwks_url:
            raise RuntimeError("AUTH_JWKS_URL must be configured for oidc_jwks mode.")
        if settings.inherit_env in {"staging", "production"}:
            if not settings.auth_issuer or not settings.auth_audience:
                raise RuntimeError(
                    "AUTH_ISSUER and AUTH_AUDIENCE must be configured for oidc_jwks in staging/production."
                )
        self._jwk_client = jwt.PyJWKClient(settings.auth_jwks_url)
        self._issuer = settings.auth_issuer or None
        self._audience = settings.auth_audience or None

    def verify_token(self, token: str, *, expected_nonce: str | None = None) -> AuthUser:
        try:
            signing_key = self._jwk_client.get_signing_key_from_jwt(token)
            options = {
                "require": ["exp", "sub"],
                "verify_exp": True,
                "verify_nbf": True,
                "verify_iss": bool(self._issuer),
                "verify_aud": bool(self._audience),
            }
            payload = jwt.decode(
                token,
                signing_key.key,
                algorithms=["RS256", "ES256"],
                audience=self._audience,
                issuer=self._issuer,
                options=options,
            )
        except jwt.PyJWTError as exc:
            raise AuthError("Invalid or expired managed authentication token.") from exc

        subject = str(payload.get("sub", "")).strip()
        email = str(payload.get("email", "")).strip().lower()
        display_name = str(payload.get("name", "")).strip() or email or subject
        token_nonce = str(payload.get("nonce", "")).strip() or None
        if expected_nonce is not None and token_nonce != expected_nonce:
            raise AuthError("Managed token nonce validation failed.")
        raw_verified = payload.get("email_verified")
        if raw_verified is False or str(raw_verified).lower() == "false":
            raise AuthError("Verified email is required for managed sign-in.")
        if not subject or not email:
            raise AuthError("Managed token missing required subject or email claims.")
        issuer = str(payload.get("iss") or self._issuer or "").strip() or None
        return AuthUser(
            subject=subject,
            email=email,
            display_name=display_name,
            issuer=issuer,
            email_verified=True,
            nonce=token_nonce,
        )


def build_auth_provider(settings: Settings | None = None) -> AuthProvider:
    """Construct the configured AuthProvider adapter."""
    cfg = settings or get_settings()
    if cfg.auth_provider_mode == "oidc_jwks":
        return OIDCJwksAuthProvider(cfg)
    return DevJwtAuthProvider(cfg)
