"""Deterministic contribution classification, static import checks, knowledge linking, and risk signals."""

from __future__ import annotations

import ast
import json
import posixpath
import re
from dataclasses import dataclass

from backend.app.models.collaboration import Conversation, Task
from backend.app.models.github import (
    ContributionLink,
    ProjectRepository,
    RepositoryChangedFile,
    RepositoryCommit,
    RepositoryPullRequest,
)
from backend.app.models.handover import HandoverVersion
from backend.app.models.knowledge import KnowledgeFact, OpenQuestion, TechnicalDecision

_TOKEN_RE = re.compile(r"[a-z0-9_]{3,}")
_STOPWORDS = {
    "the",
    "and",
    "for",
    "with",
    "from",
    "into",
    "that",
    "this",
    "update",
    "updated",
    "add",
    "added",
    "fix",
    "fixed",
    "file",
    "files",
    "src",
    "app",
    "backend",
    "frontend",
    "test",
    "tests",
    "main",
    "py",
    "ts",
    "tsx",
}


def classify_file_path(file_path: str) -> list[str]:
    """Deterministically classify a repository path without inferring runtime behavior."""
    lower = file_path.replace("\\", "/").lower().strip("/")
    parts = set(lower.split("/"))
    tags: list[str] = []

    if "migrations" in parts or "alembic" in parts or re.search(r"^\d{4,}_.*\.py$", posixpath.basename(lower)):
        tags.append("db_migration")
    if "models" in parts or lower.endswith("_models.py") or lower.endswith("models.py"):
        tags.append("db_model")
    if "routes" in parts or "api" in parts or "routers" in parts or lower.endswith("_routes.py"):
        tags.append("api_route")
    if (
        "tests" in parts
        or "e2e" in parts
        or "__tests__" in parts
        or posixpath.basename(lower).startswith("test_")
        or lower.endswith((".test.ts", ".test.tsx", ".spec.ts", ".spec.tsx"))
    ):
        tags.append("test_suite")
    if "docs" in parts or lower.endswith((".md", ".mdx", ".rst", ".txt")) or posixpath.basename(lower).startswith("readme"):
        tags.append("documentation")
    if (
        "security" in parts
        or "auth" in parts
        or any(tok in lower for tok in ("rls", "oidc", "jwt", "rbac", "upload", "clamav", "malware", "secret", "permission", "crypto"))
    ):
        tags.append("security_sensitive")
    if (
        "frontend" in parts
        or "components" in parts
        or "pages" in parts
        or lower.endswith((".tsx", ".jsx", ".vue", ".css"))
    ):
        tags.append("frontend_component")
    if "worker" in parts or "workers" in parts or "jobs" in parts:
        tags.append("worker_job")
    if ".github" in parts or lower.endswith((".yml", ".yaml", "dockerfile")) or "docker-compose" in lower:
        tags.append("ci_config")
    if not tags:
        tags.append("module")
    return sorted(set(tags))


def infer_code_map_node_type(file_path: str) -> str:
    """Map deterministic file path categories onto Project Code Map node categories."""
    cats = set(classify_file_path(file_path))
    if "db_migration" in cats:
        return "db_migration"
    if "db_model" in cats:
        return "db_model"
    if "api_route" in cats:
        return "api_endpoint"
    if "worker_job" in cats:
        return "worker"
    if "frontend_component" in cats:
        return "frontend_component"
    if "test_suite" in cats:
        return "test_suite"
    return "file"


def extract_bounded_static_imports(file_path: str, diff_or_code: str) -> list[str]:
    """Deterministically extract imported module strings using Python AST / JS import syntax only.

    Never executes repository code and never guesses imports from filenames.
    """
    if not diff_or_code or len(diff_or_code) > 32_768:
        return []
    lower = file_path.lower()
    # Strip unified diff markers on added/context lines so small snippets can still parse cleanly.
    candidate_lines: list[str] = []
    for raw in diff_or_code.splitlines():
        if raw.startswith(("+++", "---", "@@", "-")):
            continue
        if raw.startswith("+"):
            candidate_lines.append(raw[1:])
        else:
            candidate_lines.append(raw)
    cleaned = "\n".join(candidate_lines)

    imports: set[str] = set()
    if lower.endswith(".py"):
        # Parse full valid snippet via ast.parse first, falling back to single-line AST parse
        parsed_any = False
        try:
            tree = ast.parse(cleaned)
            parsed_any = True
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        imports.add(alias.name)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    imports.add(node.module)
        except SyntaxError:
            pass
        if not parsed_any:
            for line in candidate_lines[:120]:
                stripped = line.strip()
                if stripped.startswith(("import ", "from ")):
                    try:
                        line_tree = ast.parse(stripped)
                        for node in ast.walk(line_tree):
                            if isinstance(node, ast.Import):
                                for alias in node.names:
                                    imports.add(alias.name)
                            elif isinstance(node, ast.ImportFrom) and node.module:
                                imports.add(node.module)
                    except SyntaxError:
                        continue
    elif lower.endswith((".ts", ".tsx", ".js", ".jsx")):
        for match in re.finditer(r'^\s*import\s+.*?\s+from\s+[\'"]([^\'"]+)[\'"]', cleaned, re.MULTILINE):
            imports.add(match.group(1))
    return sorted(imports)[:25]


