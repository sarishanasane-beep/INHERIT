"""Tenant-isolated GitHub contribution synchronization, provenance linking, and Code Map synthesis."""

from __future__ import annotations

import json
import posixpath

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.config import Settings, get_settings
from backend.app.core.errors import AppError, ForbiddenError, NotFoundError, ValidationDomainError
from backend.app.db.base import utc_now
from backend.app.integrations.github_analysis import (
    classify_file_path,
    compute_knowledge_risk_signals,
    extract_bounded_static_imports,
    infer_code_map_node_type,
    suggest_contribution_links,
)
from backend.app.integrations.github_public import (
    PublicChangedFileSummary,
    PublicGitHubClient,
    parse_github_owner_repo,
    parse_iso_timestamp,
)
from backend.app.models.collaboration import Conversation, Task
from backend.app.models.github import (
    ContributionLink,
    ProjectRepository,
    RepositoryChangedFile,
    RepositoryCommit,
    RepositoryPullRequest,
    RepositorySyncRun,
)
from backend.app.models.handover import HandoverVersion
from backend.app.models.knowledge import (
    CodeComponent,
    CodeRelationship,
    KnowledgeFact,
    OpenQuestion,
    SourceRecordModel,
    TechnicalDecision,
)
from backend.app.models.operations import BackgroundJob, IntegrationConnection
from backend.app.models.tenancy import Project
from backend.app.repositories.tenant import get_scoped_or_404
from backend.app.services.audit import record_audit_log
from worker.runner import enqueue_tenant_job

_MAX_CODEMAP_FILES_PER_REPO = 80
_VALID_LINK_TARGETS: dict[str, type] = {
    "task": Task,
    "decision": TechnicalDecision,
    "open_question": OpenQuestion,
    "knowledge_fact": KnowledgeFact,
    "handover_version": HandoverVersion,
    "conversation": Conversation,
    "code_component": CodeComponent,
}


def _upsert_source_record(
    db: Session,
    *,
    organization_id: str,
    project_id: str,
    source_type: str,
    title: str,
    content: str,
    version: str,
    external_ref: str,
) -> SourceRecordModel:
    existing = db.scalar(
        select(SourceRecordModel).where(
            SourceRecordModel.organization_id == organization_id,
            SourceRecordModel.project_id == project_id,
            SourceRecordModel.source_type == source_type,
            SourceRecordModel.external_ref == external_ref,
        )
    )
    if existing is not None:
        existing.title = title[:300]
        existing.content = content
        existing.version = version[:64]
        db.flush()
        return existing

    src = SourceRecordModel(
        organization_id=organization_id,
        project_id=project_id,
        source_type=source_type[:40],
        title=title[:300],
        content=content,
        version=version[:64],
        origin="imported_external",
        external_ref=external_ref[:255],
        processing_status="ready",
    )
    db.add(src)
    db.flush()
    return src


def connect_project_github_repository(
    db: Session,
    *,
    organization_id: str,
    project_id: str,
    actor_user_id: str,
    repo_url: str,
    branch: str = "main",
) -> tuple[ProjectRepository, IntegrationConnection]:
    """Validate and connect a public GitHub repository idempotently for a project."""
    normalized_url, owner, repo_name = parse_github_owner_repo(repo_url)
    project = get_scoped_or_404(
        db, Project, project_id, organization_id, detail="Project not found."
    )
    project.repository_url = normalized_url

    conn = db.scalar(
        select(IntegrationConnection).where(
            IntegrationConnection.organization_id == organization_id,
            IntegrationConnection.project_id == project_id,
            IntegrationConnection.provider == "github_public",
            IntegrationConnection.repo_url == normalized_url,
        )
    )
    if conn is None:
        conn = IntegrationConnection(
            organization_id=organization_id,
            project_id=project_id,
            provider="github_public",
            repo_url=normalized_url,
            branch=branch.strip() or "main",
            status="configured",
        )
        db.add(conn)
        db.flush()
    else:
        conn.branch = branch.strip() or conn.branch
        conn.status = "configured"
        conn.last_error = None

    repo = db.scalar(
        select(ProjectRepository).where(
            ProjectRepository.organization_id == organization_id,
            ProjectRepository.project_id == project_id,
            ProjectRepository.owner == owner,
            ProjectRepository.repo_name == repo_name,
        )
    )
    if repo is None:
        repo = ProjectRepository(
            organization_id=organization_id,
            project_id=project_id,
            integration_connection_id=conn.id,
            owner=owner,
            repo_name=repo_name,
            full_name=f"{owner}/{repo_name}",
            repo_url=normalized_url,
            default_branch=branch.strip() or "main",
            visibility="public",
            description="",
            connection_status="configured",
        )
        db.add(repo)
        db.flush()
    else:
        repo.integration_connection_id = conn.id
        repo.default_branch = branch.strip() or repo.default_branch
        repo.archived_at = None
        repo.connection_status = "configured"
        repo.last_error = None
        db.flush()

    # Seed root repository CodeComponent cleanly
    root_comp = db.scalar(
        select(CodeComponent).where(
            CodeComponent.organization_id == organization_id,
            CodeComponent.project_id == project_id,
            CodeComponent.project_repository_id == repo.id,
            CodeComponent.component_type == "repository",
            CodeComponent.repo_path == "",
        )
    )
    if root_comp is None:
        db.add(
            CodeComponent(
                organization_id=organization_id,
                project_id=project_id,
                name=repo.full_name,
                component_type="repository",
                repo_path="",
                description=f"Connected public GitHub repository ({repo.repo_url}).",
                project_repository_id=repo.id,
                source_ref=f"github_repo:{repo.id}",
                verification_status="verified",
                metadata_json=json.dumps({"repo_url": repo.repo_url, "default_branch": repo.default_branch}),
            )
        )
        db.flush()

    record_audit_log(
        db,
        organization_id,
        actor_user_id,
        "integration.github_connected",
        "project_repository",
        repo.id,
        project_id=project_id,
        metadata={"repo_url": normalized_url, "full_name": repo.full_name},
    )
    return repo, conn


