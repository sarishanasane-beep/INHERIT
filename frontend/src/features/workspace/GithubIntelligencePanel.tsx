import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Check, GitCommit, GitPullRequest, Link2, RefreshCw, Sparkles, X } from "lucide-react";
import { StatusBadge } from "../../components/StatusBadge";
import { apiRequest, refreshQuery } from "../../lib/api";
import type {
  DecisionItem,
  KnowledgeRiskSignal,
  ProjectRepositoryItem,
  RepositoryCommitItem,
  RepositoryPullRequestItem,
  TaskItem,
} from "../../types/api";

interface Props {
  token: string | null;
  baseProjectPath: string;
  onError: (msg: string | null) => void;
  onNotice: (msg: string | null) => void;
}

export function GithubIntelligencePanel({ token, baseProjectPath, onError, onNotice }: Props) {
  const qc = useQueryClient();
  const [repoUrl, setRepoUrl] = useState("");
  const [branch, setBranch] = useState("main");
  const [searchText, setSearchText] = useState("");
  const [categoryFilter, setCategoryFilter] = useState("");
  const [selectedCommitId, setSelectedCommitId] = useState("");
  const [selectedPrId, setSelectedPrId] = useState("");
  const [linkTargetType, setLinkTargetType] = useState<"task" | "decision">("task");
  const [linkTargetId, setLinkTargetId] = useState("");
  const [linkRationale, setLinkRationale] = useState("");

  const reposQuery = useQuery({
    queryKey: ["github-repos", baseProjectPath],
    enabled: Boolean(baseProjectPath),
    queryFn: () =>
      apiRequest<{ repositories: ProjectRepositoryItem[]; risk_signals: KnowledgeRiskSignal[] }>(
        `${baseProjectPath}/github/repositories`,
        { token }
      ),
  });

  const contributionsQuery = useQuery({
    queryKey: ["github-contributions", baseProjectPath, searchText, categoryFilter],
    enabled: Boolean(baseProjectPath),
    queryFn: () => {
      const params = new URLSearchParams();
      if (searchText.trim()) params.set("q", searchText.trim());
      if (categoryFilter) params.set("category", categoryFilter);
      const qs = params.toString() ? `?${params.toString()}` : "";
      return apiRequest<{
        commits: RepositoryCommitItem[];
        pull_requests: RepositoryPullRequestItem[];
      }>(`${baseProjectPath}/github/contributions${qs}`, { token });
    },
  });

  const commitDetailQuery = useQuery({
    queryKey: ["github-commit-detail", baseProjectPath, selectedCommitId],
    enabled: Boolean(baseProjectPath && selectedCommitId),
    queryFn: () =>
      apiRequest<RepositoryCommitItem>(
        `${baseProjectPath}/github/contributions/commits/${selectedCommitId}`,
        { token }
      ),
  });

  const prDetailQuery = useQuery({
    queryKey: ["github-pr-detail", baseProjectPath, selectedPrId],
    enabled: Boolean(baseProjectPath && selectedPrId),
    queryFn: () =>
      apiRequest<RepositoryPullRequestItem>(
        `${baseProjectPath}/github/contributions/pull-requests/${selectedPrId}`,
        { token }
      ),
  });

  const tasksQuery = useQuery({
    queryKey: ["tasks", baseProjectPath],
    enabled: Boolean(baseProjectPath),
    queryFn: () => apiRequest<TaskItem[]>(`${baseProjectPath}/tasks`, { token }),
  });

  const decisionsQuery = useQuery({
    queryKey: ["decisions", baseProjectPath],
    enabled: Boolean(baseProjectPath),
    queryFn: () => apiRequest<DecisionItem[]>(`${baseProjectPath}/decisions`, { token }),
  });

  async function invalidateGithubQueries() {
    await refreshQuery(qc, ["github-repos", baseProjectPath]);
    await refreshQuery(qc, ["github-contributions", baseProjectPath]);
    await refreshQuery(qc, ["codemap", baseProjectPath]);
    await refreshQuery(qc, ["sources", baseProjectPath]);
    if (selectedCommitId) {
      await refreshQuery(qc, ["github-commit-detail", baseProjectPath, selectedCommitId]);
    }
    if (selectedPrId) {
      await refreshQuery(qc, ["github-pr-detail", baseProjectPath, selectedPrId]);
    }
  }

  const connectMut = useMutation({
    mutationFn: () =>
      apiRequest(`${baseProjectPath}/github/repositories`, {
        method: "POST",
        token,
        body: JSON.stringify({ repo_url: repoUrl.trim(), branch: branch.trim() || "main" }),
      }),
    onSuccess: async () => {
      onError(null);
      onNotice("Public GitHub repository connected.");
      setRepoUrl("");
      await invalidateGithubQueries();
    },
    onError: (err) => onError(err.message),
  });

  const syncMut = useMutation({
    mutationFn: (repositoryId: string) =>
      apiRequest(`${baseProjectPath}/github/repositories/${repositoryId}/sync`, {
        method: "POST",
        token,
        body: JSON.stringify({}),
      }),
    onSuccess: async () => {
      onError(null);
      onNotice("GitHub repository synchronized.");
      await invalidateGithubQueries();
    },
    onError: (err) => onError(err.message),
  });

  const createLinkMut = useMutation({
    mutationFn: ({
      contributionType,
      contributionId,
    }: {
      contributionType: "commit" | "pull_request";
      contributionId: string;
    }) =>
      apiRequest(`${baseProjectPath}/github/links`, {
        method: "POST",
        token,
        body: JSON.stringify({
          contribution_type: contributionType,
          contribution_id: contributionId,
          target_type: linkTargetType,
          target_id: linkTargetId,
          rationale: linkRationale.trim(),
        }),
      }),
    onSuccess: async () => {
      onError(null);
      onNotice("Contribution relationship suggested.");
      setLinkRationale("");
      setLinkTargetId("");
      await invalidateGithubQueries();
    },
    onError: (err) => onError(err.message),
  });

  const reviewLinkMut = useMutation({
    mutationFn: ({ linkId, action }: { linkId: string; action: "confirm" | "reject" | "supersede" }) =>
      apiRequest(`${baseProjectPath}/github/links/${linkId}/review`, {
        method: "POST",
        token,
        body: JSON.stringify({ action }),
      }),
    onSuccess: async (_res, vars) => {
      onError(null);
      onNotice(`Contribution link marked ${vars.action}ed.`);
      await invalidateGithubQueries();
    },
    onError: (err) => onError(err.message),
  });

  const interpretMut = useMutation({
    mutationFn: ({
      contributionType,
      contributionId,
    }: {
      contributionType: "commit" | "pull_request";
      contributionId: string;
    }) =>
      apiRequest(
        `${baseProjectPath}/github/contributions/${contributionType}/${contributionId}/interpret`,
        { method: "POST", token }
      ),
    onSuccess: async () => {
      onError(null);
      onNotice("AI interpretation generated (labelled unverified until human review).");
      await refreshQuery(qc, ["facts", baseProjectPath]);
    },
    onError: (err) => onError(err.message),
  });

  const repos = reposQuery.data?.repositories ?? [];
  const risks = reposQuery.data?.risk_signals ?? [];
  const commits = contributionsQuery.data?.commits ?? [];
  const prs = contributionsQuery.data?.pull_requests ?? [];

  const activeDetail = selectedCommitId
    ? { type: "commit" as const, data: commitDetailQuery.data }
    : selectedPrId
    ? { type: "pull_request" as const, data: prDetailQuery.data }
    : null;

  return (
    <section className="space-y-4">
      {/* Repository Connection & Sync Panel */}
      <div className="rounded-xl border border-slate-200 bg-white p-4">
        <h2 className="text-sm font-semibold text-slate-900">Public GitHub Repositories</h2>
        <p className="mt-1 text-xs text-slate-600">
          Read-only public repository synchronization. External commit messages and diffs are treated strictly as untrusted data.
        </p>

        <form
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            if (repoUrl.trim()) connectMut.mutate();
          }}
          className="mt-3 flex flex-wrap gap-2"
        >
          <input
            aria-label="GitHub repository URL"
            placeholder="https://github.com/owner/repo"
            value={repoUrl}
            onChange={(e) => setRepoUrl(e.target.value)}
            className="min-w-64 flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
          />
          <input
            aria-label="Repository branch"
            placeholder="Branch (default main)"
            value={branch}
            onChange={(e) => setBranch(e.target.value)}
            className="w-36 rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
          />
          <button
            type="submit"
            disabled={!repoUrl.trim() || connectMut.isPending}
            className="rounded-lg bg-slate-900 px-4 py-1.5 text-xs font-medium text-white disabled:opacity-50"
          >
            {connectMut.isPending ? "Connecting..." : "Connect Repository"}
          </button>
        </form>

        <div className="mt-4 space-y-2">
          {repos.length === 0 && (
            <p className="text-xs text-slate-500">No public GitHub repositories connected yet.</p>
          )}
          {repos.map((r) => (
            <div
              key={r.id}
              className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs"
            >
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-semibold text-slate-900">{r.full_name}</span>
                  <StatusBadge value={r.connection_status} />
                  <span className="rounded bg-white px-2 py-0.5 font-mono text-[11px] text-slate-600">
                    branch: {r.default_branch}
                  </span>
                  <span className="rounded bg-white px-2 py-0.5 text-[11px] text-slate-600">
                    {r.visibility}
                  </span>
                </div>
                {r.description && <p className="mt-1 text-slate-600">{r.description}</p>}
                <div className="mt-1 text-[11px] text-slate-500">
                  {r.last_synced_at
                    ? `Last synced: ${new Date(r.last_synced_at).toLocaleString()}`
                    : "Never synchronized"}
                  {r.latest_sync_run && (
                    <span>
                      {" "}
                      | Run: {r.latest_sync_run.commits_fetched} commits,{" "}
                      {r.latest_sync_run.pulls_fetched} PRs, {r.latest_sync_run.files_processed} files
                    </span>
                  )}
                </div>
                {r.last_error && (
                  <p className="mt-1 text-[11px] text-rose-700">Sync error: {r.last_error}</p>
                )}
              </div>
              <button
                type="button"
                onClick={() => syncMut.mutate(r.id)}
                disabled={syncMut.isPending}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-800 hover:bg-slate-100 disabled:opacity-50"
              >
                <RefreshCw className="h-3.5 w-3.5" />
                {syncMut.isPending ? "Syncing..." : r.connection_status === "error" ? "Retry Sync" : "Sync Now"}
              </button>
            </div>
          ))}
        </div>
      </div>

      {/* Knowledge-Risk Signals */}
      {risks.length > 0 && (
        <div className="rounded-xl border border-amber-200 bg-amber-50/40 p-4">
          <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-amber-900">
            <AlertTriangle className="h-3.5 w-3.5" />
            Structural Continuity Signals (Advisories Only)
          </div>
          <ul className="mt-2 space-y-1.5 text-xs">
            {risks.map((sig, i) => (
              <li key={`${sig.signal_type}-${i}`} className="rounded border border-amber-200 bg-white p-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-amber-900">
                    {sig.label}: {sig.severity}
                  </span>
                  <span className="font-medium text-slate-900">{sig.title}</span>
                </div>
                <p className="mt-0.5 text-[11px] text-slate-600">{sig.description}</p>
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* Contribution Timeline + Detail */}
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="space-y-3 rounded-xl border border-slate-200 bg-white p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-semibold text-slate-900">Contribution Timeline</h3>
            <div className="flex gap-1.5">
              <input
                aria-label="Filter contributions"
                placeholder="Search commit, PR, message..."
                value={searchText}
                onChange={(e) => setSearchText(e.target.value)}
                className="rounded border border-slate-300 px-2.5 py-1 text-xs"
              />
              <select
                aria-label="Filter category"
                value={categoryFilter}
                onChange={(e) => setCategoryFilter(e.target.value)}
                className="rounded border border-slate-300 bg-white px-2 py-1 text-xs"
              >
                <option value="">All categories</option>
                <option value="api_route">api_route</option>
                <option value="db_model">db_model</option>
                <option value="db_migration">db_migration</option>
                <option value="security_sensitive">security_sensitive</option>
                <option value="test_suite">test_suite</option>
                <option value="documentation">documentation</option>
                <option value="frontend_component">frontend_component</option>
              </select>
            </div>
          </div>

          {prs.length > 0 && (
            <div className="space-y-1.5">
              <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                Pull Requests ({prs.length})
              </div>
              {prs.map((pr) => (
                <button
                  key={pr.id}
                  type="button"
                  onClick={() => {
                    setSelectedCommitId("");
                    setSelectedPrId(pr.id);
                  }}
                  className={`w-full rounded-lg border p-2.5 text-left text-xs ${
                    selectedPrId === pr.id
                      ? "border-slate-900 bg-slate-900 text-white"
                      : "border-slate-200 bg-slate-50 text-slate-800 hover:bg-slate-100"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="inline-flex items-center gap-1 font-semibold">
                      <GitPullRequest className="h-3.5 w-3.5" />#{pr.pr_number} {pr.title}
                    </span>
                    <StatusBadge value={pr.state} />
                  </div>
                  <div className="mt-1 flex flex-wrap gap-1">
                    {pr.classification_tags.map((t) => (
                      <span
                        key={t}
                        className="rounded bg-white/90 px-1.5 py-0.5 text-[10px] text-slate-700"
                      >
                        {t}
                      </span>
                    ))}
                  </div>
                </button>
              ))}
            </div>
          )}

          <div className="space-y-1.5">
            <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
              Commits ({commits.length})
            </div>
            {commits.length === 0 && (
              <p className="text-xs text-slate-500">
                No commits synced yet. Connect a public GitHub repo and run Sync Now.
              </p>
            )}
            {commits.map((c) => (
              <button
                key={c.id}
                type="button"
                onClick={() => {
                  setSelectedPrId("");
                  setSelectedCommitId(c.id);
                }}
                className={`w-full rounded-lg border p-2.5 text-left text-xs ${
                  selectedCommitId === c.id
                    ? "border-slate-900 bg-slate-900 text-white"
                    : "border-slate-200 bg-slate-50 text-slate-800 hover:bg-slate-100"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-1 font-semibold">
                    <GitCommit className="h-3.5 w-3.5" />
                    <span className="font-mono">{c.sha.slice(0, 7)}</span> {c.title}
                  </span>
                  <span className="text-[11px] opacity-80">
                    +{c.additions}/-{c.deletions} ({c.changed_files_count} files)
                  </span>
                </div>
                <div className="mt-1 flex flex-wrap items-center gap-1">
                  {c.classification_tags.map((t) => (
                    <span key={t} className="rounded bg-white/90 px-1.5 py-0.5 text-[10px] text-slate-700">
                      {t}
                    </span>
                  ))}
                  {c.links.length > 0 && (
                    <span className="ml-auto text-[10px] underline">
                      {c.links.length} knowledge link(s)
                    </span>
                  )}
                </div>
              </button>
            ))}
          </div>
        </div>

        {/* Contribution Detail & Knowledge Links */}
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          {!activeDetail || !activeDetail.data ? (
            <p className="text-xs text-slate-500">
              Select a commit or pull request from the timeline to inspect changed files, static imports, and project knowledge links.
            </p>
          ) : (
            <div className="space-y-3 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-sm font-semibold text-slate-900">
                  {activeDetail.type === "commit"
                    ? `Commit ${(activeDetail.data as RepositoryCommitItem).sha.slice(0, 7)}: ${activeDetail.data.title}`
                    : `PR #${(activeDetail.data as RepositoryPullRequestItem).pr_number}: ${activeDetail.data.title}`}
                </h3>
                <button
                  type="button"
                  onClick={() =>
                    interpretMut.mutate({
                      contributionType: activeDetail.type,
                      contributionId: activeDetail.data!.id,
                    })
                  }
                  disabled={interpretMut.isPending}
                  className="inline-flex items-center gap-1 rounded border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-[11px] font-medium text-indigo-800 hover:bg-indigo-100"
                >
                  <Sparkles className="h-3 w-3" />
                  Generate AI Interpretation
                </button>
              </div>

              <p className="whitespace-pre-wrap rounded border border-slate-200 bg-slate-50 p-2 text-slate-700">
                {activeDetail.type === "commit"
                  ? (activeDetail.data as RepositoryCommitItem).message
                  : (activeDetail.data as RepositoryPullRequestItem).description || "(No PR description)"}
              </p>

              {/* Changed Files */}
              <div>
                <div className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                  Changed Files ({activeDetail.data.files?.length ?? 0})
                </div>
                <div className="space-y-2">
                  {(activeDetail.data.files ?? []).map((f) => (
                    <div key={f.id} className="rounded border border-slate-200 p-2">
                      <div className="flex flex-wrap items-center justify-between gap-1">
                        <span className="font-mono font-semibold text-slate-900">{f.file_path}</span>
                        <div className="flex flex-wrap gap-1">
                          <StatusBadge value={f.change_status} />
                          {f.categories.map((cat) => (
                            <StatusBadge key={cat} value={cat} />
                          ))}
                        </div>
                      </div>
                      {f.static_imports.length > 0 && (
                        <div className="mt-1 text-[11px] text-slate-600">
                          Static imports: <span className="font-mono">{f.static_imports.join(", ")}</span>
                        </div>
                      )}
                      {f.diff_excerpt && (
                        <pre className="mt-1.5 max-h-36 overflow-auto rounded bg-slate-900 p-2 font-mono text-[10px] text-slate-100">
                          {f.diff_excerpt}
                        </pre>
                      )}
                    </div>
                  ))}
                </div>
              </div>

              {/* Linked Project Knowledge + Confirm/Reject */}
              <div>
                <div className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                  Linked Project Knowledge ({activeDetail.data.links.length})
                </div>
                <div className="space-y-1.5">
                  {activeDetail.data.links.map((lnk) => (
                    <div
                      key={lnk.id}
                      className="flex flex-wrap items-center justify-between gap-2 rounded border border-slate-200 bg-slate-50 p-2"
                    >
                      <div>
                        <div className="flex flex-wrap items-center gap-1.5">
                          <StatusBadge value={lnk.link_status} />
                          <span className="font-medium text-slate-900">{lnk.target_label}</span>
                          <span className="text-[10px] text-slate-500">
                            ({lnk.origin}, conf {Math.round(lnk.confidence * 100)}%)
                          </span>
                        </div>
                        <p className="mt-0.5 text-[11px] text-slate-600">{lnk.rationale}</p>
                      </div>
                      <div className="flex gap-1">
                        {lnk.link_status !== "confirmed" && (
                          <button
                            type="button"
                            onClick={() => reviewLinkMut.mutate({ linkId: lnk.id, action: "confirm" })}
                            className="inline-flex items-center gap-1 rounded border border-emerald-300 bg-white px-2 py-0.5 text-[11px] font-medium text-emerald-800 hover:bg-emerald-50"
                          >
                            <Check className="h-3 w-3" />
                            Confirm Link
                          </button>
                        )}
                        {lnk.link_status !== "rejected" && (
                          <button
                            type="button"
                            onClick={() => reviewLinkMut.mutate({ linkId: lnk.id, action: "reject" })}
                            className="inline-flex items-center gap-1 rounded border border-rose-300 bg-white px-2 py-0.5 text-[11px] font-medium text-rose-800 hover:bg-rose-50"
                          >
                            <X className="h-3 w-3" />
                            Reject
                          </button>
                        )}
                      </div>
                    </div>
                  ))}
                </div>

                {/* Suggest New Relationship */}
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (linkTargetId) {
                      createLinkMut.mutate({
                        contributionType: activeDetail.type,
                        contributionId: activeDetail.data!.id,
                      });
                    }
                  }}
                  className="mt-2 flex flex-wrap gap-1.5 border-t border-slate-100 pt-2"
                >
                  <select
                    aria-label="Knowledge link target type"
                    value={linkTargetType}
                    onChange={(e) => {
                      setLinkTargetType(e.target.value as "task" | "decision");
                      setLinkTargetId("");
                    }}
                    className="rounded border border-slate-300 bg-white px-2 py-1 text-xs"
                  >
                    <option value="task">Task</option>
                    <option value="decision">Technical Decision</option>
                  </select>
                  <select
                    aria-label="Knowledge link target"
                    value={linkTargetId}
                    onChange={(e) => setLinkTargetId(e.target.value)}
                    className="flex-1 rounded border border-slate-300 bg-white px-2 py-1 text-xs"
                  >
                    <option value="">Select {linkTargetType}...</option>
                    {linkTargetType === "task"
                      ? (tasksQuery.data ?? []).map((t) => (
                          <option key={t.id} value={t.id}>
                            {t.title} [{t.status}]
                          </option>
                        ))
                      : (decisionsQuery.data ?? []).map((d) => (
                          <option key={d.id} value={d.id}>
                            {d.title} [{d.status}]
                          </option>
                        ))}
                  </select>
                  <input
                    placeholder="Link rationale..."
                    value={linkRationale}
                    onChange={(e) => setLinkRationale(e.target.value)}
                    className="rounded border border-slate-300 px-2 py-1 text-xs"
                  />
                  <button
                    type="submit"
                    disabled={!linkTargetId || createLinkMut.isPending}
                    className="inline-flex items-center gap-1 rounded bg-slate-900 px-2.5 py-1 text-xs font-medium text-white disabled:opacity-50"
                  >
                    <Link2 className="h-3 w-3" />
                    Suggest Link
                  </button>
                </form>
              </div>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
