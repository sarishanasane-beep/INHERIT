"""Regression tests for GitHub sync byte-budget deduplication and incremental known_commit_shas retries."""

from __future__ import annotations

import httpx

from backend.app.core.config import Settings
from backend.app.integrations.github_public import PublicGitHubClient


def test_byte_budget_warning_deduplicated_across_many_commits() -> None:
    commits_list = [
        {"sha": f"{i:040x}", "commit": {"message": f"Commit {i}", "author": {"name": "Dev"}}}
        for i in range(1, 21)
    ]

    def _handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/repos/org/repo":
            return httpx.Response(200, json={"full_name": "org/repo", "default_branch": "master", "private": False})
        if path == "/repos/org/repo/commits":
            return httpx.Response(200, json=commits_list)
        if path.startswith("/repos/org/repo/commits/"):
            # ~5 KB payload each; with max_total_bytes=8192 only 1 detail fetch succeeds
            return httpx.Response(
                200,
                json={
                    "stats": {"additions": 10, "deletions": 2},
                    "files": [{"filename": "a.py", "status": "modified", "additions": 10, "deletions": 2, "patch": "x" * 5000}],
                },
            )
        return httpx.Response(200, json=[])

    settings = Settings(inherit_env="test", github_sync_max_total_bytes=8_192)
    client = PublicGitHubClient(settings=settings, transport=httpx.MockTransport(_handler))
    payload = client.sync_repository("https://github.com/org/repo", branch="master")

    assert payload.partial is True
    assert len(payload.commits) == 20
    budget_warnings = [w for w in payload.warnings if "byte budget cap" in w]
    assert len(budget_warnings) == 1, f"Expected deduplicated warning, got: {payload.warnings}"


def test_incremental_retry_skips_known_commit_shas_and_advances() -> None:
    fetched_details: list[str] = []
    sha1 = "1" * 40
    sha2 = "2" * 40

    def _handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/repos/org/repo":
            return httpx.Response(200, json={"full_name": "org/repo", "default_branch": "master", "private": False})
        if path == "/repos/org/repo/commits":
            return httpx.Response(
                200,
                json=[
                    {"sha": sha1, "commit": {"message": "First", "author": {"name": "Dev"}}},
                    {"sha": sha2, "commit": {"message": "Second", "author": {"name": "Dev"}}},
                ],
            )
        if path == f"/repos/org/repo/commits/{sha1}":
            fetched_details.append(sha1)
            return httpx.Response(200, json={"files": [{"filename": "one.py", "status": "added", "additions": 5, "deletions": 0}]})
        if path == f"/repos/org/repo/commits/{sha2}":
            fetched_details.append(sha2)
            return httpx.Response(200, json={"files": [{"filename": "two.py", "status": "added", "additions": 7, "deletions": 0}]})
        return httpx.Response(200, json=[])

    settings = Settings(inherit_env="test")
    client = PublicGitHubClient(settings=settings, transport=httpx.MockTransport(_handler))
    payload = client.sync_repository(
        "https://github.com/org/repo",
        branch="master",
        known_commit_shas={sha1},
    )

    assert fetched_details == [sha2], "Already-known commit detail must not be re-fetched"
    by_sha = {c.sha: c for c in payload.commits}
    assert by_sha[sha1].files == []
    assert len(by_sha[sha2].files) == 1
    assert by_sha[sha2].files[0].file_path == "two.py"


def test_default_sync_byte_budget_is_bounded_and_increased() -> None:
    settings = Settings(inherit_env="test")
    assert settings.github_sync_max_total_bytes == 1_500_000
    assert settings.github_sync_max_total_bytes <= 5_000_000