def queue_repository_sync_run(
    db: Session,
    *,
    organization_id: str,
    project_id: str,
    repository_id: str,
    actor_user_id: str,
    trigger_type: str = "manual",
    idempotency_key: str | None = None,
) -> tuple[RepositorySyncRun, BackgroundJob]:
    """Queue an idempotent background synchronization job for a connected repository."""
    repo = get_scoped_or_404(
        db, ProjectRepository, repository_id, organization_id, project_id, "Repository not found."
    )
    if repo.archived_at is not None or repo.connection_status == "disconnected":
        raise ValidationDomainError("Cannot synchronize a disconnected repository.")

    clean_idem = (
        idempotency_key.strip()[:128]
        if idempotency_key and idempotency_key.strip()
        else None
    )
    if clean_idem:
        existing_job = db.scalar(
            select(BackgroundJob).where(
                BackgroundJob.organization_id == organization_id,
                BackgroundJob.idempotency_key == clean_idem,
            )
        )
        if existing_job is not None:
            existing_run = db.scalar(
                select(RepositorySyncRun).where(
                    RepositorySyncRun.organization_id == organization_id,
                    RepositorySyncRun.project_id == project_id,
                    RepositorySyncRun.background_job_id == existing_job.id,
                )
            )
            if existing_run is not None:
                return existing_run, existing_job

    run = RepositorySyncRun(
        organization_id=organization_id,
        project_id=project_id,
        project_repository_id=repo.id,
        triggered_by_user_id=actor_user_id,
        trigger_type=trigger_type,
        status="queued",
    )
    db.add(run)
    db.flush()

    job = enqueue_tenant_job(
        db=db,
        organization_id=organization_id,
        job_type="sync_github_repository",
        project_id=project_id,
        payload={
            "repository_id": repo.id,
            "sync_run_id": run.id,
            "actor_user_id": actor_user_id,
        },
        idempotency_key=clean_idem or f"github-sync:{repo.id}:{run.id}",
    )
    run.background_job_id = job.id
    repo.connection_status = "syncing"
    db.flush()
    return run, job


def _upsert_changed_file(
    db: Session,
    *,
    organization_id: str,
    project_id: str,
    repo: ProjectRepository,
    commit_row: RepositoryCommit | None,
    pr_row: RepositoryPullRequest | None,
    fsum: PublicChangedFileSummary,
    parent_label: str,
) -> tuple[RepositoryChangedFile, list[str]]:
    categories = classify_file_path(fsum.file_path)
    dir_path = posixpath.dirname(fsum.file_path.replace("\\", "/").strip("/")) or "."

    existing: RepositoryChangedFile | None = None
    if commit_row is not None:
        existing = db.scalar(
            select(RepositoryChangedFile).where(
                RepositoryChangedFile.organization_id == organization_id,
                RepositoryChangedFile.project_id == project_id,
                RepositoryChangedFile.project_repository_id == repo.id,
                RepositoryChangedFile.commit_id == commit_row.id,
                RepositoryChangedFile.file_path == fsum.file_path,
            )
        )
    elif pr_row is not None:
        existing = db.scalar(
            select(RepositoryChangedFile).where(
                RepositoryChangedFile.organization_id == organization_id,
                RepositoryChangedFile.project_id == project_id,
                RepositoryChangedFile.project_repository_id == repo.id,
                RepositoryChangedFile.pull_request_id == pr_row.id,
                RepositoryChangedFile.file_path == fsum.file_path,
            )
        )

    ext_ref = f"gh_file:{repo.id}:{(commit_row.sha[:12] if commit_row else f'pr{pr_row.pr_number if pr_row else 0}')}:{fsum.file_path}"
    src_content = (
        f"Changed file `{fsum.file_path}` ({fsum.change_status}, +{fsum.additions}/-{fsum.deletions}) "
        f"in {parent_label}. Categories: {', '.join(categories)}.\n{fsum.diff_excerpt[:2000]}"
    )
    src = _upsert_source_record(
        db,
        organization_id=organization_id,
        project_id=project_id,
        source_type="github_changed_file",
        title=f"GitHub File: {fsum.file_path}",
        content=src_content,
        version=(commit_row.sha[:12] if commit_row else f"pr-{pr_row.pr_number if pr_row else 'sync'}"),
        external_ref=ext_ref,
    )

    if existing is not None:
        existing.change_status = fsum.change_status
        existing.previous_path = fsum.previous_path
        existing.directory_path = dir_path[:300]
        existing.additions = fsum.additions
        existing.deletions = fsum.deletions
        existing.diff_excerpt = fsum.diff_excerpt
        existing.diff_truncated = fsum.diff_truncated
        existing.categories_json = json.dumps(categories)
        existing.source_record_id = src.id
        if pr_row is not None and existing.pull_request_id is None:
            existing.pull_request_id = pr_row.id
        return existing, categories

    row = RepositoryChangedFile(
        organization_id=organization_id,
        project_id=project_id,
        project_repository_id=repo.id,
        commit_id=commit_row.id if commit_row else None,
        pull_request_id=pr_row.id if pr_row else None,
        file_path=fsum.file_path[:400],
        previous_path=fsum.previous_path[:400] if fsum.previous_path else None,
        directory_path=dir_path[:300],
        change_status=fsum.change_status[:32],
        additions=fsum.additions,
        deletions=fsum.deletions,
        diff_excerpt=fsum.diff_excerpt,
        diff_truncated=fsum.diff_truncated,
        categories_json=json.dumps(categories),
        source_record_id=src.id,
    )
    db.add(row)
    db.flush()
    return row, categories


