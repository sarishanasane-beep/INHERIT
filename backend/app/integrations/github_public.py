"""SSRF-safe, rate-limit-aware, bounded public GitHub REST API integration."""

from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel, ConfigDict, Field

from backend.app.core.config import Settings, get_settings
from backend.app.core.errors import AppError
from backend.app.security.url_safety import (
    assert_public_dns_resolution,
    validate_github_api_url,
    validate_public_github_url,
)

_NEXT_LINK_RE = re.compile(r'<([^>]+)>;\s*rel="next"')
_MAX_SINGLE_RESPONSE_BYTES = 2 * 1024 * 1024


class PublicRepoMetadata(BaseModel):
    """Normalized metadata fetched from a public GitHub repository."""

    model_config = ConfigDict(extra="forbid")

    repo_url: str
    owner: str = ""
    repo_name: str = ""
    full_name: str
    default_branch: str
    description: str
    is_private: bool
    readme_excerpt: str = ""
    stargazers_count: int = 0
    language: str | None = None
    license_name: str | None = None
    archived: bool = False


class PublicChangedFileSummary(BaseModel):
    """Bounded changed-file metadata and textual diff excerpt."""

    model_config = ConfigDict(extra="forbid")

    file_path: str
    previous_path: str | None = None
    change_status: str = "modified"
    additions: int = 0
    deletions: int = 0
    diff_excerpt: str = ""
    diff_truncated: bool = False


class PublicCommitSummary(BaseModel):
    """Normalized commit metadata from GitHub REST API."""

    model_config = ConfigDict(extra="forbid")

    sha: str
    title: str
    message: str = ""
    author_name: str = ""
    author_login: str | None = None
    committer_name: str = ""
    committed_at: str | None = None
    html_url: str = ""
    additions: int = 0
    deletions: int = 0
    files: list[PublicChangedFileSummary] = Field(default_factory=list)
    detail_complete: bool = False
    bounded_complete: bool = False
    total_files_available: int = 0


class PublicPullRequestSummary(BaseModel):
    """Normalized pull request metadata from GitHub REST API."""

    model_config = ConfigDict(extra="forbid")

    pr_number: int
    title: str
    description: str = ""
    state: str = "open"
    is_merged: bool = False
    author_login: str | None = None
    base_branch: str = "main"
    head_branch: str = ""
    merge_commit_sha: str | None = None
    commit_shas: list[str] = Field(default_factory=list)
    review_summary: dict[str, object] = Field(default_factory=dict)
    html_url: str = ""
    opened_at: str | None = None
    merged_at: str | None = None
    closed_at: str | None = None
    files: list[PublicChangedFileSummary] = Field(default_factory=list)


class PublicRepoSyncPayload(BaseModel):
    """Bounded synchronization snapshot fetched for one public GitHub repository."""

    model_config = ConfigDict(extra="forbid")

    repo: PublicRepoMetadata
    commits: list[PublicCommitSummary] = Field(default_factory=list)
    pull_requests: list[PublicPullRequestSummary] = Field(default_factory=list)
    etag_commits: str | None = None
    etag_pulls: str | None = None
    not_modified: bool = False
    force_push_detected: bool = False
    api_requests_made: int = 0
    bytes_fetched: int = 0
    partial: bool = False
    warnings: list[str] = Field(default_factory=list)


def parse_github_owner_repo(raw_url: str) -> tuple[str, str, str]:
    """Validate and split a public GitHub URL into (normalized_url, owner, repo)."""
    normalized = validate_public_github_url(raw_url)
    path_parts = urlparse(normalized).path.strip("/").split("/")
    return normalized, path_parts[0], path_parts[1]


