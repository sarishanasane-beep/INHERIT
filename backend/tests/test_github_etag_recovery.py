"""Part 20.7.4 regression tests for ETag persistence guards and HTTP 304 incomplete-commit recovery."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
from sqlalchemy import select

from backend.app.core.config import Settings
from backend.app.db.base import Base
from backend.app.db.session import create_db_engine, create_session_factory
from backend.app.models.github import RepositoryChangedFile, RepositoryCommit
from backend.app.models.knowledge import SourceRecordModel
from backend.app.models.tenancy import Organization, Project, User
from backend.app.services.github_sync_service import (
    connect_project_github_repository,
    execute_repository_sync,
)


def _setup_repo(tmp_path: Path, name: str):
    engine = create_db_engine(f"sqlite:///{tmp_path / name}")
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
            db,
            organization_id="o1",
            project_id="p1",
            actor_user_id="u1",
            repo_url="https://github.com/org/repo",
            branch="master",
        )
        db.commit()
        repo_id = repo.id
    return engine, Session, repo_id


def test_partial_sync_does_not_persist_etags(tmp_path: Path) -> None:
    engine, Session, repo_id = _setup_repo(tmp_path, "etag_partial.db")
    sha = "a" * 40

    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/repos/org/repo":
            return httpx.Response(200, json={"full_name": "org/repo", "default_branch": "master", "private": False})
        if request.url.path == "/repos/org/repo/commits":
            return httpx.Response(
                200,
                json=[{"sha": sha, "commit": {"message": "Commit A", "author": {"name": "Dev"}}}],
                headers={"ETag": '"etag-partial-commits"'},
            )
        if request.url.path == f"/repos/org/repo/commits/{sha}":
            return httpx.Response(500, json={"message": "Transient error"})
        if request.url.path == "/repos/org/repo/pulls":
            return httpx.Response(200, json=[], headers={"ETag": '"etag-partial-pulls"'})
        return httpx.Response(200, json=[])

    with Session() as db:
        from backend.app.models.github import ProjectRepository
        repo = db.get(ProjectRepository, repo_id)
        assert repo is not None
        repo.etag_commits = None
        repo.etag_pulls = None
        db.flush()
        execute_repository_sync(
            db,
            organization_id="o1",
            project_id="p1",
            repository_id=repo_id,
            actor_user_id="u1",
            settings=Settings(inherit_env="test"),
            transport=httpx.MockTransport(_handler),
        )
        db.refresh(repo)
        assert repo.connection_status == "partial"
        assert repo.etag_commits is None
        assert repo.etag_pulls is None
    engine.dispose()


def test_304_with_legacy_incomplete_commit_recovers_and_marks_complete(tmp_path: Path) -> None:
    engine, Session, repo_id = _setup_repo(tmp_path, "etag_recover.db")
    sha_done = "1" * 40
    sha_legacy = "2" * 40
    fetched: list[str] = []

    with Session() as db:
        from backend.app.models.github import ProjectRepository
        repo = db.get(ProjectRepository, repo_id)
        assert repo is not None
        repo.etag_commits = '"old-etag"'
        repo.etag_pulls = '"old-pr-etag"'
        src1 = SourceRecordModel(
            organization_id="o1", project_id="p1", source_type="github_commit",
            title="Done", content="Done", version="1", external_ref=f"gh_commit:{repo_id}:{sha_done}",
        )
        src2 = SourceRecordModel(
            organization_id="o1", project_id="p1", source_type="github_commit",
            title="Legacy", content="Legacy", version="2", external_ref=f"gh_commit:{repo_id}:{sha_legacy}",
        )
        db.add_all([src1, src2])
        db.flush()
        db.add(
            RepositoryCommit(
                organization_id="o1", project_id="p1", project_repository_id=repo_id,
                sha=sha_done, branch="master", title="Done", message="Done",
                changed_files_count=1, source_record_id=src1.id,
                raw_metadata_json=json.dumps({"branch": "master", "detail_complete": True, "total_files_available": 1}),
            )
        )
        # Legacy row has NO detail_complete key
        db.add(
            RepositoryCommit(
                organization_id="o1", project_id="p1", project_repository_id=repo_id,
                sha=sha_legacy, branch="master", title="Legacy", message="Legacy",
                changed_files_count=0, source_record_id=src2.id,
                raw_metadata_json=json.dumps({"branch": "master"}),
            )
        )
        db.commit()

    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/repos/org/repo":
            return httpx.Response(200, json={"full_name": "org/repo", "default_branch": "master", "private": False})
        if request.url.path == "/repos/org/repo/commits":
            return httpx.Response(304)
        if request.url.path == "/repos/org/repo/pulls":
            return httpx.Response(304)
        if request.url.path == f"/repos/org/repo/commits/{sha_done}":
            fetched.append(sha_done)
            return httpx.Response(200, json={"files": []})
        if request.url.path == f"/repos/org/repo/commits/{sha_legacy}":
            fetched.append(sha_legacy)
            return httpx.Response(
                200,
                json={
                    "commit": {"message": "Legacy recovered", "author": {"name": "Dev"}},
                    "stats": {"additions": 4, "deletions": 1},
                    "files": [{"filename": "app/recovered.py", "status": "added", "additions": 4, "deletions": 1}],
                },
            )
        return httpx.Response(200, json=[])

    with Session() as db:
        from backend.app.models.github import ProjectRepository
        run = execute_repository_sync(
            db,
            organization_id="o1",
            project_id="p1",
            repository_id=repo_id,
            actor_user_id="u1",
            settings=Settings(inherit_env="test"),
            transport=httpx.MockTransport(_handler),
        )
        db.flush()
        repo = db.get(ProjectRepository, repo_id)
        assert repo is not None
        assert fetched == [sha_legacy], "Must recover legacy incomplete commit and skip already-complete commit"
        assert run.status == "succeeded"
        assert repo.connection_status == "synced"
        c_leg = db.scalar(select(RepositoryCommit).where(RepositoryCommit.sha == sha_legacy))
        assert c_leg is not None
        assert c_leg.changed_files_count == 1
        assert json.loads(c_leg.raw_metadata_json)["detail_complete"] is True
        files = list(db.scalars(select(RepositoryChangedFile).where(RepositoryChangedFile.commit_id == c_leg.id)).all())
        assert len(files) == 1 and files[0].file_path == "app/recovered.py"
    engine.dispose()


def test_304_with_no_pending_work_is_clean_noop_success(tmp_path: Path) -> None:
    engine, Session, repo_id = _setup_repo(tmp_path, "etag_noop.db")

    with Session() as db:
        from backend.app.models.github import ProjectRepository
        repo = db.get(ProjectRepository, repo_id)
        assert repo is not None
        repo.etag_commits = '"fresh-etag"'
        repo.etag_pulls = '"fresh-pr-etag"'
        db.commit()

    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/repos/org/repo":
            return httpx.Response(200, json={"full_name": "org/repo", "default_branch": "master", "private": False})
        if request.url.path in {"/repos/org/repo/commits", "/repos/org/repo/pulls"}:
            return httpx.Response(304)
        return httpx.Response(200, json=[])

    with Session() as db:
        from backend.app.models.github import ProjectRepository
        run = execute_repository_sync(
            db,
            organization_id="o1",
            project_id="p1",
            repository_id=repo_id,
            actor_user_id="u1",
            settings=Settings(inherit_env="test"),
            transport=httpx.MockTransport(_handler),
        )
        repo = db.get(ProjectRepository, repo_id)
        assert repo is not None
        assert run.status == "succeeded"
        assert repo.connection_status == "synced"
        assert run.commits_fetched == 0
        assert run.files_processed == 0
    engine.dispose()