def _upsert_contribution_suggestion(
    db: Session,
    *,
    organization_id: str,
    project_id: str,
    repo_id: str,
    contribution_type: str,
    contribution_id: str,
    target_type: str,
    target_id: str,
    confidence: float,
    rationale: str,
    evidence_source_ids: list[str],
) -> ContributionLink:
    existing = db.scalar(
        select(ContributionLink).where(
            ContributionLink.organization_id == organization_id,
            ContributionLink.project_id == project_id,
            ContributionLink.project_repository_id == repo_id,
            ContributionLink.contribution_type == contribution_type,
            ContributionLink.contribution_id == contribution_id,
            ContributionLink.target_type == target_type,
            ContributionLink.target_id == target_id,
        )
    )
    if existing is not None:
        # Never overwrite human confirmation/rejection or supersede state
        if existing.link_status == "suggested" and existing.origin == "deterministic_rule":
            existing.confidence = confidence
            existing.rationale = rationale[:2000]
            existing.evidence_source_ids_json = json.dumps(evidence_source_ids)
        return existing

    row = ContributionLink(
        organization_id=organization_id,
        project_id=project_id,
        project_repository_id=repo_id,
        contribution_type=contribution_type,
        contribution_id=contribution_id,
        target_type=target_type,
        target_id=target_id,
        link_status="suggested",
        origin="deterministic_rule",
        confidence=confidence,
        rationale=rationale[:2000],
        evidence_source_ids_json=json.dumps(evidence_source_ids),
    )
    db.add(row)
    db.flush()
    return row