def parse_iso_timestamp(raw: str | None) -> datetime | None:
    """Parse an ISO-8601 UTC timestamp cleanly."""
    if not raw or not raw.strip():
        return None
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def _build_e2e_test_transport() -> httpx.MockTransport:
    """Offline test-only MockTransport enabled solely by INHERIT_E2E_GITHUB_FIXTURE=1 in test env."""

    def _handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        parts = path.strip("/").split("/")
        owner = parts[1] if len(parts) > 2 else "octocat-org"
        repo = parts[2] if len(parts) > 2 else "telemetry-core"
        if path.endswith(f"/repos/{owner}/{repo}"):
            return httpx.Response(
                200,
                json={
                    "full_name": f"{owner}/{repo}",
                    "default_branch": "main",
                    "description": "Zero-drop telemetry ingestion and OIDC auth router.",
                    "private": False,
                    "stargazers_count": 42,
                    "language": "Python",
                    "license": {"spdx_id": "MIT"},
                },
            )
        if path.endswith("/commits"):
            return httpx.Response(
                200,
                headers={"ETag": '"e2e-commits-v1"'},
                json=[
                    {
                        "sha": "e2e1111222233334444555566667777888899990",
                        "html_url": f"https://github.com/{owner}/{repo}/commit/e2e1111222233334444555566667777888899990",
                        "author": {"login": "alice-eng"},
                        "commit": {
                            "message": "Harden OIDC gateway token rotation and migration 0009",
                            "author": {"name": "Alice Engineer", "date": "2026-12-10T10:00:00Z"},
                            "committer": {"name": "Alice Engineer", "date": "2026-12-10T10:00:00Z"},
                        },
                        "stats": {"additions": 24, "deletions": 4},
                        "files": [
                            {
                                "filename": "backend/app/security/auth_oidc.py",
                                "status": "modified",
                                "additions": 18,
                                "deletions": 4,
                                "patch": "@@ -1,3 +1,5 @@\n+from backend.app.core.config import get_settings\n def verify_oidc_token():\n     return True",
                            },
                            {
                                "filename": "backend/migrations/versions/20261210_0009_oidc_rotation.py",
                                "status": "added",
                                "additions": 6,
                                "deletions": 0,
                                "patch": "@@ -0,0 +1,2 @@\n+def upgrade():\n+    pass",
                            },
                        ],
                    }
                ],
            )
        if path.endswith("/pulls"):
            return httpx.Response(
                200,
                headers={"ETag": '"e2e-prs-v1"'},
                json=[
                    {
                        "number": 108,
                        "title": "Enforce strict OIDC audience checks & schema migration",
                        "body": "Links token rotation checks in auth_oidc.py and adds migration 0009.",
                        "state": "closed",
                        "merged_at": "2026-12-10T11:00:00Z",
                        "created_at": "2026-12-10T09:00:00Z",
                        "closed_at": "2026-12-10T11:00:00Z",
                        "html_url": f"https://github.com/{owner}/{repo}/pull/108",
                        "user": {"login": "alice-eng"},
                        "base": {"ref": "main"},
                        "head": {"ref": "feat/oidc-rotation"},
                        "merge_commit_sha": "e2e1111222233334444555566667777888899990",
                        "commits_list": ["e2e1111222233334444555566667777888899990"],
                        "files": [
                            {
                                "filename": "backend/app/security/auth_oidc.py",
                                "status": "modified",
                                "additions": 18,
                                "deletions": 4,
                                "patch": "+from backend.app.core.config import get_settings",
                            }
                        ],
                    }
                ],
            )
        return httpx.Response(404, json={"message": "Not Found"})

    return httpx.MockTransport(_handler)


