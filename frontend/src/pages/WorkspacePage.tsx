import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BookOpen,
  CheckSquare,
  FileText,
  GitBranch,
  HelpCircle,
  Layers,
  LogOut,
  MessageSquare,
  RefreshCw,
  Send,
  ShieldAlert,
} from "lucide-react";
import { StatusBadge } from "../components/StatusBadge";
import { useAuth } from "../features/auth/AuthContext";
import { apiRequest, ApiClientError } from "../lib/api";
import type {
  DecisionItem,
  HandoverSummary,
  KnowledgeFactItem,
  NotificationItem,
  OpenQuestionItem,
  Organization,
  Project,
  SourceItem,
  TaskItem,
} from "../types/api";

type TabId =
  | "overview"
  | "tasks"
  | "documents"
  | "knowledge"
  | "assistant"
  | "decisions"
  | "questions"
  | "code-map"
  | "handovers";

const TABS: { id: TabId; label: string; icon: typeof Layers }[] = [
  { id: "overview", label: "Overview", icon: Layers },
  { id: "tasks", label: "Tasks", icon: CheckSquare },
  { id: "documents", label: "Documents", icon: FileText },
  { id: "knowledge", label: "Knowledge", icon: BookOpen },
  { id: "assistant", label: "AI Assistant", icon: MessageSquare },
  { id: "decisions", label: "Decisions", icon: ShieldAlert },
  { id: "questions", label: "Open Questions", icon: HelpCircle },
  { id: "code-map", label: "Code Map", icon: GitBranch },
  { id: "handovers", label: "Handovers", icon: RefreshCw },
];