def _rebuild_repository_code_map(
    db: Session,
    *,
    organization_id: str,
    project_id: str,
    repo: ProjectRepository,
    sync_time,
    changed_files: list[RepositoryChangedFile],
    links: list[ContributionLink],
) -> None:
    """Create or update verified, provenance-backed Code Map nodes & relationships cleanly."""
    existing_comps = list(
        db.scalars(
            select(CodeComponent).where(
                CodeComponent.organization_id == organization_id,
                CodeComponent.project_id == project_id,
            )
        ).all()
    )
    comp_by_key: dict[tuple[str, str], CodeComponent] = {
        (c.component_type, c.repo_path): c for c in existing_comps
    }

    def _ensure_comp(
        *,
        name: str,
        comp_type: str,
        repo_path: str,
        description: str,
        evidence_source_id: str | None,
        metadata: dict[str, object],
    ) -> CodeComponent:
        key = (comp_type, repo_path)
        existing = comp_by_key.get(key)
        if existing is None:
            # Also match manual nodes on repo_path regardless of type to enrich cleanly
            existing = next((c for c in existing_comps if repo_path and c.repo_path == repo_path), None)
        if existing is not None:
            existing.project_repository_id = repo.id
            if evidence_source_id:
                existing.evidence_source_id = evidence_source_id
            if existing.verification_status == "manual":
                existing.verification_status = "verified"
            existing.last_synced_at = sync_time
            existing.metadata_json = json.dumps(metadata)
            db.flush()
            return existing

        comp = CodeComponent(
            organization_id=organization_id,
            project_id=project_id,
            name=name[:200],
            component_type=comp_type[:64],
            repo_path=repo_path[:400],
            description=description[:2000],
            project_repository_id=repo.id,
            evidence_source_id=evidence_source_id,
            source_ref=f"github_sync:{repo.full_name}",
            verification_status="verified",
            last_synced_at=sync_time,
            metadata_json=json.dumps(metadata),
        )
        db.add(comp)
        db.flush()
        comp_by_key[key] = comp
        existing_comps.append(comp)
        return comp

    root_repo = _ensure_comp(
        name=repo.full_name,
        comp_type="repository",
        repo_path="",
        description=repo.description or f"Public GitHub repository {repo.full_name}",
        evidence_source_id=None,
        metadata={"repo_url": repo.repo_url, "default_branch": repo.default_branch},
    )

    existing_rels = list(
        db.scalars(
            select(CodeRelationship).where(
                CodeRelationship.organization_id == organization_id,
                CodeRelationship.project_id == project_id,
            )
        ).all()
    )
    rel_keys: set[tuple[str, str, str]] = {
        (r.source_component_id, r.target_component_id, r.relationship_type) for r in existing_rels
    }

    def _ensure_rel(
        src_id: str,
        tgt_id: str,
        rel_type: str,
        *,
        evidence_source_id: str | None,
        confidence: float = 1.0,
        verification_status: str = "confirmed",
        detail: str = "",
    ) -> None:
        if src_id == tgt_id:
            return
        k = (src_id, tgt_id, rel_type)
        if k in rel_keys:
            return
        rel = CodeRelationship(
            organization_id=organization_id,
            project_id=project_id,
            source_component_id=src_id,
            target_component_id=tgt_id,
            relationship_type=rel_type[:64],
            evidence_source_id=evidence_source_id,
            project_repository_id=repo.id,
            confidence=confidence,
            verification_status=verification_status,
            evidence_detail=detail[:500] if detail else None,
        )
        db.add(rel)
        db.flush()
        rel_keys.add(k)

    # Aggregate unique files deterministically
    files_meta: dict[str, dict[str, object]] = {}
    for cf in changed_files:
        entry = files_meta.setdefault(
            cf.file_path,
            {
                "commits_count": 0,
                "categories": set(),
                "imports": set(),
                "source_record_id": cf.source_record_id,
                "directory": cf.directory_path or ".",
            },
        )
        entry["commits_count"] = int(entry["commits_count"]) + 1  # type: ignore[arg-type]
        entry["categories"].update(json.loads(cf.categories_json or "[]"))  # type: ignore[union-attr]
        entry["imports"].update(extract_bounded_static_imports(cf.file_path, cf.diff_excerpt))  # type: ignore[union-attr]
        if cf.source_record_id:
            entry["source_record_id"] = cf.source_record_id

    dir_nodes: dict[str, CodeComponent] = {}
    file_nodes: dict[str, CodeComponent] = {}

    for path_str in sorted(files_meta.keys())[:_MAX_CODEMAP_FILES_PER_REPO]:
        info = files_meta[path_str]
        dir_path = str(info["directory"])
        if dir_path != "." and dir_path not in dir_nodes:
            dir_node = _ensure_comp(
                name=dir_path,
                comp_type="directory",
                repo_path=dir_path,
                description=f"Repository directory `{dir_path}`.",
                evidence_source_id=info["source_record_id"],  # type: ignore[arg-type]
                metadata={"directory": dir_path},
            )
            dir_nodes[dir_path] = dir_node
            _ensure_rel(
                root_repo.id,
                dir_node.id,
                "contains",
                evidence_source_id=info["source_record_id"],  # type: ignore[arg-type]
                detail=f"Repository contains directory {dir_path}",
            )

        node_type = infer_code_map_node_type(path_str)
        cats = sorted(info["categories"])  # type: ignore[arg-type]
        imps = sorted(info["imports"])  # type: ignore[arg-type]
        has_doc = "documentation" in cats or any(
            lnk.target_type == "decision" and lnk.link_status != "rejected" for lnk in links
        )
        f_node = _ensure_comp(
            name=posixpath.basename(path_str) or path_str,
            comp_type=node_type,
            repo_path=path_str,
            description=f"Synced `{node_type}` ({', '.join(cats)}) touched {info['commits_count']} time(s).",
            evidence_source_id=info["source_record_id"],  # type: ignore[arg-type]
            metadata={
                "categories": cats,
                "static_imports": imps[:15],
                "commit_touches": info["commits_count"],
                "has_doc_or_decision_link": has_doc,
            },
        )
        file_nodes[path_str] = f_node
        parent = dir_nodes.get(dir_path, root_repo)
        _ensure_rel(
            parent.id,
            f_node.id,
            "contains",
            evidence_source_id=info["source_record_id"],  # type: ignore[arg-type]
            detail=f"Path hierarchy contains {path_str}",
        )

    # Static AST/import edges ONLY when imported module maps cleanly to an existing synced node
    for src_path, f_node in file_nodes.items():
        imps = sorted(files_meta[src_path]["imports"])  # type: ignore[arg-type]
        src_ev = files_meta[src_path]["source_record_id"]  # type: ignore[arg-type]
        for imp in imps:
            mod_slashes = imp.replace(".", "/")
            for cand_path, tgt_node in file_nodes.items():
                if cand_path == src_path:
                    continue
                if cand_path.startswith(mod_slashes) or cand_path.endswith(f"/{mod_slashes}.py") or f"/{mod_slashes}" in cand_path:
                    _ensure_rel(
                        f_node.id,
                        tgt_node.id,
                        "imports",
                        evidence_source_id=src_ev,
                        confidence=0.95,
                        verification_status="confirmed",
                        detail=f"Static AST/import statement references '{imp}'",
                    )

        # Deterministic test_suite -> module edge when naming strictly corresponds (e.g. test_foo.py -> foo.py)
        base = posixpath.basename(src_path).lower()
        if f_node.component_type == "test_suite" and base.startswith("test_"):
            stem = base.removeprefix("test_").rsplit(".", 1)[0]
            if len(stem) >= 3:
                for cand_path, tgt_node in file_nodes.items():
                    if tgt_node.component_type != "test_suite" and stem == posixpath.basename(cand_path).lower().rsplit(".", 1)[0]:
                        _ensure_rel(
                            f_node.id,
                            tgt_node.id,
                            "tested_by",
                            evidence_source_id=src_ev,
                            confidence=0.7,
                            verification_status="suggested",
                            detail=f"Deterministic filename match ({base} -> {posixpath.basename(cand_path)})",
                        )


