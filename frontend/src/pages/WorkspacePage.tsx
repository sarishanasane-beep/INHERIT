import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BookOpen,
  CheckSquare,
  FileText,
  GitBranch,
  GitCommit,
  HelpCircle,
  Layers,
  LogOut,
  MessageSquare,
  RefreshCw,
  ShieldAlert,
  UserCheck,
  Users,
} from "lucide-react";
import { useAuth } from "../features/auth/AuthContext";
import { AssistantPanel } from "../features/workspace/AssistantPanel";
import { DocumentsPanel } from "../features/workspace/DocumentsPanel";
import { GithubIntelligencePanel } from "../features/workspace/GithubIntelligencePanel";
import {
  CodeMapPanel,
  DecisionsPanel,
  QuestionsPanel,
} from "../features/workspace/GovernanceCodeMapPanels";
import {
  HandoversPanel,
  OnboardingPanel,
} from "../features/workspace/HandoversOnboardingPanels";
import { KnowledgePanel } from "../features/workspace/KnowledgePanel";
import { OverviewPanel, TeamMembersPanel } from "../features/workspace/OverviewTeamPanel";
import { TasksPanel } from "../features/workspace/TasksPanel";
import { apiRequest } from "../lib/api";
import type { NotificationItem, Organization, Project } from "../types/api";

type TabId =
  | "overview"
  | "team"
  | "tasks"
  | "documents"
  | "knowledge"
  | "assistant"
  | "github"
  | "decisions"
  | "questions"
  | "code-map"
  | "handovers"
  | "onboarding";

const TABS: { id: TabId; label: string; icon: typeof Layers }[] = [
  { id: "overview", label: "Overview", icon: Layers },
  { id: "team", label: "Team & Cards", icon: Users },
  { id: "tasks", label: "Tasks", icon: CheckSquare },
  { id: "documents", label: "Documents", icon: FileText },
  { id: "knowledge", label: "Knowledge", icon: BookOpen },
  { id: "assistant", label: "AI Assistant", icon: MessageSquare },
  { id: "github", label: "GitHub & Changes", icon: GitCommit },
  { id: "decisions", label: "Decisions", icon: ShieldAlert },
  { id: "questions", label: "Open Questions", icon: HelpCircle },
  { id: "code-map", label: "Code Map", icon: GitBranch },
  { id: "handovers", label: "Handovers", icon: RefreshCw },
  { id: "onboarding", label: "Onboarding", icon: UserCheck },
];

