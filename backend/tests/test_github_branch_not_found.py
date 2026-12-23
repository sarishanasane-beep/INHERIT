"""Regression test ensuring missing GitHub branch reports branch_not_found with actual default_branch."""

from __future__ import annotations

import httpx
import pytest

from backend.app.core.config import Settings
from backend.app.core.errors import AppError
from backend.app.integrations.github_public import PublicGitHubClient


def test_sync_repository_distinguishes_branch_404_from_repo_404() -> None:
    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/repos/sarishanasane-beep/INHERIT":
            return httpx.Response(
                200,
                json={
                    "full_name": "sarishanasane-beep/INHERIT",
                    "default_branch": "master",
                    "private": False,
                    "description": "INHERIT repo",
                },
            )
        if request.url.path == "/repos/sarishanasane-beep/INHERIT/commits":
            sha = request.url.params.get("sha")
            if sha == "main":
                return httpx.Response(404, json={"message": "No commit found for SHA: main"})
            return httpx.Response(200, json=[])
        return httpx.Response(200, json=[])

    settings = Settings(inherit_env="test")
    client = PublicGitHubClient(settings=settings, transport=httpx.MockTransport(_handler))

    with pytest.raises(AppError) as exc_info:
        client.sync_repository("https://github.com/sarishanasane-beep/INHERIT", branch="main")

    assert exc_info.value.code == "branch_not_found"
    assert exc_info.value.status_code == 404
    assert "main" in exc_info.value.message
    assert "master" in exc_info.value.message