def execute_repository_sync(
    db: Session,
    *,
    organization_id: str,
    project_id: str,
    repository_id: str,
    actor_user_id: str,
    sync_run_id: str | None = None,
    settings: Settings | None = None,
    transport: httpx.BaseTransport | None = None,
) -> RepositorySyncRun:
    """Execute bounded, idempotent GitHub sync preserving verified knowledge on failure."""
    cfg = settings or get_settings()
    repo = get_scoped_or_404(
        db, ProjectRepository, repository_id, organization_id, project_id, "Repository not found."
    )
    if sync_run_id:
        run = get_scoped_or_404(
            db, RepositorySyncRun, sync_run_id, organization_id, project_id, "Sync run not found."
        )
    else:
        run = RepositorySyncRun(
            organization_id=organization_id,
            project_id=project_id,
            project_repository_id=repo.id,
            triggered_by_user_id=actor_user_id,
            trigger_type="manual",
            status="running",
        )
        db.add(run)
        db.flush()

    run.status = "running"
    run.started_at = utc_now()
    repo.connection_status = "syncing"
    db.flush()

    existing_commits_meta = db.execute(
        select(RepositoryCommit.sha, RepositoryCommit.raw_metadata_json).where(
            RepositoryCommit.organization_id == organization_id,
            RepositoryCommit.project_id == project_id,
            RepositoryCommit.project_repository_id == repo.id,
        )
    ).all()
    known_commit_shas: set[str] = set()
    pending_commit_shas: list[str] = []
    for c_sha, raw_meta in existing_commits_meta:
        try:
            meta_obj = json.loads(raw_meta or "{}")
        except ValueError:
            meta_obj = {}
        is_settled = isinstance(meta_obj, dict) and (
            meta_obj.get("detail_complete") is True or meta_obj.get("bounded_complete") is True
        )
        if is_settled:
            known_commit_shas.add(str(c_sha))
        else:
            # Includes explicit incomplete rows and legacy unset/NULL records.
            pending_commit_shas.append(str(c_sha))

    client = PublicGitHubClient(settings=cfg, transport=transport)
    try:
        payload = client.sync_repository(
            repo.repo_url,
            branch=repo.default_branch,
            etag_commits=repo.etag_commits,
            etag_pulls=repo.etag_pulls,
            cursor_sha=repo.sync_cursor_sha,
            known_commit_shas=known_commit_shas,
            pending_commit_shas=pending_commit_shas,
        )
    except AppError as exc:
        run.status = "failed"
        run.error_category = exc.code
        run.error_message = exc.message[:500]
        run.completed_at = utc_now()
        if exc.code in {"repo_not_found", "private_repo_unsupported"}:
            repo.connection_status = "unavailable"
        else:
            repo.connection_status = "error"
        repo.last_error = exc.message[:500]
        db.flush()
        return run

    # Persist metadata & contributions inside a savepoint so partial failures never corrupt prior facts
    repo.full_name = payload.repo.full_name[:285]
    repo.default_branch = payload.repo.default_branch[:128]
    repo.description = payload.repo.description
    if not payload.partial:
        repo.etag_commits = payload.etag_commits
        repo.etag_pulls = payload.etag_pulls
    repo.metadata_json = json.dumps(
        {
            "stargazers_count": payload.repo.stargazers_count,
            "language": payload.repo.language,
            "license": payload.repo.license_name,
            "archived": payload.repo.archived,
            "force_push_detected": payload.force_push_detected,
            "warnings": payload.warnings,
        }
    )

    if repo.integration_connection_id:
        conn = db.get(IntegrationConnection, repo.integration_connection_id)
        if conn is not None:
            conn.branch = repo.default_branch
            conn.status = "partial" if payload.partial else "synced"
            conn.last_synced_at = utc_now()
            conn.last_error = ("; ".join(payload.warnings)[:500] if payload.warnings else None) if payload.partial else None

    # Preload project knowledge targets once for deterministic suggestion matching
    tasks = list(
        db.scalars(
            select(Task).where(Task.organization_id == organization_id, Task.project_id == project_id)
        ).all()
    )
    decisions = list(
        db.scalars(
            select(TechnicalDecision).where(
                TechnicalDecision.organization_id == organization_id,
                TechnicalDecision.project_id == project_id,
            )
        ).all()
    )
    questions = list(
        db.scalars(
            select(OpenQuestion).where(
                OpenQuestion.organization_id == organization_id,
                OpenQuestion.project_id == project_id,
            )
        ).all()
    )
    facts = list(
        db.scalars(
            select(KnowledgeFact).where(
                KnowledgeFact.organization_id == organization_id,
                KnowledgeFact.project_id == project_id,
            )
        ).all()
    )
    handovers = list(
        db.scalars(
            select(HandoverVersion).where(
                HandoverVersion.organization_id == organization_id,
                HandoverVersion.project_id == project_id,
            )
        ).all()
    )
    conversations = list(
        db.scalars(
            select(Conversation).where(
                Conversation.organization_id == organization_id,
                Conversation.project_id == project_id,
            )
        ).all()
    )

    commits_saved = 0
    prs_saved = 0
    files_saved = 0

    for c_sum in payload.commits:
        existing_c = db.scalar(
            select(RepositoryCommit).where(
                RepositoryCommit.organization_id == organization_id,
                RepositoryCommit.project_id == project_id,
                RepositoryCommit.project_repository_id == repo.id,
                RepositoryCommit.sha == c_sum.sha,
            )
        )
        if existing_c is not None and not c_sum.files:
            # Preserve existing files/tags whether skipped (detail_complete=True) or interrupted (detail_complete=False).
            commits_saved += 1
            continue

        commit_cats: set[str] = set()
        file_paths: list[str] = []
        for fsum in c_sum.files:
            file_paths.append(fsum.file_path)
            commit_cats.update(classify_file_path(fsum.file_path))
        tags = sorted(commit_cats) or ["module"]

        src = _upsert_source_record(
            db,
            organization_id=organization_id,
            project_id=project_id,
            source_type="github_commit",
            title=f"Commit {c_sum.sha[:7]}: {c_sum.title[:220]}",
            content=(
                f"GitHub Commit {c_sum.sha} ({repo.full_name}@{repo.default_branch}) "
                f"by {c_sum.author_login or c_sum.author_name or 'unknown'}: {c_sum.message}\n"
                f"Files ({len(c_sum.files)}, +{c_sum.additions}/-{c_sum.deletions}): {', '.join(file_paths[:20])}\n"
                f"Deterministic tags: {', '.join(tags)}"
            ),
            version=c_sum.sha[:12],
            external_ref=f"gh_commit:{repo.id}:{c_sum.sha}",
        )

        if existing_c is None:
            commit_row = RepositoryCommit(
                organization_id=organization_id,
                project_id=project_id,
                project_repository_id=repo.id,
                sha=c_sum.sha,
                branch=repo.default_branch,
                title=c_sum.title[:300],
                message=c_sum.message,
                author_name=c_sum.author_name[:160],
                author_login=c_sum.author_login,
                committer_name=c_sum.committer_name[:160],
                committed_at=parse_iso_timestamp(c_sum.committed_at),
                html_url=c_sum.html_url[:500],
                additions=c_sum.additions,
                deletions=c_sum.deletions,
                changed_files_count=len(c_sum.files),
                classification_tags_json=json.dumps(tags),
                source_record_id=src.id,
                raw_metadata_json=json.dumps(
                    {
                        "branch": repo.default_branch,
                        "detail_complete": c_sum.detail_complete,
                        "bounded_complete": c_sum.bounded_complete,
                        "total_files_available": c_sum.total_files_available,
                    }
                ),
            )
            db.add(commit_row)
            db.flush()
        else:
            commit_row = existing_c
            commit_row.changed_files_count = max(commit_row.changed_files_count, len(c_sum.files))
            commit_row.classification_tags_json = json.dumps(tags)
            commit_row.source_record_id = src.id
            commit_row.raw_metadata_json = json.dumps(
                {
                    "branch": repo.default_branch,
                    "detail_complete": c_sum.detail_complete,
                    "bounded_complete": c_sum.bounded_complete,
                    "total_files_available": c_sum.total_files_available,
                }
            )
            db.flush()
        commits_saved += 1

        file_source_ids = [src.id]
        for fsum in c_sum.files:
            cf_row, _ = _upsert_changed_file(
                db,
                organization_id=organization_id,
                project_id=project_id,
                repo=repo,
                commit_row=commit_row,
                pr_row=None,
                fsum=fsum,
                parent_label=f"commit {c_sum.sha[:7]}",
            )
            if cf_row.source_record_id and cf_row.source_record_id not in file_source_ids:
                file_source_ids.append(cf_row.source_record_id)
            files_saved += 1

        for sug in suggest_contribution_links(
            contribution_type="commit",
            contribution_id=commit_row.id,
            title_and_text=f"{c_sum.title}\n{c_sum.message}",
            file_paths=file_paths,
            classification_tags=tags,
            evidence_source_ids=file_source_ids[:8],
            tasks=tasks,
            decisions=decisions,
            questions=questions,
            facts=facts,
            handovers=handovers,
            conversations=conversations,
        ):
            _upsert_contribution_suggestion(
                db,
                organization_id=organization_id,
                project_id=project_id,
                repo_id=repo.id,
                contribution_type="commit",
                contribution_id=commit_row.id,
                target_type=str(sug["target_type"]),
                target_id=str(sug["target_id"]),
                confidence=float(sug["confidence"]),  # type: ignore[arg-type]
                rationale=str(sug["rationale"]),
                evidence_source_ids=list(sug["evidence_source_ids"]),  # type: ignore[arg-type]
            )

    for pr_sum in payload.pull_requests:
        pr_cats: set[str] = set()
        pr_paths: list[str] = []
        for fsum in pr_sum.files:
            pr_paths.append(fsum.file_path)
            pr_cats.update(classify_file_path(fsum.file_path))
        tags = sorted(pr_cats) or ["module"]

        src = _upsert_source_record(
            db,
            organization_id=organization_id,
            project_id=project_id,
            source_type="github_pull_request",
            title=f"PR #{pr_sum.pr_number}: {pr_sum.title[:220]}",
            content=(
                f"GitHub Pull Request #{pr_sum.pr_number} ({pr_sum.state}, {pr_sum.head_branch}->{pr_sum.base_branch}) "
                f"by {pr_sum.author_login or 'unknown'}: {pr_sum.title}\n{pr_sum.description}\n"
                f"Commits: {', '.join(s[:7] for s in pr_sum.commit_shas[:15])}\n"
                f"Changed files: {', '.join(pr_paths[:20])}"
            ),
            version=f"pr-{pr_sum.pr_number}-{pr_sum.state}",
            external_ref=f"gh_pr:{repo.id}:{pr_sum.pr_number}",
        )

        existing_pr = db.scalar(
            select(RepositoryPullRequest).where(
                RepositoryPullRequest.organization_id == organization_id,
                RepositoryPullRequest.project_id == project_id,
                RepositoryPullRequest.project_repository_id == repo.id,
                RepositoryPullRequest.pr_number == pr_sum.pr_number,
            )
        )
        if existing_pr is None:
            pr_row = RepositoryPullRequest(
                organization_id=organization_id,
                project_id=project_id,
                project_repository_id=repo.id,
                pr_number=pr_sum.pr_number,
                title=pr_sum.title[:300],
                description=pr_sum.description,
                state=pr_sum.state,
                is_merged=pr_sum.is_merged,
                author_login=pr_sum.author_login,
                base_branch=pr_sum.base_branch[:128],
                head_branch=pr_sum.head_branch[:128],
                merge_commit_sha=pr_sum.merge_commit_sha,
                commit_shas_json=json.dumps(pr_sum.commit_shas),
                review_summary_json=json.dumps(pr_sum.review_summary),
                html_url=pr_sum.html_url[:500],
                opened_at=parse_iso_timestamp(pr_sum.opened_at),
                merged_at=parse_iso_timestamp(pr_sum.merged_at),
                closed_at=parse_iso_timestamp(pr_sum.closed_at),
                classification_tags_json=json.dumps(tags),
                source_record_id=src.id,
            )
            db.add(pr_row)
            db.flush()
        else:
            pr_row = existing_pr
            pr_row.title = pr_sum.title[:300]
            pr_row.description = pr_sum.description
            pr_row.state = pr_sum.state
            pr_row.is_merged = pr_sum.is_merged
            pr_row.merge_commit_sha = pr_sum.merge_commit_sha
            pr_row.commit_shas_json = json.dumps(pr_sum.commit_shas)
            pr_row.review_summary_json = json.dumps(pr_sum.review_summary)
            pr_row.merged_at = parse_iso_timestamp(pr_sum.merged_at)
            pr_row.closed_at = parse_iso_timestamp(pr_sum.closed_at)
            pr_row.classification_tags_json = json.dumps(tags)
            pr_row.source_record_id = src.id
            db.flush()
        prs_saved += 1

        pr_source_ids = [src.id]
        for fsum in pr_sum.files:
            cf_row, _ = _upsert_changed_file(
                db,
                organization_id=organization_id,
                project_id=project_id,
                repo=repo,
                commit_row=None,
                pr_row=pr_row,
                fsum=fsum,
                parent_label=f"PR #{pr_sum.pr_number}",
            )
            if cf_row.source_record_id and cf_row.source_record_id not in pr_source_ids:
                pr_source_ids.append(cf_row.source_record_id)
            files_saved += 1

        for sug in suggest_contribution_links(
            contribution_type="pull_request",
            contribution_id=pr_row.id,
            title_and_text=f"{pr_sum.title}\n{pr_sum.description}",
            file_paths=pr_paths,
            classification_tags=tags,
            evidence_source_ids=pr_source_ids[:8],
            tasks=tasks,
            decisions=decisions,
            questions=questions,
            facts=facts,
            handovers=handovers,
            conversations=conversations,
        ):
            _upsert_contribution_suggestion(
                db,
                organization_id=organization_id,
                project_id=project_id,
                repo_id=repo.id,
                contribution_type="pull_request",
                contribution_id=pr_row.id,
                target_type=str(sug["target_type"]),
                target_id=str(sug["target_id"]),
                confidence=float(sug["confidence"]),  # type: ignore[arg-type]
                rationale=str(sug["rationale"]),
                evidence_source_ids=list(sug["evidence_source_ids"]),  # type: ignore[arg-type]
            )

    # Re-check whether any commit in this tenant's repo still lacks detail_complete=True.
    remaining_incomplete = 0
    for _, raw_meta in db.execute(
        select(RepositoryCommit.sha, RepositoryCommit.raw_metadata_json).where(
            RepositoryCommit.organization_id == organization_id,
            RepositoryCommit.project_id == project_id,
            RepositoryCommit.project_repository_id == repo.id,
        )
    ).all():
        try:
            meta_obj = json.loads(raw_meta or "{}")
        except ValueError:
            meta_obj = {}
        if not (
            isinstance(meta_obj, dict)
            and (meta_obj.get("detail_complete") is True or meta_obj.get("bounded_complete") is True)
        ):
            remaining_incomplete += 1

    effective_partial = payload.partial or remaining_incomplete > 0
    if payload.commits and not effective_partial and not payload.not_modified:
        repo.sync_cursor_sha = payload.commits[0].sha
    now_ts = utc_now()
    repo.last_synced_at = now_ts
    repo.last_error = "; ".join(payload.warnings)[:500] if payload.warnings else None
    repo.connection_status = "partial" if effective_partial else "synced"
    if repo.integration_connection_id:
        conn_final = db.get(IntegrationConnection, repo.integration_connection_id)
        if conn_final is not None:
            conn_final.status = repo.connection_status
            conn_final.last_error = repo.last_error

    run.status = "partial" if effective_partial else "succeeded"
    run.commits_fetched = commits_saved
    run.pulls_fetched = prs_saved
    run.files_processed = files_saved
    run.api_requests_made = payload.api_requests_made
    run.bytes_fetched = payload.bytes_fetched
    run.completed_at = now_ts
    db.flush()

    all_changed = list(
        db.scalars(
            select(RepositoryChangedFile).where(
                RepositoryChangedFile.organization_id == organization_id,
                RepositoryChangedFile.project_id == project_id,
                RepositoryChangedFile.project_repository_id == repo.id,
            )
        ).all()
    )
    all_links = list(
        db.scalars(
            select(ContributionLink).where(
                ContributionLink.organization_id == organization_id,
                ContributionLink.project_id == project_id,
                ContributionLink.project_repository_id == repo.id,
            )
        ).all()
    )
    _rebuild_repository_code_map(
        db,
        organization_id=organization_id,
        project_id=project_id,
        repo=repo,
        sync_time=now_ts,
        changed_files=all_changed,
        links=all_links,
    )

    record_audit_log(
        db,
        organization_id,
        actor_user_id,
        "integration.github_synced",
        "project_repository",
        repo.id,
        project_id=project_id,
        metadata={
            "commits_fetched": commits_saved,
            "pulls_fetched": prs_saved,
            "files_processed": files_saved,
            "not_modified": payload.not_modified,
            "force_push_detected": payload.force_push_detected,
        },
    )
    return run


