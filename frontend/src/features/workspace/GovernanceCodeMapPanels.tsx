import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { StatusBadge } from "../../components/StatusBadge";
import { apiRequest, refreshQuery } from "../../lib/api";
import type {
  CodeMapData,
  DecisionItem,
  OpenQuestionItem,
  ProjectMemberItem,
} from "../../types/api";

interface Props {
  token: string | null;
  baseProjectPath: string;
  onError: (msg: string | null) => void;
  onNotice: (msg: string | null) => void;
}

export function DecisionsPanel({ token, baseProjectPath, onError, onNotice }: Props) {
  const qc = useQueryClient();
  const [title, setTitle] = useState("");
  const [problem, setProblem] = useState("");
  const [solution, setSolution] = useState("");
  const [rationale, setRationale] = useState("");
  const [editingId, setEditingId] = useState("");
  const [editStatus, setEditStatus] = useState("accepted");
  const [editRationale, setEditRationale] = useState("");

  const decisionsQuery = useQuery({
    queryKey: ["decisions", baseProjectPath],
    enabled: Boolean(baseProjectPath),
    queryFn: () => apiRequest<DecisionItem[]>(`${baseProjectPath}/decisions`, { token }),
  });

  const createMut = useMutation({
    mutationFn: () =>
      apiRequest(`${baseProjectPath}/decisions`, {
        method: "POST",
        token,
        body: JSON.stringify({
          title: title.trim(),
          context: "Recorded from workspace decision log.",
          problem: problem.trim(),
          chosen_solution: solution.trim(),
          rationale: rationale.trim(),
          status: "accepted",
        }),
      }),
    onSuccess: async () => {
      onError(null);
      onNotice("Decision recorded.");
      setTitle("");
      setProblem("");
      setSolution("");
      setRationale("");
      await refreshQuery(qc, ["decisions", baseProjectPath]);
      await refreshQuery(qc, ["overview", baseProjectPath]);
    },
    onError: (err) => onError(err.message),
  });

  const patchMut = useMutation({
    mutationFn: () =>
      apiRequest(`${baseProjectPath}/decisions/${editingId}`, {
        method: "PATCH",
        token,
        body: JSON.stringify({ status: editStatus, rationale: editRationale }),
      }),
    onSuccess: async () => {
      onError(null);
      onNotice("Decision updated.");
      setEditingId("");
      await refreshQuery(qc, ["decisions", baseProjectPath]);
    },
    onError: (err) => onError(err.message),
  });

  return (
    <section className="space-y-4">
      <form
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          if (title.trim() && problem.trim() && solution.trim()) createMut.mutate();
        }}
        className="grid gap-2 rounded-xl border border-slate-200 bg-white p-4 sm:grid-cols-2"
      >
        <input
          placeholder="Decision title (ADR)"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm sm:col-span-2"
        />
        <input
          placeholder="Problem statement"
          value={problem}
          onChange={(e) => setProblem(e.target.value)}
          className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
        />
        <input
          placeholder="Chosen solution"
          value={solution}
          onChange={(e) => setSolution(e.target.value)}
          className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
        />
        <input
          placeholder="Rationale"
          value={rationale}
          onChange={(e) => setRationale(e.target.value)}
          className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm sm:col-span-2"
        />
        <div>
          <button type="submit" className="rounded-lg bg-slate-900 px-4 py-1.5 text-xs font-medium text-white">
            Record Decision
          </button>
        </div>
      </form>

      <div className="space-y-2">
        {(decisionsQuery.data ?? []).map((d) => (
          <div key={d.id} className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="flex items-center justify-between gap-2">
              <div className="text-sm font-semibold text-slate-900">{d.title}</div>
              <div className="flex items-center gap-2">
                <StatusBadge value={d.status} />
                <button
                  type="button"
                  onClick={() => {
                    setEditingId(d.id);
                    setEditStatus(d.status);
                    setEditRationale(d.rationale);
                  }}
                  className="rounded border border-slate-300 px-2.5 py-1 text-xs text-slate-700 hover:bg-slate-50"
                >
                  Edit
                </button>
              </div>
            </div>
            <p className="mt-1 text-xs text-slate-700">Solution: {d.chosen_solution}</p>
            <p className="mt-1 text-xs text-slate-500">Rationale: {d.rationale}</p>

            {editingId === d.id && (
              <div className="mt-3 flex flex-wrap gap-2 border-t border-slate-100 pt-3">
                <select
                  aria-label="Edit decision status"
                  value={editStatus}
                  onChange={(e) => setEditStatus(e.target.value)}
                  className="rounded border border-slate-300 bg-white px-2.5 py-1 text-xs"
                >
                  <option value="proposed">proposed</option>
                  <option value="accepted">accepted</option>
                  <option value="under_review">under_review</option>
                  <option value="superseded">superseded</option>
                  <option value="rejected">rejected</option>
                </select>
                <input
                  value={editRationale}
                  onChange={(e) => setEditRationale(e.target.value)}
                  className="flex-1 rounded border border-slate-300 px-2.5 py-1 text-xs"
                />
                <button
                  type="button"
                  onClick={() => patchMut.mutate()}
                  className="rounded bg-slate-900 px-3 py-1 text-xs font-medium text-white"
                >
                  Save Decision
                </button>
              </div>
            )}
          </div>
        ))}
      </div>
    </section>
  );
}

