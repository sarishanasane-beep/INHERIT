"""SSRF-safe validation for public GitHub repository URLs (Spec Sections 22.3, 33.6)."""

from __future__ import annotations

import ipaddress
import re
from urllib.parse import urlparse

from backend.app.core.errors import ValidationDomainError

_GITHUB_REPO_PATH_RE = re.compile(r"^/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$")


def validate_public_github_url(raw_url: str) -> str:
    """Validate and normalize a public GitHub repository URL to prevent SSRF."""
    if not raw_url or not raw_url.strip():
        raise ValidationDomainError("Repository URL cannot be empty.")

    parsed = urlparse(raw_url.strip())
    if parsed.scheme.lower() != "https":
        raise ValidationDomainError("Only HTTPS GitHub repository URLs are permitted.")

    if parsed.username or parsed.password:
        raise ValidationDomainError("Repository URL must not embed credentials.")

    host = (parsed.hostname or "").lower()
    if host != "github.com":
        raise ValidationDomainError("Only github.com repository URLs are permitted.")

    try:
        ipaddress.ip_address(host)
        raise ValidationDomainError("IP literal repository hosts are forbidden.")
    except ValueError:
        pass

    match = _GITHUB_REPO_PATH_RE.match(parsed.path)
    if not match:
        raise ValidationDomainError(
            "URL must match https://github.com/<owner>/<repository>."
        )

    owner, repo = match.group(1), match.group(2)
    if owner in {".", ".."} or repo in {".", ".."}:
        raise ValidationDomainError("Invalid repository owner or name.")

    return f"https://github.com/{owner}/{repo}"