def create_manual_contribution_link(
    db: Session,
    *,
    organization_id: str,
    project_id: str,
    actor_user_id: str,
    contribution_type: str,
    contribution_id: str,
    target_type: str,
    target_id: str,
    rationale: str = "",
) -> ContributionLink:
    """Create a manually proposed (unconfirmed) link between a contribution entity and project knowledge."""
    if target_type not in _VALID_LINK_TARGETS:
        raise ValidationDomainError(f"Unsupported link target type '{target_type}'.")

    if contribution_type == "commit":
        contrib = get_scoped_or_404(
            db, RepositoryCommit, contribution_id, organization_id, project_id, "Commit not found."
        )
        repo_id = contrib.project_repository_id
        ev_ids = [contrib.source_record_id] if contrib.source_record_id else []
    elif contribution_type == "pull_request":
        contrib = get_scoped_or_404(
            db, RepositoryPullRequest, contribution_id, organization_id, project_id, "Pull request not found."
        )
        repo_id = contrib.project_repository_id
        ev_ids = [contrib.source_record_id] if contrib.source_record_id else []
    elif contribution_type == "changed_file":
        contrib = get_scoped_or_404(
            db, RepositoryChangedFile, contribution_id, organization_id, project_id, "Changed file not found."
        )
        repo_id = contrib.project_repository_id
        ev_ids = [contrib.source_record_id] if contrib.source_record_id else []
    else:
        raise ValidationDomainError(f"Unsupported contribution_type '{contribution_type}'.")

    # Verify target strictly inside same org + project
    model_cls = _VALID_LINK_TARGETS[target_type]
    get_scoped_or_404(
        db, model_cls, target_id, organization_id, project_id, f"Target {target_type} not found."
    )

    return _upsert_contribution_suggestion(
        db,
        organization_id=organization_id,
        project_id=project_id,
        repo_id=repo_id,
        contribution_type=contribution_type,
        contribution_id=contribution_id,
        target_type=target_type,
        target_id=target_id,
        confidence=0.75,
        rationale=rationale.strip() or f"Member-proposed link from {contribution_type} to {target_type}.",
        evidence_source_ids=ev_ids,
    )


