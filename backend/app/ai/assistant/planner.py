"""Deterministic query normalization, intent classification, and retrieval planning."""

from __future__ import annotations

import re

from backend.app.ai.assistant.schemas import QueryIntent, RetrievalPlan

_TOKEN_RE = re.compile(r"[a-z0-9_]{2,}")

# Keep stopwords aligned with keyword_search so retrieval remains deterministic and noise-free.
_STOPWORDS = {
    "what",
    "is",
    "the",
    "are",
    "how",
    "why",
    "who",
    "when",
    "where",
    "which",
    "does",
    "do",
    "did",
    "can",
    "could",
    "would",
    "should",
    "this",
    "that",
    "with",
    "from",
    "into",
    "for",
    "and",
    "or",
    "not",
    "in",
    "on",
    "at",
    "to",
    "of",
    "by",
    "as",
    "an",
    "it",
    "be",
    "has",
    "have",
    "was",
    "were",
    "about",
    "there",
    "first",
    "tell",
    "me",
    "show",
    "explain",
    "summarize",
}

_INTENT_RULES: list[tuple[QueryIntent, tuple[str, ...], list[str]]] = [
    (
        QueryIntent.TECHNICAL_DECISION,
        ("decision", "decisions", "adr", "chosen", "alternative", "alternatives", "rationale", "superseded"),
        ["decision", "knowledge_fact", "source", "github_pull_request"],
    ),
    (
        QueryIntent.GITHUB_CONTRIBUTION,
        (
            "github",
            "commit",
            "commits",
            "pull request",
            "pull requests",
            "diff",
            "changed files",
            "changed in",
            "changed recently",
            "modified",
            "migration",
            "migrations",
            "undocumented",
            "no associated documentation",
            "code map",
            "repository",
        ),
        [
            "github_commit",
            "github_pull_request",
            "github_changed_file",
            "contribution_link",
            "github_risk_signal",
            "code_component",
            "decision",
            "task",
        ],
    ),
    (
        QueryIntent.WORK_PROGRESS,
        ("task", "tasks", "blocked", "blocker", "blockers", "unfinished", "remaining", "todo", "to_do", "in_progress", "backlog", "dependency", "dependencies", "progress"),
        ["task", "open_question", "handover", "contribution_link"],
    ),
    (
        QueryIntent.OPEN_QUESTIONS_RISKS,
        ("open question", "open questions", "question", "questions", "unresolved", "risk", "risks", "concern", "concerns", "conflict", "contradiction"),
        ["open_question", "knowledge_fact", "decision", "github_risk_signal"],
    ),
    (
        QueryIntent.KNOWLEDGE_CONTINUITY,
        ("handover", "onboarding", "new member", "understand first", "departing", "continuity", "replaced"),
        ["handover", "knowledge_fact", "decision", "open_question", "github_commit"],
    ),
    (
        QueryIntent.PROJECT_OVERVIEW,
        ("built", "architecture", "component", "components", "overview", "purpose", "tech stack", "goals", "system", "module"),
        ["project_metadata", "code_component", "source", "decision", "github_commit"],
    ),
    (
        QueryIntent.TECHNICAL_DECISION,
        ("why",),
        ["decision", "knowledge_fact", "source"],
    ),
]

_SAFE_INTENT_SYNONYMS: dict[str, tuple[str, ...]] = {
    "blocked": ("blocked",),
    "unfinished": ("to_do", "in_progress", "blocked", "backlog", "open"),
    "remaining": ("to_do", "in_progress", "blocked", "open"),
    "superseded": ("superseded",),
    "contradiction": ("contradicted", "conflict"),
    "conflict": ("contradicted",),
    "migration": ("db_migration", "migrations", "migration"),
    "migrations": ("db_migration", "migrations", "migration"),
    "security": ("security_sensitive", "auth", "authentication"),
    "authentication": ("security_sensitive", "auth"),
    "undocumented": ("undocumented_hotspot", "documentation", "signal"),
    "documentation": ("undocumented_hotspot", "documentation"),
}


def normalize_query(query: str) -> str:
    """Normalize user query whitespace while discarding control characters."""
    cleaned = re.sub(r"[\x00-\x1f\x7f]+", " ", query)
    return re.sub(r"\s+", " ", cleaned).strip()


def classify_query_intent(normalized_query: str) -> QueryIntent:
    """Classify the project-intelligence category deterministically by keyword cues."""
    lowered = normalized_query.lower()
    for intent, cues, _ in _INTENT_RULES:
        for cue in cues:
            if " " in cue:
                if cue in lowered:
                    return intent
            elif re.search(rf"\b{re.escape(cue)}\b", lowered):
                return intent
    return QueryIntent.GENERAL_FACTUAL


def extract_plan_tokens(normalized_query: str, intent: QueryIntent) -> list[str]:
    """Extract ordered unique non-stopword tokens with strictly bounded safe status expansion."""
    raw_tokens = [tok for tok in _TOKEN_RE.findall(normalized_query.lower()) if tok not in _STOPWORDS]
    expanded: list[str] = []
    seen: set[str] = set()
    for tok in raw_tokens:
        if tok not in seen:
            seen.add(tok)
            expanded.append(tok)
        for syn in _SAFE_INTENT_SYNONYMS.get(tok, ()):
            if syn not in seen:
                seen.add(syn)
                expanded.append(syn)
    # Include high-signal intent markers when the query is an intent-focused status/overview ask
    if intent == QueryIntent.WORK_PROGRESS and not any(t in seen for t in ("blocked", "to_do", "in_progress")):
        if "progress" in seen or "status" in seen:
            for extra in ("in_progress", "blocked", "to_do"):
                if extra not in seen:
                    seen.add(extra)
                    expanded.append(extra)
    return expanded[:24]


def build_retrieval_plan(query: str, *, max_candidates: int = 18) -> RetrievalPlan:
    """Build a deterministic RetrievalPlan for project evidence lookup."""
    normalized = normalize_query(query) or "project"
    intent = classify_query_intent(normalized)
    tokens = extract_plan_tokens(normalized, intent)
    boosted: list[str] = []
    for rule_intent, _, types in _INTENT_RULES:
        if rule_intent == intent:
            boosted = list(types)
            break
    lowered = normalized.lower()
    include_superseded = (
        intent in {QueryIntent.TECHNICAL_DECISION, QueryIntent.KNOWLEDGE_CONTINUITY}
        and any(w in lowered for w in ("supersed", "replaced", "obsolete", "old", "history", "changed"))
    ) or any(w in lowered for w in ("supersed", "replaced"))
    return RetrievalPlan(
        raw_query=query,
        normalized_query=normalized,
        intent=intent,
        tokens=tokens,
        boosted_record_types=boosted,
        include_superseded=include_superseded,
        include_private_user_ai=False,
        max_candidates=max_candidates,
    )