def _extract_tokens(text: str) -> set[str]:
    return {t for t in _TOKEN_RE.findall(text.lower()) if t not in _STOPWORDS}


def suggest_contribution_links(
    *,
    contribution_type: str,
    contribution_id: str,
    title_and_text: str,
    file_paths: list[str],
    classification_tags: list[str],
    evidence_source_ids: list[str],
    tasks: list[Task],
    decisions: list[TechnicalDecision],
    questions: list[OpenQuestion],
    facts: list[KnowledgeFact],
    handovers: list[HandoverVersion],
    conversations: list[Conversation],
) -> list[dict[str, object]]:
    """Suggest unconfirmed provenance-backed links between GitHub activity and project knowledge.

    Returns suggested candidates ONLY (`link_status='suggested'`, `origin='deterministic_rule'`).
    Never auto-confirms links and never modifies task/decision statuses.
    """
    corpus = f"{title_and_text} {' '.join(file_paths)} {' '.join(classification_tags)}"
    contrib_tokens = _extract_tokens(corpus)
    if not contrib_tokens:
        return []

    lowered_text = title_and_text.lower()
    suggestions: list[dict[str, object]] = []

    def _score_and_append(target_type: str, target_id: str, target_text: str, extra_boost: float = 0.0) -> None:
        t_tokens = _extract_tokens(target_text)
        overlap = sorted(contrib_tokens & t_tokens)
        score = min(0.9, len(overlap) * 0.18 + extra_boost)
        if len(overlap) >= 2 or (len(overlap) >= 1 and extra_boost >= 0.3):
            suggestions.append(
                {
                    "contribution_type": contribution_type,
                    "contribution_id": contribution_id,
                    "target_type": target_type,
                    "target_id": target_id,
                    "confidence": round(max(0.35, score), 2),
                    "rationale": f"Deterministic token/category match ({', '.join(overlap[:5]) or target_type}).",
                    "evidence_source_ids": evidence_source_ids,
                }
            )

    for task in tasks:
        task_text = f"{task.title} {task.description}"
        boost = 0.3 if task.title.lower() in lowered_text else 0.0
        _score_and_append("task", task.id, task_text, boost)

    for dec in decisions:
        if dec.status in {"rejected"}:
            continue
        dec_text = f"{dec.title} {dec.problem} {dec.chosen_solution} {dec.rationale}"
        boost = 0.2 if (
            ("db_migration" in classification_tags or "db_model" in classification_tags)
            and any(k in dec_text.lower() for k in ("schema", "database", "migration", "postgres", "rls"))
        ) or (
            "security_sensitive" in classification_tags
            and any(k in dec_text.lower() for k in ("auth", "oidc", "jwt", "security", "rls", "hmac"))
        ) else 0.0
        _score_and_append("decision", dec.id, dec_text, boost)

    for q in questions:
        q_text = f"{q.question} {q.description} {q.resolution_summary or ''}"
        _score_and_append("open_question", q.id, q_text)

    for fact in facts:
        if fact.validation_status in {"rejected", "superseded"}:
            continue
        _score_and_append("knowledge_fact", fact.id, f"{fact.claim_text} {fact.supporting_text}")

    for hv in handovers:
        if hv.status not in {"approved", "published"}:
            continue
        _score_and_append("handover_version", hv.id, f"{hv.change_summary} {hv.content_json[:400]}")

    for c in conversations:
        if c.visibility != "project_shared":
            continue
        _score_and_append("conversation", c.id, c.title)

    # Bound top deterministic suggestions per contribution to avoid noise
    suggestions.sort(key=lambda s: (-float(s["confidence"]), str(s["target_type"]), str(s["target_id"])))  # type: ignore[arg-type]
    return suggestions[:6]


@dataclass
class KnowledgeRiskSignal:
    """Non-punitive structural documentation/traceability risk signal (never developer blame)."""

    signal_type: str
    severity: str
    title: str
    description: str
    subject_type: str
    subject_ref: str
    evidence_ids: list[str]

    def to_dict(self) -> dict[str, object]:
        return {
            "signal_type": self.signal_type,
            "severity": self.severity,
            "label": "signal",
            "title": self.title,
            "description": self.description,
            "subject_type": self.subject_type,
            "subject_ref": self.subject_ref,
            "evidence_ids": self.evidence_ids,
        }