def review_contribution_link(
    db: Session,
    *,
    organization_id: str,
    project_id: str,
    link_id: str,
    reviewer_user_id: str,
    action: str,
    notes: str = "",
) -> ContributionLink:
    """Confirm, reject, or supersede a suggested contribution-to-knowledge relationship."""
    link = get_scoped_or_404(
        db, ContributionLink, link_id, organization_id, project_id, "Contribution link not found."
    )
    if action not in {"confirm", "reject", "supersede"}:
        raise ValidationDomainError("Action must be confirm, reject, or supersede.")

    status_map = {"confirm": "confirmed", "reject": "rejected", "supersede": "superseded"}
    link.link_status = status_map[action]
    if action == "confirm":
        link.origin = "human_confirmed"
        link.confidence = max(link.confidence, 0.9)
    link.reviewed_by_user_id = reviewer_user_id
    link.reviewed_at = utc_now()
    link.review_notes = notes.strip()[:2000] if notes.strip() else None
    db.flush()

    record_audit_log(
        db,
        organization_id,
        reviewer_user_id,
        f"contribution_link.{link.link_status}",
        "contribution_link",
        link.id,
        project_id=project_id,
        metadata={
            "contribution_type": link.contribution_type,
            "contribution_id": link.contribution_id,
            "target_type": link.target_type,
            "target_id": link.target_id,
        },
    )
    return link