class PublicGitHubClient:
    """Bounded, read-only public GitHub REST client with redirect, DNS, and size guards."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        transport: httpx.BaseTransport | None = None,
        timeout_seconds: float | None = None,
        max_retries: int = 2,
    ) -> None:
        self.settings = settings or get_settings()
        if (
            transport is None
            and self.settings.inherit_env == "test"
            and os.getenv("INHERIT_E2E_GITHUB_FIXTURE") == "1"
        ):
            self.transport = _build_e2e_test_transport()
        else:
            self.transport = transport
        self.timeout_seconds = (
            timeout_seconds if timeout_seconds is not None else self.settings.github_sync_http_timeout_seconds
        )
        self.max_retries = max_retries
        self.api_base = validate_github_api_url(self.settings.github_api_base_url).rstrip("/")
        self.allowed_hosts = {str(urlparse(self.api_base).hostname or "api.github.com").lower()}

    def _safe_request(
        self,
        client: httpx.Client,
        url: str,
        *,
        etag: str | None = None,
        max_bytes: int = _MAX_SINGLE_RESPONSE_BYTES,
    ) -> tuple[httpx.Response, int]:
        """Issue one HTTPS GET with allowlisted redirects, DNS check, bounded payload, and retry."""
        current_url = validate_github_api_url(url, allowed_hosts=self.allowed_hosts)
        if self.transport is None:
            host = str(urlparse(current_url).hostname or "")
            assert_public_dns_resolution(host)

        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "INHERIT-Contribution-Intelligence/1.0",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if etag:
            headers["If-None-Match"] = etag

        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            redirect_hops = 0
            target_url = current_url
            while True:
                try:
                    resp = client.get(target_url, headers=headers)
                except httpx.HTTPError as exc:
                    last_exc = exc
                    if attempt < self.max_retries:
                        time.sleep(0.05 * (attempt + 1))
                        break
                    raise AppError(
                        "integration_unavailable",
                        f"Unable to reach GitHub API safely: {type(exc).__name__}.",
                        status_code=503,
                    ) from exc

                if resp.status_code in {301, 302, 307, 308}:
                    location = resp.headers.get("Location", "").strip()
                    redirect_hops += 1
                    if redirect_hops > 2 or not location:
                        raise AppError(
                            "integration_redirect_blocked",
                            "GitHub API redirect target rejected.",
                            status_code=502,
                        )
                    target_url = validate_github_api_url(location, allowed_hosts=self.allowed_hosts)
                    if self.transport is None:
                        assert_public_dns_resolution(str(urlparse(target_url).hostname or ""))
                    continue

                if resp.status_code in {500, 502, 503, 504} and attempt < self.max_retries:
                    time.sleep(0.05 * (attempt + 1))
                    break

                raw_content = resp.content or b""
                if len(raw_content) > max_bytes:
                    raise AppError(
                        "integration_response_too_large",
                        "GitHub API response exceeded configured size boundary.",
                        status_code=502,
                    )
                if resp.status_code == 404:
                    raise AppError("repo_not_found", "Public GitHub repository or resource was not found.", 404)
                if resp.status_code == 403 or resp.status_code == 429:
                    remaining = resp.headers.get("X-RateLimit-Remaining", "")
                    if resp.status_code == 429 or remaining == "0":
                        raise AppError("rate_limited", "GitHub public API rate limit reached.", 429)
                    raise AppError("rate_limited", "GitHub API rate limit or access restriction.", 429)
                if resp.status_code != 304 and resp.status_code >= 400:
                    raise AppError("integration_error", f"GitHub API returned HTTP {resp.status_code}.", 502)
                return resp, len(raw_content)

        raise AppError(
            "integration_unavailable",
            f"Unable to reach GitHub API safely: {type(last_exc).__name__ if last_exc else 'unknown'}.",
            status_code=503,
        )

    def _next_page_url(self, resp: httpx.Response) -> str | None:
        link_header = resp.headers.get("Link") or ""
        m = _NEXT_LINK_RE.search(link_header)
        if not m:
            return None
        candidate = m.group(1).strip()
        try:
            return validate_github_api_url(candidate, allowed_hosts=self.allowed_hosts)
        except AppError:
            return None

    def fetch_repo_metadata(self, raw_url: str) -> PublicRepoMetadata:
        """Fetch verified metadata for a single public GitHub repository."""
        normalized_url, owner, repo = parse_github_owner_repo(raw_url)
        client_kwargs: dict[str, object] = {"timeout": self.timeout_seconds, "follow_redirects": False}
        if self.transport is not None:
            client_kwargs["transport"] = self.transport
        with httpx.Client(**client_kwargs) as client:  # type: ignore[arg-type]
            resp, _ = self._safe_request(client, f"{self.api_base}/repos/{owner}/{repo}")
        data = resp.json()
        if data.get("private", False):
            raise AppError(
                "private_repo_unsupported",
                "Private repositories are not supported in the MVP.",
                403,
            )
        lic = data.get("license") or {}
        return PublicRepoMetadata(
            repo_url=normalized_url,
            owner=owner,
            repo_name=repo,
            full_name=str(data.get("full_name", f"{owner}/{repo}")),
            default_branch=str(data.get("default_branch", "main")),
            description=str(data.get("description") or "")[:2000],
            is_private=False,
            stargazers_count=int(data.get("stargazers_count") or 0),
            language=(str(data.get("language")) if data.get("language") else None),
            license_name=(str(lic.get("spdx_id") or lic.get("name")) if isinstance(lic, dict) and (lic.get("spdx_id") or lic.get("name")) else None),
            archived=bool(data.get("archived", False)),
        )

    def _normalize_files(
        self,
        raw_files: list[dict],
        *,
        max_files: int,
        max_diff_bytes: int,
    ) -> list[PublicChangedFileSummary]:
        normalized: list[PublicChangedFileSummary] = []
        for entry in raw_files[:max_files]:
            if not isinstance(entry, dict):
                continue
            fname = str(entry.get("filename") or "").strip()[:400]
            if not fname:
                continue
            patch_raw = str(entry.get("patch") or "")
            encoded = patch_raw.encode("utf-8", errors="ignore")
            truncated = len(encoded) > max_diff_bytes
            patch_bounded = encoded[:max_diff_bytes].decode("utf-8", errors="ignore")
            normalized.append(
                PublicChangedFileSummary(
                    file_path=fname,
                    previous_path=(str(entry.get("previous_filename"))[:400] if entry.get("previous_filename") else None),
                    change_status=str(entry.get("status") or "modified")[:32],
                    additions=max(0, int(entry.get("additions") or 0)),
                    deletions=max(0, int(entry.get("deletions") or 0)),
                    diff_excerpt=patch_bounded,
                    diff_truncated=truncated,
                )
            )
        return normalized

    def sync_repository(
        self,
        raw_url: str,
        *,
        branch: str | None = None,
        etag_commits: str | None = None,
        etag_pulls: str | None = None,
        cursor_sha: str | None = None,
        known_commit_shas: set[str] | None = None,
        pending_commit_shas: list[str] | None = None,
    ) -> PublicRepoSyncPayload:
        """Synchronize bounded commits, changed files, diffs, and PRs with ETag/cursor support."""
        normalized_url, owner, repo = parse_github_owner_repo(raw_url)
        max_commits = self.settings.github_sync_max_commits
        max_pulls = self.settings.github_sync_max_pulls
        max_files = self.settings.github_sync_max_files_per_commit
        max_diff = self.settings.github_sync_max_diff_bytes_per_file
        max_bytes = self.settings.github_sync_max_total_bytes
        max_requests = self.settings.github_sync_max_api_requests
        max_duration = self.settings.github_sync_max_duration_seconds

        started = time.monotonic()
        api_requests = 0
        total_bytes = 0
        partial = False
        warnings: list[str] = []
        seen_warnings: set[str] = set()
        known_shas = known_commit_shas or set()

        def _warn_once(msg: str) -> None:
            if msg not in seen_warnings:
                seen_warnings.add(msg)
                warnings.append(msg)

        def _budget_ok() -> bool:
            nonlocal partial
            if api_requests >= max_requests:
                partial = True
                _warn_once("Reached configured API request cap for single sync.")
                return False
            if total_bytes >= max_bytes:
                partial = True
                _warn_once("Reached configured byte budget cap for single sync.")
                return False
            if (time.monotonic() - started) >= max_duration:
                partial = True
                _warn_once("Reached configured duration limit for single sync.")
                return False
            return True

        client_kwargs: dict[str, object] = {"timeout": self.timeout_seconds, "follow_redirects": False}
        if self.transport is not None:
            client_kwargs["transport"] = self.transport

        with httpx.Client(**client_kwargs) as client:  # type: ignore[arg-type]
            # 1. Repo metadata
            resp_repo, b_repo = self._safe_request(client, f"{self.api_base}/repos/{owner}/{repo}")
            api_requests += 1
            total_bytes += b_repo
            repo_json = resp_repo.json()
            if repo_json.get("private", False):
                raise AppError("private_repo_unsupported", "Private repositories are not supported in the MVP.", 403)
            lic = repo_json.get("license") or {}
            actual_default_branch = str(repo_json.get("default_branch", "main"))
            target_branch = branch or actual_default_branch
            repo_meta = PublicRepoMetadata(
                repo_url=normalized_url,
                owner=owner,
                repo_name=repo,
                full_name=str(repo_json.get("full_name", f"{owner}/{repo}")),
                default_branch=target_branch,
                description=str(repo_json.get("description") or "")[:2000],
                is_private=False,
                stargazers_count=int(repo_json.get("stargazers_count") or 0),
                language=(str(repo_json.get("language")) if repo_json.get("language") else None),
                license_name=(str(lic.get("spdx_id") or lic.get("name")) if isinstance(lic, dict) and (lic.get("spdx_id") or lic.get("name")) else None),
                archived=bool(repo_json.get("archived", False)),
            )

            # 2. Paginated commits with optional ETag
            commits_list: list[PublicCommitSummary] = []
            next_commits_etag = etag_commits
            commits_not_modified = False
            force_push_detected = False
            per_page = min(max_commits, 30)
            commits_url: str | None = (
                f"{self.api_base}/repos/{owner}/{repo}/commits?sha={target_branch}&per_page={per_page}"
            )
            raw_commit_heads: list[dict] = []
            seen_cursor = False

            while commits_url and len(raw_commit_heads) < max_commits and _budget_ok():
                try:
                    c_resp, b_c = self._safe_request(
                        client,
                        commits_url,
                        etag=etag_commits if len(raw_commit_heads) == 0 else None,
                    )
                except AppError as exc:
                    if exc.code == "repo_not_found" and len(raw_commit_heads) == 0:
                        raise AppError(
                            "branch_not_found",
                            (
                                f"Branch '{target_branch}' was not found on public repository "
                                f"'{repo_meta.full_name}'. Repository default branch is "
                                f"'{actual_default_branch}'."
                            ),
                            404,
                        ) from exc
                    raise
                api_requests += 1
                total_bytes += b_c
                if c_resp.status_code == 304:
                    commits_not_modified = True
                    break
                if c_resp.headers.get("ETag") and len(raw_commit_heads) == 0:
                    next_commits_etag = c_resp.headers.get("ETag")
                page_items = c_resp.json()
                if not isinstance(page_items, list) or not page_items:
                    break
                for item in page_items:
                    if not isinstance(item, dict):
                        continue
                    sha = str(item.get("sha") or "")
                    if cursor_sha and sha == cursor_sha:
                        seen_cursor = True
                    raw_commit_heads.append(item)
                    if len(raw_commit_heads) >= max_commits:
                        break
                commits_url = self._next_page_url(c_resp)

            if cursor_sha and raw_commit_heads and not seen_cursor and not commits_not_modified:
                force_push_detected = True

            for head in raw_commit_heads:
                sha = str(head.get("sha") or "").strip()[:40]
                if not sha:
                    continue
                commit_obj = head.get("commit") if isinstance(head.get("commit"), dict) else {}
                author_obj = commit_obj.get("author") if isinstance(commit_obj.get("author"), dict) else {}
                committer_obj = commit_obj.get("committer") if isinstance(commit_obj.get("committer"), dict) else {}
                gh_author = head.get("author") if isinstance(head.get("author"), dict) else {}
                full_msg = str(commit_obj.get("message") or "")[:8000]
                title_line = (full_msg.splitlines()[0] if full_msg else sha)[:300]

                files_norm: list[PublicChangedFileSummary] = []
                add_cnt = 0
                del_cnt = 0
                detail_complete = False
                bounded_complete = False
                total_files_available = 0

                if isinstance(head.get("files"), list):
                    raw_head_files = head["files"]
                    total_files_available = len(raw_head_files)
                    files_norm = self._normalize_files(raw_head_files, max_files=max_files, max_diff_bytes=max_diff)
                    bounded_complete = total_files_available <= max_files and len(files_norm) == total_files_available
                    detail_complete = bounded_complete and not any(f.diff_truncated for f in files_norm)
                    stats = head.get("stats") if isinstance(head.get("stats"), dict) else {}
                    add_cnt = int(stats.get("additions") or sum(f.additions for f in files_norm))
                    del_cnt = int(stats.get("deletions") or sum(f.deletions for f in files_norm))
                elif sha in known_shas:
                    # Skip re-fetching commit detail JSON explicitly marked complete or intentionally bounded in this project.
                    files_norm = []
                    detail_complete = True
                    bounded_complete = True
                elif _budget_ok():
                    try:
                        det_resp, b_det = self._safe_request(
                            client, f"{self.api_base}/repos/{owner}/{repo}/commits/{sha}"
                        )
                        api_requests += 1
                        total_bytes += b_det
                        det_json = det_resp.json()
                        if not isinstance(det_json, dict):
                            det_json = {}
                        raw_det_files = det_json.get("files") if isinstance(det_json.get("files"), list) else []
                        total_files_available = len(raw_det_files)
                        files_norm = self._normalize_files(
                            raw_det_files,
                            max_files=max_files,
                            max_diff_bytes=max_diff,
                        )
                        bounded_complete = (
                            total_files_available <= max_files and len(files_norm) == total_files_available
                        )
                        detail_complete = bounded_complete and not any(f.diff_truncated for f in files_norm)
                        stats = det_json.get("stats") if isinstance(det_json.get("stats"), dict) else {}
                        add_cnt = int(stats.get("additions") or sum(f.additions for f in files_norm))
                        del_cnt = int(stats.get("deletions") or sum(f.deletions for f in files_norm))
                    except AppError as exc:
                        partial = True
                        detail_complete = False
                        bounded_complete = False
                        _warn_once(f"Partial commit detail skip for {sha[:7]}: {exc.code}")

                commits_list.append(
                    PublicCommitSummary(
                        sha=sha,
                        title=title_line,
                        message=full_msg,
                        author_name=str(author_obj.get("name") or "")[:160],
                        author_login=(str(gh_author.get("login"))[:120] if gh_author.get("login") else None),
                        committer_name=str(committer_obj.get("name") or "")[:160],
                        committed_at=(str(author_obj.get("date") or committer_obj.get("date") or "") or None),
                        html_url=str(head.get("html_url") or f"{normalized_url}/commit/{sha}")[:500],
                        additions=max(0, add_cnt),
                        deletions=max(0, del_cnt),
                        files=files_norm,
                        detail_complete=detail_complete,
                        bounded_complete=bounded_complete,
                        total_files_available=total_files_available,
                    )
                )

            # 2b. Recover pending incomplete commits even when commit-list returned 304 Not Modified
            seen_head_shas = {
                str(h.get("sha") or "").strip()[:40]
                for h in raw_commit_heads
                if isinstance(h, dict) and h.get("sha")
            }
            for raw_pending_sha in (pending_commit_shas or []):
                p_sha = str(raw_pending_sha or "").strip()[:40]
                if not p_sha or p_sha in seen_head_shas or p_sha in known_shas:
                    continue
                if not _budget_ok():
                    partial = True
                    break
                try:
                    det_resp, b_det = self._safe_request(
                        client, f"{self.api_base}/repos/{owner}/{repo}/commits/{p_sha}"
                    )
                    api_requests += 1
                    total_bytes += b_det
                    det_json = det_resp.json()
                    if not isinstance(det_json, dict):
                        det_json = {}
                    raw_det_files = det_json.get("files") if isinstance(det_json.get("files"), list) else []
                    total_files_available = len(raw_det_files)
                    files_norm = self._normalize_files(
                        raw_det_files,
                        max_files=max_files,
                        max_diff_bytes=max_diff,
                    )
                    p_bounded_complete = (
                        total_files_available <= max_files and len(files_norm) == total_files_available
                    )
                    detail_complete = p_bounded_complete and not any(f.diff_truncated for f in files_norm)
                    commit_obj = det_json.get("commit") if isinstance(det_json.get("commit"), dict) else {}
                    author_obj = commit_obj.get("author") if isinstance(commit_obj.get("author"), dict) else {}
                    committer_obj = commit_obj.get("committer") if isinstance(commit_obj.get("committer"), dict) else {}
                    gh_author = det_json.get("author") if isinstance(det_json.get("author"), dict) else {}
                    full_msg = str(commit_obj.get("message") or "")[:8000]
                    title_line = (full_msg.splitlines()[0] if full_msg else p_sha)[:300]
                    stats = det_json.get("stats") if isinstance(det_json.get("stats"), dict) else {}
                    add_cnt = int(stats.get("additions") or sum(f.additions for f in files_norm))
                    del_cnt = int(stats.get("deletions") or sum(f.deletions for f in files_norm))
                    commits_list.append(
                        PublicCommitSummary(
                            sha=p_sha,
                            title=title_line,
                            message=full_msg,
                            author_name=str(author_obj.get("name") or "")[:160],
                            author_login=(str(gh_author.get("login"))[:120] if gh_author.get("login") else None),
                            committer_name=str(committer_obj.get("name") or "")[:160],
                            committed_at=(str(author_obj.get("date") or committer_obj.get("date") or "") or None),
                            html_url=str(det_json.get("html_url") or f"{normalized_url}/commit/{p_sha}")[:500],
                            additions=max(0, add_cnt),
                            deletions=max(0, del_cnt),
                            files=files_norm,
                            detail_complete=detail_complete,
                            bounded_complete=p_bounded_complete,
                            total_files_available=total_files_available,
                        )
                    )
                    seen_head_shas.add(p_sha)
                except AppError as exc:
                    partial = True
                    _warn_once(f"Partial commit detail skip for {p_sha[:7]}: {exc.code}")

            # 3. Paginated pull requests with optional ETag
            prs_list: list[PublicPullRequestSummary] = []
            next_pulls_etag = etag_pulls
            pulls_not_modified = False
            pulls_url: str | None = (
                f"{self.api_base}/repos/{owner}/{repo}/pulls?state=all&sort=updated&direction=desc&per_page={min(max_pulls, 30)}"
            )
            raw_prs: list[dict] = []

            while pulls_url and len(raw_prs) < max_pulls and _budget_ok():
                p_resp, b_p = self._safe_request(
                    client,
                    pulls_url,
                    etag=etag_pulls if len(raw_prs) == 0 else None,
                )
                api_requests += 1
                total_bytes += b_p
                if p_resp.status_code == 304:
                    pulls_not_modified = True
                    break
                if p_resp.headers.get("ETag") and len(raw_prs) == 0:
                    next_pulls_etag = p_resp.headers.get("ETag")
                page_prs = p_resp.json()
                if not isinstance(page_prs, list) or not page_prs:
                    break
                for pr_item in page_prs:
                    if isinstance(pr_item, dict):
                        raw_prs.append(pr_item)
                        if len(raw_prs) >= max_pulls:
                            break
                pulls_url = self._next_page_url(p_resp)

            for pr in raw_prs:
                pr_num = int(pr.get("number") or 0)
                if pr_num <= 0:
                    continue
                user_obj = pr.get("user") if isinstance(pr.get("user"), dict) else {}
                base_obj = pr.get("base") if isinstance(pr.get("base"), dict) else {}
                head_obj = pr.get("head") if isinstance(pr.get("head"), dict) else {}
                merged_at = str(pr.get("merged_at") or "") or None
                raw_state = str(pr.get("state") or "open").lower()
                is_merged = bool(merged_at or pr.get("merged", False))
                norm_state = "merged" if is_merged else ("closed" if raw_state == "closed" else "open")

                pr_commit_shas: list[str] = []
                if isinstance(pr.get("commits_list"), list):
                    pr_commit_shas = [str(c)[:40] for c in pr["commits_list"] if c]
                elif _budget_ok():
                    try:
                        prc_resp, b_prc = self._safe_request(
                            client, f"{self.api_base}/repos/{owner}/{repo}/pulls/{pr_num}/commits?per_page=20"
                        )
                        api_requests += 1
                        total_bytes += b_prc
                        prc_items = prc_resp.json()
                        if isinstance(prc_items, list):
                            pr_commit_shas = [
                                str(c.get("sha"))[:40]
                                for c in prc_items
                                if isinstance(c, dict) and c.get("sha")
                            ]
                    except AppError:
                        partial = True

                pr_files: list[PublicChangedFileSummary] = []
                if isinstance(pr.get("files"), list):
                    pr_files = self._normalize_files(pr["files"], max_files=max_files, max_diff_bytes=max_diff)
                elif _budget_ok():
                    try:
                        prf_resp, b_prf = self._safe_request(
                            client, f"{self.api_base}/repos/{owner}/{repo}/pulls/{pr_num}/files?per_page=30"
                        )
                        api_requests += 1
                        total_bytes += b_prf
                        prf_items = prf_resp.json()
                        if isinstance(prf_items, list):
                            pr_files = self._normalize_files(
                                prf_items, max_files=max_files, max_diff_bytes=max_diff
                            )
                    except AppError:
                        partial = True

                rev_summary = {
                    "requested_reviewers": [
                        str(r.get("login"))
                        for r in (pr.get("requested_reviewers") or [])
                        if isinstance(r, dict) and r.get("login")
                    ][:8],
                    "merge_commit_sha": pr.get("merge_commit_sha"),
                }
                prs_list.append(
                    PublicPullRequestSummary(
                        pr_number=pr_num,
                        title=str(pr.get("title") or f"PR #{pr_num}")[:300],
                        description=str(pr.get("body") or "")[:8000],
                        state=norm_state,
                        is_merged=is_merged,
                        author_login=(str(user_obj.get("login"))[:120] if user_obj.get("login") else None),
                        base_branch=str(base_obj.get("ref") or target_branch)[:128],
                        head_branch=str(head_obj.get("ref") or "")[:128],
                        merge_commit_sha=(str(pr.get("merge_commit_sha"))[:40] if pr.get("merge_commit_sha") else None),
                        commit_shas=pr_commit_shas,
                        review_summary=rev_summary,
                        html_url=str(pr.get("html_url") or f"{normalized_url}/pull/{pr_num}")[:500],
                        opened_at=(str(pr.get("created_at") or "") or None),
                        merged_at=merged_at,
                        closed_at=(str(pr.get("closed_at") or "") or None),
                        files=pr_files,
                    )
                )

        return PublicRepoSyncPayload(
            repo=repo_meta,
            commits=commits_list,
            pull_requests=prs_list,
            etag_commits=next_commits_etag,
            etag_pulls=next_pulls_etag,
            not_modified=bool(commits_not_modified and pulls_not_modified),
            force_push_detected=force_push_detected,
            api_requests_made=api_requests,
            bytes_fetched=total_bytes,
            partial=partial,
            warnings=warnings,
        )


def fetch_public_github_metadata(
    raw_url: str,
    timeout_seconds: float = 10.0,
) -> PublicRepoMetadata:
    """Backward-compatible helper fetching public GitHub repository metadata via SSRF guards."""
    return PublicGitHubClient(timeout_seconds=timeout_seconds).fetch_repo_metadata(raw_url)