def compute_knowledge_risk_signals(
    *,
    repos: list[ProjectRepository],
    commits: list[RepositoryCommit],
    changed_files: list[RepositoryChangedFile],
    links: list[ContributionLink],
    decisions: list[TechnicalDecision],
    code_components: list,
) -> list[dict[str, object]]:
    """Compute bounded structural continuity signals (never scores or ranks individual people)."""
    if not repos:
        return []
    signals: list[dict[str, object]] = []
    confirmed_or_any_links_by_contrib = {
        (lnk.contribution_type, lnk.contribution_id)
        for lnk in links
        if lnk.link_status in {"confirmed", "suggested"}
    }
    decision_links_by_contrib = {
        (lnk.contribution_type, lnk.contribution_id)
        for lnk in links
        if lnk.target_type == "decision" and lnk.link_status != "rejected"
    }

    has_doc_changes = any("documentation" in json.loads(cf.categories_json or "[]") for cf in changed_files)
    file_mod_counts: dict[str, int] = {}
    file_cats: dict[str, set[str]] = {}
    file_sample_ids: dict[str, list[str]] = {}
    for cf in changed_files:
        file_mod_counts[cf.file_path] = file_mod_counts.get(cf.file_path, 0) + 1
        file_cats.setdefault(cf.file_path, set()).update(json.loads(cf.categories_json or "[]"))
        if len(file_sample_ids.setdefault(cf.file_path, [])) < 3:
            file_sample_ids[cf.file_path].append(cf.id)

    # 1. Frequently modified files without documentation activity or linked docs
    for path, cnt in sorted(file_mod_counts.items(), key=lambda kv: (-kv[1], kv[0])):
        cats = file_cats.get(path, set())
        if "documentation" in cats:
            continue
        if cnt >= 2 and not has_doc_changes:
            signals.append(
                KnowledgeRiskSignal(
                    signal_type="undocumented_hotspot",
                    severity="medium",
                    title=f"Frequently changed file without linked docs: {path}",
                    description=f"Modified in {cnt} synced commits with no documentation changes recorded in this sync window (signal only).",
                    subject_type="file",
                    subject_ref=path,
                    evidence_ids=file_sample_ids[path],
                ).to_dict()
            )
            if len(signals) >= 3:
                break

    # 2. Migrations or security-sensitive commits without linked decisions
    for commit in commits:
        tags = set(json.loads(commit.classification_tags_json or "[]"))
        if "db_migration" in tags and ("commit", commit.id) not in decision_links_by_contrib:
            signals.append(
                KnowledgeRiskSignal(
                    signal_type="migration_without_decision",
                    severity="medium",
                    title=f"Database migration change without decision link ({commit.sha[:7]})",
                    description="Commit touches migration files with no confirmed or suggested link to a Technical Decision.",
                    subject_type="commit",
                    subject_ref=commit.sha[:7],
                    evidence_ids=[commit.id],
                ).to_dict()
            )
        elif "security_sensitive" in tags and ("commit", commit.id) not in decision_links_by_contrib and not decisions:
            signals.append(
                KnowledgeRiskSignal(
                    signal_type="security_change_without_decision",
                    severity="high",
                    title=f"Security-sensitive file change without decision ({commit.sha[:7]})",
                    description="Commit touches security/auth-classified files while no linked architectural decision was found.",
                    subject_type="commit",
                    subject_ref=commit.sha[:7],
                    evidence_ids=[commit.id],
                ).to_dict()
            )
        elif commit.changed_files_count >= 6 and ("commit", commit.id) not in confirmed_or_any_links_by_contrib:
            signals.append(
                KnowledgeRiskSignal(
                    signal_type="large_unlinked_change",
                    severity="medium",
                    title=f"Multi-file change with no task or decision links ({commit.sha[:7]})",
                    description=f"Commit modified {commit.changed_files_count} files without linked tasks or decisions.",
                    subject_type="commit",
                    subject_ref=commit.sha[:7],
                    evidence_ids=[commit.id],
                ).to_dict()
            )

    # 3. Important Code Map components without an owner
    for comp in code_components:
        if comp.component_type in {"service", "api_endpoint", "api_route", "worker", "db_model"} and not comp.owner_user_id:
            signals.append(
                KnowledgeRiskSignal(
                    signal_type="unowned_module",
                    severity="low",
                    title=f"Code Map component lacks an assigned owner: {comp.name}",
                    description="Component has no owner_user_id assigned for handover continuity (signal only).",
                    subject_type="code_component",
                    subject_ref=comp.repo_path or comp.name,
                    evidence_ids=[comp.id],
                ).to_dict()
            )

    return signals[:12]