def get_project_knowledge_risk_signals(
    db: Session,
    *,
    organization_id: str,
    project_id: str,
) -> list[dict[str, object]]:
    """Compute bounded continuity risk signals across active synced project repositories."""
    repos = list(
        db.scalars(
            select(ProjectRepository).where(
                ProjectRepository.organization_id == organization_id,
                ProjectRepository.project_id == project_id,
                ProjectRepository.archived_at.is_(None),
            )
        ).all()
    )
    if not repos:
        return []
    commits = list(
        db.scalars(
            select(RepositoryCommit).where(
                RepositoryCommit.organization_id == organization_id,
                RepositoryCommit.project_id == project_id,
            )
        ).all()
    )
    changed_files = list(
        db.scalars(
            select(RepositoryChangedFile).where(
                RepositoryChangedFile.organization_id == organization_id,
                RepositoryChangedFile.project_id == project_id,
            )
        ).all()
    )
    links = list(
        db.scalars(
            select(ContributionLink).where(
                ContributionLink.organization_id == organization_id,
                ContributionLink.project_id == project_id,
            )
        ).all()
    )
    decisions = list(
        db.scalars(
            select(TechnicalDecision).where(
                TechnicalDecision.organization_id == organization_id,
                TechnicalDecision.project_id == project_id,
            )
        ).all()
    )
    components = list(
        db.scalars(
            select(CodeComponent).where(
                CodeComponent.organization_id == organization_id,
                CodeComponent.project_id == project_id,
            )
        ).all()
    )
    return compute_knowledge_risk_signals(
        repos=repos,
        commits=commits,
        changed_files=changed_files,
        links=links,
        decisions=decisions,
        code_components=components,
    )
