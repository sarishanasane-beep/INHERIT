# INHERIT — Part 20.7: GitHub Repository & Presentation Audit

**Date:** 2026-12-20  
**Repository:** `D:\Projects\INHERIT`  
**Remote:** `https://github.com/sarishanasane-beep/INHERIT.git` (`master`)

## 1. Remote Access Capability
- `git ls-remote origin refs/heads/master`: **SUCCEEDED** (`6afdf4e710031408b417e938ef788c05f0efce46`).
- GitHub CLI (`gh`): **`GH_AVAILABLE=False`** (not installed in this environment). Therefore, GitHub API metadata—repository visibility, branches beyond `master`, tags/releases, PRs, issues, live workflow run statuses, workflow permission settings, and GitHub secret-scanning toggles—are **`NOT_VERIFIED_IN_THIS_ENV`**. No API states were assumed or fabricated.

## 2. README.md Accuracy Assessment (Read-Only)
`README.md` (`59` lines) accurately states INHERIT's philosophy and basic local setup commands, but is **outdated** in several areas:
1. **Stale migration range (line 10):** States `20261209_0001` through `20261214_0009` — actual head is **`20261218_0012_recommendations_and_proactive_alerts`**.
2. **Missing major capabilities:** Does not describe Part 18 conversational AI modes (`General AI` vs. `Project Intelligence`), Part 19 Proactive Project Intelligence (risks, dependencies, health, recommendations, alerts), or Part 20 retrieval/citation/resilience work.
3. **Missing operational sections:** No documentation for `AI_PROVIDER_MODE` (`mock` vs. `dev_bharatcode`), PostgreSQL installation/RLS setup, running `worker/`, or tenant-isolation architecture.
4. **Hardcoded Windows path:** Uses `D:\Projects\INHERIT` in setup headings.

## 3. Recommended Updates Before Public Presentation
- Update migration head to `20261218_0012` and document Parts 18–20 capabilities.
- Add sections for `AI_PROVIDER_MODE`, PostgreSQL + RLS architecture, background worker startup, and current development status.
- Remove hardcoded local Windows paths from headings.