def test_partial_10_file_commit_is_not_marked_complete_and_retry_fetches_all_10(tmp_path) -> None:
    """10-file commit capped to 4 on sync 1 must NOT enter known_commit_shas; sync 2 fetches all 10."""
    import json
    from sqlalchemy import select
    from backend.app.db.base import Base
    from backend.app.db.session import create_db_engine, create_session_factory
    from backend.app.models.github import RepositoryChangedFile, RepositoryCommit
    from backend.app.models.tenancy import Organization, Project, User
    from backend.app.services.github_sync_service import (
        connect_project_github_repository,
        execute_repository_sync,
    )

    sha = "a" * 40
    all_10_files = [
        {"filename": f"src/mod_{i}.py", "status": "modified", "additions": 2, "deletions": 1}
        for i in range(10)
    ]

    def _handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/repos/org/repo":
            return httpx.Response(200, json={"full_name": "org/repo", "default_branch": "master", "private": False})
        if path == "/repos/org/repo/commits":
            return httpx.Response(200, json=[{"sha": sha, "commit": {"message": "Big commit", "author": {"name": "Dev"}}}])
        if path == f"/repos/org/repo/commits/{sha}":
            return httpx.Response(200, json={"files": all_10_files, "stats": {"additions": 20, "deletions": 10}})
        return httpx.Response(200, json=[])

    engine = create_db_engine(f"sqlite:///{tmp_path / 'gh_partial.db'}")
    Base.metadata.create_all(engine)
    Session = create_session_factory(engine)
    transport = httpx.MockTransport(_handler)

    with Session() as db:
        user = User(id="u1", external_subject="s1", email="d@ex.com", display_name="Dev")
        org = Organization(id="o1", name="Org", slug="org", owner_user_id="u1")
        proj = Project(id="p1", organization_id="o1", name="Proj", slug="proj", created_by_user_id="u1")
        db.add(user)
        db.flush()
        db.add(org)
        db.flush()
        db.add(proj)
        db.flush()
        repo, _ = connect_project_github_repository(
            db, organization_id="o1", project_id="p1", actor_user_id="u1",
            repo_url="https://github.com/org/repo", branch="master",
        )
        # First sync capped to 4 files per commit
        s1 = Settings(inherit_env="test", github_sync_max_files_per_commit=4)
        execute_repository_sync(
            db, organization_id="o1", project_id="p1", repository_id=repo.id,
            actor_user_id="u1", settings=s1, transport=transport,
        )
        db.flush()
        c_row = db.scalar(select(RepositoryCommit).where(RepositoryCommit.sha == sha))
        assert c_row is not None
        assert c_row.changed_files_count == 4
        assert json.loads(c_row.raw_metadata_json)["detail_complete"] is False

        # Second sync with full limit must RE-FETCH and persist all 10 files (not skip!)
        s2 = Settings(inherit_env="test", github_sync_max_files_per_commit=40)
        execute_repository_sync(
            db, organization_id="o1", project_id="p1", repository_id=repo.id,
            actor_user_id="u1", settings=s2, transport=transport,
        )
        db.flush()
        db.refresh(c_row)
        assert c_row.changed_files_count == 10
        assert json.loads(c_row.raw_metadata_json)["detail_complete"] is True
        stored_files = list(db.scalars(select(RepositoryChangedFile).where(RepositoryChangedFile.commit_id == c_row.id)).all())
        assert len(stored_files) == 10

    engine.dispose()


def test_interrupted_commit_detail_does_not_advance_cursor_or_mark_complete(tmp_path) -> None:
    """HTTP 500 during commit detail sets partial=True and preserves prior sync_cursor_sha."""
    import json
    from sqlalchemy import select
    from backend.app.db.base import Base
    from backend.app.db.session import create_db_engine, create_session_factory
    from backend.app.models.github import RepositoryCommit
    from backend.app.models.tenancy import Organization, Project, User
    from backend.app.services.github_sync_service import (
        connect_project_github_repository,
        execute_repository_sync,
    )

    sha_new = "b" * 40
    prior_cursor = "0" * 40

    def _handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/repos/org/repo":
            return httpx.Response(200, json={"full_name": "org/repo", "default_branch": "master", "private": False})
        if path == "/repos/org/repo/commits":
            return httpx.Response(200, json=[{"sha": sha_new, "commit": {"message": "New commit", "author": {"name": "Dev"}}}])
        if path == f"/repos/org/repo/commits/{sha_new}":
            return httpx.Response(500, json={"message": "Internal error"})
        return httpx.Response(200, json=[])

    engine = create_db_engine(f"sqlite:///{tmp_path / 'gh_interrupt.db'}")
    Base.metadata.create_all(engine)
    Session = create_session_factory(engine)
    with Session() as db:
        user = User(id="u1", external_subject="s1", email="d@ex.com", display_name="Dev")
        org = Organization(id="o1", name="Org", slug="org", owner_user_id="u1")
        proj = Project(id="p1", organization_id="o1", name="Proj", slug="proj", created_by_user_id="u1")
        db.add(user)
        db.flush()
        db.add(org)
        db.flush()
        db.add(proj)
        db.flush()
        repo, _ = connect_project_github_repository(
            db, organization_id="o1", project_id="p1", actor_user_id="u1",
            repo_url="https://github.com/org/repo", branch="master",
        )
        repo.sync_cursor_sha = prior_cursor
        db.flush()

        settings = Settings(inherit_env="test")
        execute_repository_sync(
            db, organization_id="o1", project_id="p1", repository_id=repo.id,
            actor_user_id="u1", settings=settings, transport=httpx.MockTransport(_handler),
        )
        db.flush()
        db.refresh(repo)
        assert repo.connection_status == "partial"
        assert repo.sync_cursor_sha == prior_cursor, "Checkpoint must NOT advance past interrupted work"
        c_row = db.scalar(select(RepositoryCommit).where(RepositoryCommit.sha == sha_new))
        assert c_row is not None
        assert json.loads(c_row.raw_metadata_json)["detail_complete"] is False

    engine.dispose()
