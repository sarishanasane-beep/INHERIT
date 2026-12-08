"""Public GitHub repository validation and metadata sync boundary (Spec Section 22)."""

from __future__ import annotations

from urllib.parse import urlparse

import httpx
from pydantic import BaseModel, ConfigDict

from backend.app.core.errors import AppError
from backend.app.security.url_safety import (
    assert_public_dns_resolution,
    validate_public_github_url,
)


class PublicRepoMetadata(BaseModel):
    """Normalized metadata fetched from a public GitHub repository."""

    model_config = ConfigDict(extra="forbid")

    repo_url: str
    full_name: str
    default_branch: str
    description: str
    is_private: bool
    readme_excerpt: str = ""


def fetch_public_github_metadata(
    raw_url: str,
    timeout_seconds: float = 10.0,
) -> PublicRepoMetadata:
    """Fetch public GitHub repository metadata using strict SSRF validation."""
    normalized_url = validate_public_github_url(raw_url)
    assert_public_dns_resolution("api.github.com")
    path_parts = urlparse(normalized_url).path.strip("/").split("/")
    owner, repo = path_parts[0], path_parts[1]
    api_url = f"https://api.github.com/repos/{owner}/{repo}"

    try:
        with httpx.Client(timeout=timeout_seconds, follow_redirects=False) as client:
            resp = client.get(
                api_url,
                headers={"Accept": "application/vnd.github+json", "User-Agent": "INHERIT-MVP"},
            )
    except httpx.HTTPError as exc:
        raise AppError(
            "integration_unavailable",
            f"Unable to reach GitHub API safely: {type(exc).__name__}.",
            status_code=503,
        ) from exc

    if resp.status_code == 404:
        raise AppError("repo_not_found", "Public GitHub repository was not found.", 404)
    if resp.status_code == 403:
        raise AppError("rate_limited", "GitHub API rate limit or access restriction.", 429)
    if resp.status_code >= 400:
        raise AppError("integration_error", f"GitHub API returned HTTP {resp.status_code}.", 502)

    data = resp.json()
    if data.get("private", False):
        raise AppError(
            "private_repo_unsupported",
            "Private repositories are not supported in the MVP.",
            403,
        )

    return PublicRepoMetadata(
        repo_url=normalized_url,
        full_name=str(data.get("full_name", f"{owner}/{repo}")),
        default_branch=str(data.get("default_branch", "main")),
        description=str(data.get("description") or ""),
        is_private=False,
    )