export function QuestionsPanel({ token, baseProjectPath, onError, onNotice }: Props) {
  const qc = useQueryClient();
  const [questionText, setQuestionText] = useState("");
  const [priority, setPriority] = useState<"low" | "medium" | "high">("medium");
  const [resolutionMap, setResolutionMap] = useState<Record<string, string>>({});

  const questionsQuery = useQuery({
    queryKey: ["questions", baseProjectPath],
    enabled: Boolean(baseProjectPath),
    queryFn: () => apiRequest<OpenQuestionItem[]>(`${baseProjectPath}/questions`, { token }),
  });

  const createMut = useMutation({
    mutationFn: () =>
      apiRequest(`${baseProjectPath}/questions`, {
        method: "POST",
        token,
        body: JSON.stringify({ question: questionText.trim(), priority }),
      }),
    onSuccess: async () => {
      onError(null);
      onNotice("Open question added.");
      setQuestionText("");
      await refreshQuery(qc, ["questions", baseProjectPath]);
      await refreshQuery(qc, ["overview", baseProjectPath]);
    },
    onError: (err) => onError(err.message),
  });

  const patchMut = useMutation({
    mutationFn: ({ id, status, resolution }: { id: string; status: string; resolution?: string }) =>
      apiRequest(`${baseProjectPath}/questions/${id}`, {
        method: "PATCH",
        token,
        body: JSON.stringify({
          status,
          resolution_summary: resolution ?? undefined,
        }),
      }),
    onSuccess: () => {
      onError(null);
      onNotice("Question updated.");
      qc.invalidateQueries({ queryKey: ["questions", baseProjectPath] });
    },
    onError: (err) => onError(err.message),
  });

  return (
    <section className="space-y-4">
      <form
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          if (questionText.trim()) createMut.mutate();
        }}
        className="flex flex-wrap gap-2 rounded-xl border border-slate-200 bg-white p-3"
      >
        <input
          placeholder="Add an unresolved project question..."
          value={questionText}
          onChange={(e) => setQuestionText(e.target.value)}
          className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
        />
        <select
          aria-label="Question priority"
          value={priority}
          onChange={(e) => setPriority(e.target.value as "low" | "medium" | "high")}
          className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
        >
          <option value="low">low</option>
          <option value="medium">medium</option>
          <option value="high">high</option>
        </select>
        <button type="submit" className="rounded-lg bg-slate-900 px-4 py-1.5 text-sm font-medium text-white">
          Add Question
        </button>
      </form>

      <div className="space-y-2">
        {(questionsQuery.data ?? []).map((q) => (
          <div key={q.id} className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="text-sm font-medium text-slate-900">{q.question}</div>
              <div className="flex items-center gap-2">
                <StatusBadge value={q.status} />
                <select
                  aria-label={`Status for question ${q.question}`}
                  value={q.status}
                  onChange={(e) =>
                    patchMut.mutate({
                      id: q.id,
                      status: e.target.value,
                      resolution: resolutionMap[q.id] ?? q.resolution_summary ?? undefined,
                    })
                  }
                  className="rounded border border-slate-300 bg-white px-2 py-1 text-xs"
                >
                  <option value="open">open</option>
                  <option value="in_progress">in_progress</option>
                  <option value="resolved">resolved</option>
                  <option value="closed">closed</option>
                </select>
              </div>
            </div>
            <div className="mt-2 flex gap-2">
              <input
                placeholder="Resolution summary..."
                value={resolutionMap[q.id] ?? q.resolution_summary ?? ""}
                onChange={(e) =>
                  setResolutionMap((prev) => ({ ...prev, [q.id]: e.target.value }))
                }
                className="flex-1 rounded border border-slate-300 px-2.5 py-1 text-xs"
              />
              <button
                type="button"
                onClick={() =>
                  patchMut.mutate({
                    id: q.id,
                    status: "resolved",
                    resolution: resolutionMap[q.id] ?? q.resolution_summary ?? "Resolved in workspace.",
                  })
                }
                className="rounded border border-slate-300 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                Resolve
              </button>
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}

export function CodeMapPanel({ token, baseProjectPath, onError, onNotice }: Props) {
  const qc = useQueryClient();
  const [compName, setCompName] = useState("");
  const [compType, setCompType] = useState<string>("service");
  const [compPath, setCompPath] = useState("");
  const [compOwner, setCompOwner] = useState("");
  const [sourceCompId, setSourceCompId] = useState("");
  const [targetCompId, setTargetCompId] = useState("");
  const [relType, setRelType] = useState<string>("calls");
  const [searchTerm, setSearchTerm] = useState("");
  const [typeFilter, setTypeFilter] = useState("");
  const [selectedCompId, setSelectedCompId] = useState("");

  const codeMapQuery = useQuery({
    queryKey: ["codemap", baseProjectPath, searchTerm, typeFilter],
    enabled: Boolean(baseProjectPath),
    queryFn: () => {
      const params = new URLSearchParams();
      if (searchTerm.trim()) params.set("q", searchTerm.trim());
      if (typeFilter) params.set("component_type", typeFilter);
      const qs = params.toString() ? `?${params.toString()}` : "";
      return apiRequest<CodeMapData>(`${baseProjectPath}/code-map${qs}`, { token });
    },
  });

  const membersQuery = useQuery({
    queryKey: ["project-members", baseProjectPath],
    enabled: Boolean(baseProjectPath),
    queryFn: () => apiRequest<ProjectMemberItem[]>(`${baseProjectPath}/members`, { token }),
  });

  const createCompMut = useMutation({
    mutationFn: () =>
      apiRequest(`${baseProjectPath}/code-map/components`, {
        method: "POST",
        token,
        body: JSON.stringify({
          name: compName.trim(),
          component_type: compType,
          repo_path: compPath.trim(),
          owner_user_id: compOwner || null,
        }),
      }),
    onSuccess: async () => {
      onError(null);
      onNotice("Code component registered.");
      setCompName("");
      setCompPath("");
      await refreshQuery(qc, ["codemap", baseProjectPath]);
    },
    onError: (err) => onError(err.message),
  });

  const createRelMut = useMutation({
    mutationFn: () =>
      apiRequest(`${baseProjectPath}/code-map/relationships`, {
        method: "POST",
        token,
        body: JSON.stringify({
          source_component_id: sourceCompId,
          target_component_id: targetCompId,
          relationship_type: relType,
        }),
      }),
    onSuccess: async () => {
      onError(null);
      onNotice("Component relationship added.");
      setSourceCompId("");
      setTargetCompId("");
      await refreshQuery(qc, ["codemap", baseProjectPath]);
    },
    onError: (err) => onError(err.message),
  });

  const components = codeMapQuery.data?.components ?? [];
  const relationships = codeMapQuery.data?.relationships ?? [];
  const compById = new Map(components.map((c) => [c.id, c]));
  const membersById = new Map((membersQuery.data ?? []).map((m) => [m.user_id, m]));

  return (
    <section className="space-y-4">
      <div className="grid gap-4 lg:grid-cols-2">
        <form
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            if (compName.trim()) createCompMut.mutate();
          }}
          className="space-y-2 rounded-xl border border-slate-200 bg-white p-4"
        >
          <h3 className="text-sm font-semibold text-slate-900">Register Component</h3>
          <div className="flex flex-wrap gap-2">
            <input
              placeholder="Component name"
              value={compName}
              onChange={(e) => setCompName(e.target.value)}
              className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
            />
            <select
              aria-label="Component type"
              value={compType}
              onChange={(e) => setCompType(e.target.value)}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
            >
              <option value="service">service</option>
              <option value="module">module</option>
              <option value="api_route">api_route</option>
              <option value="api_endpoint">api_endpoint</option>
              <option value="model">model</option>
              <option value="db_model">db_model</option>
              <option value="db_migration">db_migration</option>
              <option value="worker">worker</option>
              <option value="frontend_component">frontend_component</option>
              <option value="test_suite">test_suite</option>
              <option value="file">file</option>
            </select>
          </div>
          <div className="flex flex-wrap gap-2">
            <input
              placeholder="Repository path (e.g., backend/app/...)"
              value={compPath}
              onChange={(e) => setCompPath(e.target.value)}
              className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
            />
            <select
              aria-label="Component owner"
              value={compOwner}
              onChange={(e) => setCompOwner(e.target.value)}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
            >
              <option value="">Unowned</option>
              {(membersQuery.data ?? []).map((m) => (
                <option key={m.user_id} value={m.user_id}>
                  {m.display_name}
                </option>
              ))}
            </select>
            <button type="submit" className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-medium text-white">
              Add Component
            </button>
          </div>
        </form>

        <form
          onSubmit={(e: FormEvent) => {
            e.preventDefault();
            if (sourceCompId && targetCompId) createRelMut.mutate();
          }}
          className="space-y-2 rounded-xl border border-slate-200 bg-white p-4"
        >
          <h3 className="text-sm font-semibold text-slate-900">Link Component Relationship</h3>
          <div className="flex flex-wrap gap-2">
            <select
              aria-label="Source component"
              value={sourceCompId}
              onChange={(e) => setSourceCompId(e.target.value)}
              className="flex-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
            >
              <option value="">Source component...</option>
              {components.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
            <select
              aria-label="Relationship type"
              value={relType}
              onChange={(e) => setRelType(e.target.value)}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
            >
              <option value="calls">calls</option>
              <option value="depends_on">depends_on</option>
              <option value="imports">imports</option>
              <option value="implements">implements</option>
              <option value="tested_by">tested_by</option>
              <option value="documented_by">documented_by</option>
              <option value="decided_by">decided_by</option>
              <option value="reads">reads</option>
              <option value="writes">writes</option>
              <option value="publishes">publishes</option>
            </select>
            <select
              aria-label="Target component"
              value={targetCompId}
              onChange={(e) => setTargetCompId(e.target.value)}
              className="flex-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
            >
              <option value="">Target component...</option>
              {components.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
            <button
              type="submit"
              disabled={!sourceCompId || !targetCompId}
              className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50"
            >
              Link Edge
            </button>
          </div>
        </form>
      </div>

      <div className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white p-3">
        <input
          aria-label="Search Code Map"
          placeholder="Search components, paths, or descriptions..."
          value={searchTerm}
          onChange={(e) => setSearchTerm(e.target.value)}
          className="min-w-56 flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
        />
        <select
          aria-label="Filter Code Map type"
          value={typeFilter}
          onChange={(e) => setTypeFilter(e.target.value)}
          className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
        >
          <option value="">All node types</option>
          <option value="repository">repository</option>
          <option value="directory">directory</option>
          <option value="file">file</option>
          <option value="api_endpoint">api_endpoint</option>
          <option value="db_model">db_model</option>
          <option value="db_migration">db_migration</option>
          <option value="worker">worker</option>
          <option value="frontend_component">frontend_component</option>
          <option value="test_suite">test_suite</option>
          <option value="service">service</option>
        </select>
      </div>

      {codeMapQuery.data?.limitations.map((lim) => (
        <p key={lim} className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-600">
          Note: {lim}
        </p>
      ))}

      <div className="grid gap-3 md:grid-cols-2">
        {components.map((c) => {
          const selected = selectedCompId === c.id;
          return (
            <div
              key={c.id}
              onClick={() => setSelectedCompId(selected ? "" : c.id)}
              className={`cursor-pointer rounded-xl border p-4 transition ${
                selected ? "border-slate-900 bg-slate-50" : "border-slate-200 bg-white hover:bg-slate-50"
              }`}
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="text-sm font-semibold text-slate-900">{c.name}</div>
                <div className="flex items-center gap-1">
                  {c.verification_status && <StatusBadge value={c.verification_status} />}
                  <StatusBadge value={c.component_type} />
                </div>
              </div>
              <div className="mt-1 font-mono text-xs text-slate-600">{c.repo_path || "(no path)"}</div>
              {c.description && <p className="mt-1 text-xs text-slate-500">{c.description}</p>}
              {c.owner_user_id && (
                <div className="mt-1 text-[11px] text-slate-500">
                  Owner: {membersById.get(c.owner_user_id)?.display_name ?? c.owner_user_id}
                </div>
              )}
              {selected && (
                <div className="mt-2 space-y-1 border-t border-slate-200 pt-2 text-[11px] text-slate-600">
                  {c.last_synced_at && (
                    <div>Last updated: {new Date(c.last_synced_at).toLocaleString()}</div>
                  )}
                  {(c.metadata?.static_imports?.length ?? 0) > 0 && (
                    <div>
                      Static imports: <span className="font-mono">{c.metadata?.static_imports?.join(", ")}</span>
                    </div>
                  )}
                  <div>
                    Docs / Decision coverage:{" "}
                    {c.metadata?.has_doc_or_decision_link ? "Linked" : "No linked docs/decisions yet"}
                  </div>
                </div>
              )}
            </div>
          );
        })}
      </div>

      {relationships.length > 0 && (
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
            Component Relationships ({relationships.length})
          </h3>
          <ul className="mt-2 space-y-1 text-xs text-slate-700">
            {relationships.map((r) => (
              <li key={r.id} className="flex flex-wrap items-center gap-1.5">
                <strong>{compById.get(r.source_component_id)?.name ?? r.source_component_id}</strong>{" "}
                &mdash;[{r.relationship_type}]&rarr;{" "}
                <strong>{compById.get(r.target_component_id)?.name ?? r.target_component_id}</strong>
                {r.verification_status && <StatusBadge value={r.verification_status} />}
                {r.evidence_detail && <span className="text-[11px] text-slate-500">({r.evidence_detail})</span>}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