export function WorkspacePage() {
  const { token, user, logout } = useAuth();
  const qc = useQueryClient();

  const [selectedOrgId, setSelectedOrgId] = useState<string>("");
  const [selectedProjectId, setSelectedProjectId] = useState<string>("");
  const [activeTab, setActiveTab] = useState<TabId>("overview");

  const [orgName, setOrgName] = useState("");
  const [orgSlug, setOrgSlug] = useState("");
  const [projName, setProjName] = useState("");
  const [projSlug, setProjSlug] = useState("");
  const [projDesc, setProjDesc] = useState("");
  const [prefillHandoverUserId, setPrefillHandoverUserId] = useState<string>("");
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionNotice, setActionNotice] = useState<string | null>(null);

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

  const activeProject =
    projectsQuery.data?.find((p) => p.id === selectedProjectId) ?? projectsQuery.data?.[0];
  const activeProjectId = activeProject?.id || "";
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

  const createOrgMut = useMutation({
    mutationFn: () =>
      apiRequest<Organization>("/organizations", {
        method: "POST",
        token,
        body: JSON.stringify({ name: orgName.trim(), slug: orgSlug.trim() }),
      }),
    onSuccess: (org) => {
      setActionError(null);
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
          name: projName.trim(),
          slug: projSlug.trim(),
          description: projDesc,
        }),
      }),
    onSuccess: (proj) => {
      setActionError(null);
      setProjName("");
      setProjSlug("");
      setProjDesc("");
      setSelectedProjectId(proj.id);
      qc.invalidateQueries({ queryKey: ["projects", activeOrgId] });
    },
    onError: (err) => setActionError(err.message),
  });

  const markNotifReadMut = useMutation({
    mutationFn: (id: string) =>
      apiRequest(`/notifications/${id}/read`, { method: "POST", token }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["notifications"] }),
  });

  const isIncomingOnly = activeProject?.role === "incoming_member";

  return (
    <div className="flex min-h-screen flex-col bg-slate-50 md:flex-row">
      <aside className="w-full border-b border-slate-200 bg-white p-4 md:w-72 md:border-b-0 md:border-r">
        <div className="mb-5 flex items-center justify-between">
          <div>
            <h1 className="text-lg font-semibold tracking-tight text-slate-900">INHERIT</h1>
            <p className="text-xs text-slate-500">
              {user?.display_name} ({user?.email})
            </p>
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
                {p.name} ({p.role ?? "member"})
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
                onClick={() => {
                  setActionError(null);
                  setActionNotice(null);
                  setActiveTab(tab.id);
                }}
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
              {notificationsQuery.data!.slice(0, 4).map((n) => (
                <li
                  key={n.id}
                  className={`rounded p-2 ${n.is_read ? "bg-slate-50" : "bg-sky-50 font-medium"}`}
                >
                  <div>{n.message}</div>
                  {!n.is_read && (
                    <button
                      type="button"
                      onClick={() => markNotifReadMut.mutate(n.id)}
                      className="mt-1 text-[10px] text-slate-500 underline"
                    >
                      Mark read
                    </button>
                  )}
                </li>
              ))}
            </ul>
          </div>
        )}
      </aside>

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

        {(orgsQuery.isError || projectsQuery.isError) && (
          <div
            role="alert"
            className="mb-4 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-sm text-rose-800"
          >
            {(orgsQuery.error ?? projectsQuery.error) instanceof Error
              ? (orgsQuery.error ?? projectsQuery.error)?.message
              : "Failed to load workspace metadata."}
          </div>
        )}

        {actionNotice && (
          <div
            role="status"
            className="mb-4 flex items-center justify-between rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-sm text-emerald-900"
          >
            <span>{actionNotice}</span>
            <button
              type="button"
              onClick={() => setActionNotice(null)}
              className="text-xs font-medium underline"
            >
              Dismiss
            </button>
          </div>
        )}

        {!orgsQuery.isLoading && !orgsQuery.isError && !activeOrgId && (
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
                disabled={!orgName.trim() || !orgSlug.trim() || createOrgMut.isPending}
                className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
              >
                Create Organization
              </button>
            </div>
          </section>
        )}

        {activeOrgId && !projectsQuery.isLoading && !projectsQuery.isError && !activeProjectId && (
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
                rows={3}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
              <button
                type="button"
                onClick={() => createProjectMut.mutate()}
                disabled={!projName.trim() || !projSlug.trim() || createProjectMut.isPending}
                className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
              >
                Create Project
              </button>
            </div>
          </section>
        )}

        {baseProjectPath && (
          <div className="space-y-6">
            {isIncomingOnly && activeTab !== "onboarding" && (
              <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-2.5 text-xs text-amber-900">
                Your role is scoped as <strong>incoming_member</strong>. Full workspace tabs may return 403 until granted broader membership; use the{" "}
                <button
                  type="button"
                  onClick={() => setActiveTab("onboarding")}
                  className="font-semibold underline"
                >
                  Onboarding
                </button>{" "}
                tab for grant-scoped handover review.
              </div>
            )}

            {activeTab === "overview" && (
              <OverviewPanel
                token={token}
                activeOrgId={activeOrgId}
                activeProjectId={activeProjectId}
                baseProjectPath={baseProjectPath}
                project={activeProject}
                overview={overviewQuery.data}
                onError={setActionError}
                onNotice={setActionNotice}
              />
            )}
            {activeTab === "team" && (
              <TeamMembersPanel
                token={token}
                activeOrgId={activeOrgId}
                baseProjectPath={baseProjectPath}
                onError={setActionError}
                onNotice={setActionNotice}
                onInitiateHandover={(uid) => {
                  setPrefillHandoverUserId(uid);
                  setActiveTab("handovers");
                }}
              />
            )}
            {activeTab === "tasks" && (
              <TasksPanel
                token={token}
                baseProjectPath={baseProjectPath}
                onError={setActionError}
                onNotice={setActionNotice}
              />
            )}
            {activeTab === "documents" && (
              <DocumentsPanel
                token={token}
                baseProjectPath={baseProjectPath}
                onError={setActionError}
                onNotice={setActionNotice}
              />
            )}
            {activeTab === "knowledge" && (
              <KnowledgePanel
                token={token}
                baseProjectPath={baseProjectPath}
                onError={setActionError}
                onNotice={setActionNotice}
              />
            )}
            {activeTab === "assistant" && (
              <AssistantPanel
                token={token}
                baseProjectPath={baseProjectPath}
                onError={setActionError}
                onNotice={setActionNotice}
                onNavigateTab={(tab) => setActiveTab(tab)}
              />
            )}
            {activeTab === "decisions" && (
              <DecisionsPanel
                token={token}
                baseProjectPath={baseProjectPath}
                onError={setActionError}
                onNotice={setActionNotice}
              />
            )}
            {activeTab === "questions" && (
              <QuestionsPanel
                token={token}
                baseProjectPath={baseProjectPath}
                onError={setActionError}
                onNotice={setActionNotice}
              />
            )}
            {activeTab === "github" && (
              <GithubIntelligencePanel
                token={token}
                baseProjectPath={baseProjectPath}
                onError={setActionError}
                onNotice={setActionNotice}
              />
            )}
            {activeTab === "code-map" && (
              <CodeMapPanel
                token={token}
                baseProjectPath={baseProjectPath}
                onError={setActionError}
                onNotice={setActionNotice}
              />
            )}
            {activeTab === "handovers" && (
              <HandoversPanel
                token={token}
                currentUserId={user?.id ?? ""}
                baseProjectPath={baseProjectPath}
                initialDepartingUserId={prefillHandoverUserId}
                onError={setActionError}
                onNotice={setActionNotice}
              />
            )}
            {activeTab === "onboarding" && (
              <OnboardingPanel
                token={token}
                currentUserId={user?.id ?? ""}
                baseProjectPath={baseProjectPath}
                viewerRole={activeProject?.role ?? "member"}
                onError={setActionError}
                onNotice={setActionNotice}
              />
            )}
          </div>
        )}
      </main>
    </div>
  );
}