export function WorkspacePage() {
  const { token, user, logout } = useAuth();
  const qc = useQueryClient();

  const [selectedOrgId, setSelectedOrgId] = useState<string>("");
  const [selectedProjectId, setSelectedProjectId] = useState<string>("");
  const [activeTab, setActiveTab] = useState<TabId>("overview");

  // Creation forms
  const [orgName, setOrgName] = useState("");
  const [orgSlug, setOrgSlug] = useState("");
  const [projName, setProjName] = useState("");
  const [projSlug, setProjSlug] = useState("");
  const [projDesc, setProjDesc] = useState("");
  const [taskTitle, setTaskTitle] = useState("");
  const [questionText, setQuestionText] = useState("");
  const [assistantQuestion, setAssistantQuestion] = useState("");
  const [assistantReply, setAssistantReply] = useState<{
    answer: string;
    uncertainty_note: string;
    citations: Array<{ record_id: string; record_type: string; title: string }>;
  } | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const orgsQuery = useQuery({
    queryKey: ["orgs"],
    queryFn: () => apiRequest<Organization[]>("/organizations", { token }),
  });

  const activeOrgId = selectedOrgId || orgsQuery.data?.[0]?.id || "";

  const projectsQuery = useQuery({
    queryKey: ["projects", activeOrgId],
    enabled: Boolean(activeOrgId),
    queryFn: () =>
      apiRequest<Project[]>(`/organizations/${activeOrgId}/projects`, { token }),
  });

  const activeProjectId = selectedProjectId || projectsQuery.data?.[0]?.id || "";
  const baseProjectPath =
    activeOrgId && activeProjectId
      ? `/organizations/${activeOrgId}/projects/${activeProjectId}`
      : "";

  const notificationsQuery = useQuery({
    queryKey: ["notifications"],
    queryFn: () => apiRequest<NotificationItem[]>("/notifications", { token }),
  });

  const overviewQuery = useQuery({
    queryKey: ["overview", baseProjectPath],
    enabled: Boolean(baseProjectPath),
    queryFn: () =>
      apiRequest<{
        project: { name: string; description: string; tech_stack: string; your_role: string };
        counts: Record<string, number>;
      }>(`${baseProjectPath}/overview`, { token }),
  });

  const tasksQuery = useQuery({
    queryKey: ["tasks", baseProjectPath],
    enabled: Boolean(baseProjectPath) && activeTab === "tasks",
    queryFn: () => apiRequest<TaskItem[]>(`${baseProjectPath}/tasks`, { token }),
  });

  const sourcesQuery = useQuery({
    queryKey: ["sources", baseProjectPath],
    enabled:
      Boolean(baseProjectPath) &&
      (activeTab === "knowledge" || activeTab === "documents"),
    queryFn: () =>
      apiRequest<SourceItem[]>(`${baseProjectPath}/knowledge/sources`, { token }),
  });

  const factsQuery = useQuery({
    queryKey: ["facts", baseProjectPath],
    enabled: Boolean(baseProjectPath) && activeTab === "knowledge",
    queryFn: () =>
      apiRequest<KnowledgeFactItem[]>(`${baseProjectPath}/knowledge/facts`, { token }),
  });

  const decisionsQuery = useQuery({
    queryKey: ["decisions", baseProjectPath],
    enabled: Boolean(baseProjectPath) && activeTab === "decisions",
    queryFn: () =>
      apiRequest<DecisionItem[]>(`${baseProjectPath}/decisions`, { token }),
  });

  const questionsQuery = useQuery({
    queryKey: ["questions", baseProjectPath],
    enabled: Boolean(baseProjectPath) && activeTab === "questions",
    queryFn: () =>
      apiRequest<OpenQuestionItem[]>(`${baseProjectPath}/questions`, { token }),
  });

  const codeMapQuery = useQuery({
    queryKey: ["codemap", baseProjectPath],
    enabled: Boolean(baseProjectPath) && activeTab === "code-map",
    queryFn: () =>
      apiRequest<{
        components: Array<{ id: string; name: string; component_type: string; repo_path: string }>;
        limitations: string[];
      }>(`${baseProjectPath}/code-map`, { token }),
  });

  const handoversQuery = useQuery({
    queryKey: ["handovers", baseProjectPath],
    enabled: Boolean(baseProjectPath) && activeTab === "handovers",
    queryFn: () =>
      apiRequest<HandoverSummary[]>(`${baseProjectPath}/handovers`, { token }),
  });

  const createOrgMut = useMutation({
    mutationFn: () =>
      apiRequest<Organization>("/organizations", {
        method: "POST",
        token,
        body: JSON.stringify({ name: orgName, slug: orgSlug }),
      }),
    onSuccess: (org) => {
      setOrgName("");
      setOrgSlug("");
      setSelectedOrgId(org.id);
      qc.invalidateQueries({ queryKey: ["orgs"] });
    },
    onError: (err) => setActionError(err.message),
  });

  const createProjectMut = useMutation({
    mutationFn: () =>
      apiRequest<Project>(`/organizations/${activeOrgId}/projects`, {
        method: "POST",
        token,
        body: JSON.stringify({
          name: projName,
          slug: projSlug,
          description: projDesc,
        }),
      }),
    onSuccess: (proj) => {
      setProjName("");
      setProjSlug("");
      setProjDesc("");
      setSelectedProjectId(proj.id);
      qc.invalidateQueries({ queryKey: ["projects", activeOrgId] });
    },
    onError: (err) => setActionError(err.message),
  });

  const createTaskMut = useMutation({
    mutationFn: () =>
      apiRequest(`${baseProjectPath}/tasks`, {
        method: "POST",
        token,
        body: JSON.stringify({ title: taskTitle }),
      }),
    onSuccess: () => {
      setTaskTitle("");
      qc.invalidateQueries({ queryKey: ["tasks", baseProjectPath] });
      qc.invalidateQueries({ queryKey: ["overview", baseProjectPath] });
    },
    onError: (err) => setActionError(err.message),
  });

  const createQuestionMut = useMutation({
    mutationFn: () =>
      apiRequest(`${baseProjectPath}/questions`, {
        method: "POST",
        token,
        body: JSON.stringify({ question: questionText }),
      }),
    onSuccess: () => {
      setQuestionText("");
      qc.invalidateQueries({ queryKey: ["questions", baseProjectPath] });
      qc.invalidateQueries({ queryKey: ["overview", baseProjectPath] });
    },
    onError: (err) => setActionError(err.message),
  });

  const extractMut = useMutation({
    mutationFn: (sourceId: string) =>
      apiRequest(`${baseProjectPath}/knowledge/extract`, {
        method: "POST",
        token,
        body: JSON.stringify({ source_id: sourceId }),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["facts", baseProjectPath] });
    },
    onError: (err) => setActionError(err.message),
  });

  const askAssistantMut = useMutation({
    mutationFn: () =>
      apiRequest<{
        answer: string;
        uncertainty_note: string;
        citations: Array<{ record_id: string; record_type: string; title: string }>;
      }>(`${baseProjectPath}/assistant/ask`, {
        method: "POST",
        token,
        body: JSON.stringify({ question: assistantQuestion }),
      }),
    onSuccess: (data) => {
      setAssistantQuestion("");
      setAssistantReply(data);
    },
    onError: (err) => setActionError(err.message),
  });

  async function handleFileUpload(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setActionError(null);
    const input = e.currentTarget.elements.namedItem("docFile") as HTMLInputElement;
    const file = input?.files?.[0];
    if (!file || !baseProjectPath) return;

    const form = new FormData();
    form.append("file", file);
    form.append("title", file.name);
    try {
      await apiRequest(`${baseProjectPath}/documents`, {
        method: "POST",
        token,
        body: form,
      });
      input.value = "";
      qc.invalidateQueries({ queryKey: ["sources", baseProjectPath] });
      qc.invalidateQueries({ queryKey: ["overview", baseProjectPath] });
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Upload failed.");
    }
  }

  return (
    <div className="flex min-h-screen flex-col bg-slate-50 md:flex-row">
      {/* Sidebar */}
      <aside className="w-full border-b border-slate-200 bg-white p-4 md:w-72 md:border-b-0 md:border-r">
        <div className="mb-6 flex items-center justify-between">
          <div>
            <h1 className="text-lg font-semibold tracking-tight text-slate-900">
              INHERIT
            </h1>
            <p className="text-xs text-slate-500">{user?.email}</p>
          </div>
          <button
            type="button"
            onClick={logout}
            title="Sign out"
            className="rounded-md p-2 text-slate-500 hover:bg-slate-100 hover:text-slate-900"
          >
            <LogOut className="h-4 w-4" />
          </button>
        </div>

        {/* Organization selector */}
        <div className="mb-4">
          <label className="mb-1 block text-xs font-medium text-slate-500">
            Organization
          </label>
          <select
            aria-label="Organization"
            value={activeOrgId}
            onChange={(e) => {
              setSelectedOrgId(e.target.value);
              setSelectedProjectId("");
            }}
            className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
          >
            {(orgsQuery.data ?? []).length === 0 && (
              <option value="">No organizations yet</option>
            )}
            {(orgsQuery.data ?? []).map((o) => (
              <option key={o.id} value={o.id}>
                {o.name} ({o.role})
              </option>
            ))}
          </select>
        </div>

        {/* Project selector */}
        <div className="mb-6">
          <label className="mb-1 block text-xs font-medium text-slate-500">
            Project
          </label>
          <select
            aria-label="Project"
            value={activeProjectId}
            onChange={(e) => setSelectedProjectId(e.target.value)}
            className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
          >
            {(projectsQuery.data ?? []).length === 0 && (
              <option value="">No projects yet</option>
            )}
            {(projectsQuery.data ?? []).map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </div>

        <nav className="space-y-1" aria-label="Project sections">
          {TABS.map((tab) => {
            const Icon = tab.icon;
            const active = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => setActiveTab(tab.id)}
                className={`flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-sm transition ${
                  active
                    ? "bg-slate-900 font-medium text-white"
                    : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
                }`}
              >
                <Icon className="h-4 w-4" />
                {tab.label}
              </button>
            );
          })}
        </nav>

        {(notificationsQuery.data ?? []).length > 0 && (
          <div className="mt-6 border-t border-slate-200 pt-4">
            <h2 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
              Notifications
            </h2>
            <ul className="space-y-2 text-xs text-slate-600">
              {notificationsQuery.data!.slice(0, 3).map((n) => (
                <li key={n.id} className="rounded bg-slate-50 p-2">
                  {n.message}
                </li>
              ))}
            </ul>
          </div>
        )}
      </aside>

      {/* Main Content */}
      <main className="flex-1 p-6 md:p-8">
        {actionError && (
          <div
            role="alert"
            className="mb-4 flex items-center justify-between rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-sm text-rose-800"
          >
            <span>{actionError}</span>
            <button
              type="button"
              onClick={() => setActionError(null)}
              className="text-xs font-medium underline"
            >
              Dismiss
            </button>
          </div>
        )}

        {!activeOrgId && (
          <section className="max-w-lg rounded-xl border border-slate-200 bg-white p-6">
            <h2 className="text-base font-semibold text-slate-900">
              Create your first Organization
            </h2>
            <p className="mt-1 text-sm text-slate-600">
              Every project in INHERIT belongs to an isolated organization tenant.
            </p>
            <div className="mt-4 space-y-3">
              <input
                placeholder="Organization name (e.g., Acme Robotics)"
                value={orgName}
                onChange={(e) => setOrgName(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
              <input
                placeholder="Slug (e.g., acme-robotics)"
                value={orgSlug}
                onChange={(e) => setOrgSlug(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
              <button
                type="button"
                onClick={() => createOrgMut.mutate()}
                disabled={!orgName || !orgSlug || createOrgMut.isPending}
                className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
              >
                Create Organization
              </button>
            </div>
          </section>
        )}

        {activeOrgId && !activeProjectId && (
          <section className="max-w-lg rounded-xl border border-slate-200 bg-white p-6">
            <h2 className="text-base font-semibold text-slate-900">
              Create a Project Workspace
            </h2>
            <p className="mt-1 text-sm text-slate-600">
              Projects are the central knowledge continuity boundary.
            </p>
            <div className="mt-4 space-y-3">
              <input
                placeholder="Project name"
                value={projName}
                onChange={(e) => setProjName(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
              <input
                placeholder="Slug (lowercase-hyphen)"
                value={projSlug}
                onChange={(e) => setProjSlug(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
              <textarea
                placeholder="Short description"
                value={projDesc}
                onChange={(e) => setProjDesc(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
              <button
                type="button"
                onClick={() => createProjectMut.mutate()}
                disabled={!projName || !projSlug || createProjectMut.isPending}
                className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
              >
                Create Project
              </button>
            </div>
          </section>
        )}

        {activeOrgId && activeProjectId && (
          <div className="space-y-6">
            {activeTab === "overview" && (
              <section className="space-y-4">
                {overviewQuery.isLoading && (
                  <p className="text-sm text-slate-500">Loading project overview...</p>
                )}
                {overviewQuery.error instanceof ApiClientError && (
                  <div className="rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
                    {overviewQuery.error.message}
                  </div>
                )}
                {overviewQuery.data && (
                  <>
                    <div className="rounded-xl border border-slate-200 bg-white p-6">
                      <div className="flex items-start justify-between gap-4">
                        <div>
                          <h2 className="text-xl font-semibold text-slate-900">
                            {overviewQuery.data.project.name}
                          </h2>
                          <p className="mt-1 text-sm text-slate-600">
                            {overviewQuery.data.project.description ||
                              "No project description recorded yet."}
                          </p>
                        </div>
                        <StatusBadge value={overviewQuery.data.project.your_role} />
                      </div>
                    </div>

                    <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
                      {Object.entries(overviewQuery.data.counts).map(([k, v]) => (
                        <div
                          key={k}
                          className="rounded-xl border border-slate-200 bg-white p-4"
                        >
                          <div className="text-xs font-medium uppercase tracking-wide text-slate-500">
                            {k.replaceAll("_", " ")}
                          </div>
                          <div className="mt-1 text-2xl font-semibold text-slate-900">
                            {v}
                          </div>
                        </div>
                      ))}
                    </div>
                  </>
                )}
              </section>
            )}

            {activeTab === "tasks" && (
              <section className="space-y-4">
                <div className="flex gap-2">
                  <input
                    placeholder="New task title..."
                    value={taskTitle}
                    onChange={(e) => setTaskTitle(e.target.value)}
                    className="flex-1 rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                  />
                  <button
                    type="button"
                    onClick={() => createTaskMut.mutate()}
                    disabled={!taskTitle || createTaskMut.isPending}
                    className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
                  >
                    Add Task
                  </button>
                </div>
                {(tasksQuery.data ?? []).length === 0 ? (
                  <div className="rounded-xl border border-dashed border-slate-300 bg-white p-8 text-center text-sm text-slate-500">
                    No tasks recorded yet. Tasks track operational status separately from handover dispositions.
                  </div>
                ) : (
                  <ul className="space-y-2">
                    {tasksQuery.data!.map((t) => (
                      <li
                        key={t.id}
                        className="flex items-center justify-between rounded-xl border border-slate-200 bg-white px-4 py-3"
                      >
                        <div>
                          <div className="text-sm font-medium text-slate-900">{t.title}</div>
                          <div className="text-xs text-slate-500">Priority: {t.priority}</div>
                        </div>
                        <StatusBadge value={t.status} kind="task" />
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            )}

            {activeTab === "documents" && (
              <section className="space-y-4">
                <form
                  onSubmit={handleFileUpload}
                  className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 bg-white p-4"
                >
                  <input
                    name="docFile"
                    type="file"
                    accept=".txt,.md,.json,.csv,.yaml,.yml,.pdf"
                    className="text-sm text-slate-600"
                  />
                  <button
                    type="submit"
                    className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white"
                  >
                    Upload Permitted Document
                  </button>
                </form>
                <div className="space-y-2">
                  {(sourcesQuery.data ?? []).map((s) => (
                    <div
                      key={s.id}
                      className="rounded-xl border border-slate-200 bg-white p-4"
                    >
                      <div className="flex items-center justify-between">
                        <span className="text-sm font-medium text-slate-900">{s.title}</span>
                        <StatusBadge value={s.processing_status} />
                      </div>
                      <p className="mt-1 line-clamp-2 text-xs text-slate-600">{s.content}</p>
                    </div>
                  ))}
                </div>
              </section>
            )}

            {activeTab === "knowledge" && (
              <section className="space-y-6">
                <div className="rounded-xl border border-slate-200 bg-white p-4">
                  <h3 className="text-sm font-semibold text-slate-900">
                    Sources Available for Extraction
                  </h3>
                  <div className="mt-3 space-y-2">
                    {(sourcesQuery.data ?? []).map((s) => (
                      <div
                        key={s.id}
                        className="flex items-center justify-between rounded-lg border border-slate-100 bg-slate-50 px-3 py-2"
                      >
                        <div className="text-xs">
                          <span className="font-medium text-slate-800">{s.title}</span>{" "}
                          <span className="text-slate-500">({s.source_type})</span>
                        </div>
                        <button
                          type="button"
                          onClick={() => extractMut.mutate(s.id)}
                          className="rounded border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100"
                        >
                          Extract &amp; Validate
                        </button>
                      </div>
                    ))}
                  </div>
                </div>

                <div className="space-y-3">
                  <h3 className="text-sm font-semibold text-slate-900">
                    Knowledge Records (Origin &amp; Validation Separated)
                  </h3>
                  {(factsQuery.data ?? []).length === 0 ? (
                    <p className="text-sm text-slate-500">
                      No extracted knowledge records yet.
                    </p>
                  ) : (
                    factsQuery.data!.map((f) => (
                      <div
                        key={f.id}
                        className="rounded-xl border border-slate-200 bg-white p-4"
                      >
                        <div className="flex flex-wrap items-center gap-2">
                          <StatusBadge value={f.validation_status} kind="validation" />
                          <StatusBadge value={f.origin} kind="origin" />
                          <span className="text-xs text-slate-500">
                            semantic_assessed={String(f.semantic_support_assessed)}
                          </span>
                        </div>
                        <p className="mt-2 text-sm text-slate-900">{f.claim_text}</p>
                        {f.supporting_text && (
                          <blockquote className="mt-2 border-l-2 border-slate-300 pl-3 text-xs italic text-slate-600">
                            “{f.supporting_text}”
                          </blockquote>
                        )}
                      </div>
                    ))
                  )}
                </div>
              </section>
            )}

            {activeTab === "assistant" && (
              <section className="space-y-4">
                <div className="rounded-xl border border-slate-200 bg-white p-5">
                  <h3 className="text-sm font-semibold text-slate-900">
                    Project AI Assistant (Private by Default)
                  </h3>
                  <p className="mt-1 text-xs text-slate-500">
                    Answers are grounded strictly in permitted project records and stored in your private assistant history unless explicitly shared.
                  </p>
                  <div className="mt-3 flex gap-2">
                    <input
                      placeholder="Ask a question about architecture, tasks, or decisions..."
                      value={assistantQuestion}
                      onChange={(e) => setAssistantQuestion(e.target.value)}
                      className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm"
                    />
                    <button
                      type="button"
                      onClick={() => askAssistantMut.mutate()}
                      disabled={!assistantQuestion || askAssistantMut.isPending}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
                    >
                      <Send className="h-4 w-4" />
                      Ask
                    </button>
                  </div>
                </div>

                {assistantReply && (
                  <div className="rounded-xl border border-slate-200 bg-white p-5 space-y-3">
                    <p className="whitespace-pre-wrap text-sm text-slate-900">
                      {assistantReply.answer}
                    </p>
                    <p className="rounded bg-amber-50 px-3 py-2 text-xs text-amber-900">
                      {assistantReply.uncertainty_note}
                    </p>
                    {assistantReply.citations.length > 0 && (
                      <div>
                        <h4 className="text-xs font-semibold text-slate-500">Citations</h4>
                        <ul className="mt-1 space-y-1 text-xs text-slate-600">
                          {assistantReply.citations.map((c) => (
                            <li key={c.record_id}>
                              [{c.record_type}] {c.title}
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}
                  </div>
                )}
              </section>
            )}

            {activeTab === "decisions" && (
              <section className="space-y-3">
                {(decisionsQuery.data ?? []).length === 0 ? (
                  <p className="text-sm text-slate-500">No technical decisions logged yet.</p>
                ) : (
                  decisionsQuery.data!.map((d) => (
                    <div key={d.id} className="rounded-xl border border-slate-200 bg-white p-4">
                      <div className="flex items-center justify-between">
                        <h3 className="text-sm font-semibold text-slate-900">{d.title}</h3>
                        <StatusBadge value={d.status} />
                      </div>
                      <p className="mt-1 text-xs text-slate-600">{d.chosen_solution}</p>
                      <p className="mt-1 text-xs text-slate-500">Rationale: {d.rationale}</p>
                    </div>
                  ))
                )}
              </section>
            )}

            {activeTab === "questions" && (
              <section className="space-y-4">
                <div className="flex gap-2">
                  <input
                    placeholder="Record an unresolved project question..."
                    value={questionText}
                    onChange={(e) => setQuestionText(e.target.value)}
                    className="flex-1 rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                  />
                  <button
                    type="button"
                    onClick={() => createQuestionMut.mutate()}
                    disabled={!questionText || createQuestionMut.isPending}
                    className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
                  >
                    Add Question
                  </button>
                </div>
                {(questionsQuery.data ?? []).map((q) => (
                  <div
                    key={q.id}
                    className="flex items-center justify-between rounded-xl border border-slate-200 bg-white px-4 py-3"
                  >
                    <span className="text-sm text-slate-900">{q.question}</span>
                    <StatusBadge value={q.status} />
                  </div>
                ))}
              </section>
            )}

            {activeTab === "code-map" && (
              <section className="space-y-3">
                {codeMapQuery.data?.limitations.map((lim, idx) => (
                  <div
                    key={idx}
                    className="rounded-lg border border-slate-200 bg-slate-100 px-3 py-2 text-xs text-slate-700"
                  >
                    {lim}
                  </div>
                ))}
                {(codeMapQuery.data?.components ?? []).map((c) => (
                  <div key={c.id} className="rounded-xl border border-slate-200 bg-white p-4">
                    <div className="text-sm font-medium text-slate-900">{c.name}</div>
                    <div className="text-xs text-slate-500">
                      {c.component_type} — {c.repo_path || "unmapped path"}
                    </div>
                  </div>
                ))}
              </section>
            )}

            {activeTab === "handovers" && (
              <section className="space-y-3">
                {(handoversQuery.data ?? []).length === 0 ? (
                  <div className="rounded-xl border border-dashed border-slate-300 bg-white p-8 text-center text-sm text-slate-500">
                    No handovers created yet. Handovers preserve immutable approved versions and task dispositions.
                  </div>
                ) : (
                  handoversQuery.data!.map((h) => (
                    <div
                      key={h.id}
                      className="flex items-center justify-between rounded-xl border border-slate-200 bg-white p-4"
                    >
                      <div>
                        <div className="text-sm font-semibold text-slate-900">{h.title}</div>
                        <div className="text-xs text-slate-500">
                          Version v{h.current_version_number}
                        </div>
                      </div>
                      <StatusBadge value={h.status} />
                    </div>
                  ))
                )}
              </section>
            )}
          </div>
        )}
      </main>
    </div>
  );
}
