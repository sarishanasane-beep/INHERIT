import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  AlertTriangle,
  Bell,
  BookOpen,
  CheckSquare,
  ChevronRight,
  FileText,
  GitBranch,
  GitCommit,
  HelpCircle,
  Layers,
  LogOut,
  Menu,
  MessageSquare,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  UserCheck,
  Users,
  X,
} from "lucide-react";
import { StatusBadge } from "../components/StatusBadge";
import { ThemeToggle } from "../components/ThemeToggle";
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
import { ProjectIntelligencePanel } from "../features/workspace/ProjectIntelligencePanel";
import { RisksPanel } from "../features/workspace/RisksPanel";
import { TasksPanel } from "../features/workspace/TasksPanel";
import { apiRequest } from "../lib/api";
import type { NotificationItem, Organization, Project } from "../types/api";

export type WorkspaceTabId =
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
  | "intelligence"
  | "risks"
  | "handovers"
  | "onboarding";

type TabId = WorkspaceTabId;

const TAB_GROUPS: {
  group: string;
  items: { id: TabId; label: string; icon: typeof Layers }[];
}[] = [
  {
    group: "Workspace",
    items: [
      { id: "overview", label: "Overview", icon: Layers },
      { id: "team", label: "Team & Cards", icon: Users },
      { id: "tasks", label: "Tasks", icon: CheckSquare },
    ],
  },
  {
    group: "Knowledge & Code",
    items: [
      { id: "documents", label: "Documents", icon: FileText },
      { id: "knowledge", label: "Knowledge", icon: BookOpen },
      { id: "assistant", label: "AI Assistant", icon: MessageSquare },
      { id: "github", label: "GitHub & Changes", icon: GitCommit },
      { id: "decisions", label: "Decisions", icon: ShieldAlert },
      { id: "questions", label: "Open Questions", icon: HelpCircle },
      { id: "code-map", label: "Code Map", icon: GitBranch },
    ],
  },
  {
    group: "Continuity & Handovers",
    items: [
      { id: "intelligence", label: "Project Intelligence", icon: Activity },
      { id: "risks", label: "Risks", icon: AlertTriangle },
      { id: "handovers", label: "Handovers", icon: RefreshCw },
      { id: "onboarding", label: "Onboarding", icon: UserCheck },
    ],
  },
];

function slugifyInput(value: string): string {
  return value
    .toLowerCase()
    .trim()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 60);
}

export function WorkspacePage() {
  const { token, user, logout } = useAuth();
  const qc = useQueryClient();

  const [selectedOrgId, setSelectedOrgId] = useState<string>("");
  const [selectedProjectId, setSelectedProjectId] = useState<string>("");
  const [activeTab, setActiveTab] = useState<TabId>("overview");

  const [orgName, setOrgName] = useState("");
  const [orgSlug, setOrgSlug] = useState("");
  const [orgSlugTouched, setOrgSlugTouched] = useState(false);
  const [showCreateOrgForm, setShowCreateOrgForm] = useState(false);
  const [projName, setProjName] = useState("");
  const [projSlug, setProjSlug] = useState("");
  const [projSlugTouched, setProjSlugTouched] = useState(false);
  const [projDesc, setProjDesc] = useState("");
  const [showCreateProjectForm, setShowCreateProjectForm] = useState(false);
  const [prefillHandoverUserId, setPrefillHandoverUserId] = useState<string>("");
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionNotice, setActionNotice] = useState<string | null>(null);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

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
  const isIncomingOnly = activeProject?.role === "incoming_member";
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
    enabled: Boolean(baseProjectPath) && !isIncomingOnly,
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
      setActionNotice(`Organization "${org.name}" created.`);
      setOrgName("");
      setOrgSlug("");
      setOrgSlugTouched(false);
      setShowCreateOrgForm(false);
      setSelectedOrgId(org.id);
      setSelectedProjectId("");
      qc.invalidateQueries({ queryKey: ["orgs"] });
    },
    onError: (err) => {
      setActionNotice(null);
      setActionError(err.message);
    },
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
      setActionNotice(`Project "${proj.name}" created.`);
      setProjName("");
      setProjSlug("");
      setProjSlugTouched(false);
      setProjDesc("");
      setShowCreateProjectForm(false);
      setSelectedProjectId(proj.id);
      qc.invalidateQueries({ queryKey: ["projects", activeOrgId] });
    },
    onError: (err) => {
      setActionNotice(null);
      setActionError(err.message);
    },
  });

  const markNotifReadMut = useMutation({
    mutationFn: (id: string) =>
      apiRequest(`/notifications/${id}/read`, { method: "POST", token }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["notifications"] }),
  });

  const activeOrg = (orgsQuery.data ?? []).find((o) => o.id === activeOrgId);
  const unreadNotifCount = (notificationsQuery.data ?? []).filter((n) => !n.is_read).length;

  useEffect(() => {
    if (isIncomingOnly && activeTab === "overview") {
      setActiveTab("onboarding");
    }
  }, [isIncomingOnly, activeProjectId]);

  const activeTabMeta = TAB_GROUPS.flatMap((g) => g.items).find((t) => t.id === activeTab);

  return (
    <div className="flex min-h-screen flex-col bg-[var(--bg-app)] text-[var(--text-primary)] md:flex-row">
      {/* Mobile top bar */}
      <div className="flex items-center justify-between border-b border-[var(--border-subtle)] bg-[var(--bg-sidebar)] px-4 py-3 md:hidden">
        <div className="flex items-center gap-2.5">
          <button
            type="button"
            aria-label={mobileMenuOpen ? "Close navigation" : "Open navigation"}
            onClick={() => setMobileMenuOpen((v) => !v)}
            className="rounded-md p-1.5 text-[var(--text-secondary)] hover:bg-[var(--bg-hover)]"
          >
            {mobileMenuOpen ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
          </button>
          <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-indigo-500 text-white">
            <ShieldCheck className="h-4 w-4" />
          </div>
          <span className="text-sm font-semibold tracking-tight">INHERIT</span>
        </div>
        <div className="flex items-center gap-2">
          <ThemeToggle compact />
        </div>
      </div>

      <aside
        className={`${
          mobileMenuOpen ? "block" : "hidden"
        } w-full shrink-0 border-b border-[var(--border-subtle)] bg-[var(--bg-sidebar)] p-4 md:flex md:flex-col md:border-b-0 md:border-r ${
          sidebarCollapsed ? "md:w-[76px]" : "md:w-72"
        } transition-all duration-150`}
      >
        <div className="mb-5 flex items-center justify-between gap-2">
          <div className="flex min-w-0 items-center gap-2.5">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-indigo-500 text-white shadow-sm">
              <ShieldCheck className="h-4 w-4" />
            </div>
            {!sidebarCollapsed && (
              <div className="min-w-0">
                <h1 className="truncate text-sm font-semibold tracking-tight text-slate-900">
                  INHERIT
                </h1>
                <p className="truncate text-[11px] text-slate-500">
                  {user?.display_name} ({user?.email})
                </p>
              </div>
            )}
          </div>
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => setSidebarCollapsed((v) => !v)}
              title={sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar"}
              aria-label={sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar"}
              className="hidden rounded-md p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-900 md:inline-flex"
            >
              {sidebarCollapsed ? (
                <PanelLeftOpen className="h-4 w-4" />
              ) : (
                <PanelLeftClose className="h-4 w-4" />
              )}
            </button>
            <button
              type="button"
              onClick={logout}
              title="Sign out"
              className="rounded-md p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-900"
            >
              <LogOut className="h-4 w-4" />
            </button>
          </div>
        </div>

        <div className={`mb-4 ${sidebarCollapsed ? "md:hidden" : ""}`}>
          <div className="mb-1 flex items-center justify-between">
            <label className="block text-xs font-medium text-slate-500">
              Organization
            </label>
            <button
              type="button"
              onClick={() => setShowCreateOrgForm((v) => !v)}
              className="inline-flex items-center gap-0.5 text-[11px] font-medium text-slate-600 hover:text-slate-900"
            >
              <Plus className="h-3 w-3" />
              New Org
            </button>
          </div>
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

        <div className={`mb-6 ${sidebarCollapsed ? "md:hidden" : ""}`}>
          <div className="mb-1 flex items-center justify-between">
            <label className="block text-xs font-medium text-slate-500">
              Project
            </label>
            {activeOrgId && (
              <button
                type="button"
                onClick={() => setShowCreateProjectForm((v) => !v)}
                className="inline-flex items-center gap-0.5 text-[11px] font-medium text-slate-600 hover:text-slate-900"
              >
                <Plus className="h-3 w-3" />
                New Project
              </button>
            )}
          </div>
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

        <nav className="flex-1 space-y-4 overflow-y-auto" aria-label="Project sections">
          {TAB_GROUPS.map((grp) => (
            <div key={grp.group}>
              {!sidebarCollapsed && (
                <div className="mb-1 px-2 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                  {grp.group}
                </div>
              )}
              <div className="space-y-0.5">
                {grp.items.map((tab) => {
                  const Icon = tab.icon;
                  const active = activeTab === tab.id;
                  return (
                    <button
                      key={tab.id}
                      type="button"
                      title={tab.label}
                      onClick={() => {
                        setActionError(null);
                        setActionNotice(null);
                        setActiveTab(tab.id);
                        setMobileMenuOpen(false);
                      }}
                      className={`flex w-full items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-left text-sm transition ${
                        sidebarCollapsed ? "md:justify-center" : ""
                      } ${
                        active
                          ? "bg-indigo-50 font-medium text-indigo-700 ring-1 ring-inset ring-indigo-200 dark:bg-indigo-500/15 dark:text-indigo-300 dark:ring-indigo-500/30"
                          : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
                      }`}
                    >
                      <Icon className="h-4 w-4 shrink-0" />
                      {!sidebarCollapsed && <span className="truncate">{tab.label}</span>}
                    </button>
                  );
                })}
              </div>
            </div>
          ))}
        </nav>

        {(notificationsQuery.data ?? []).length > 0 && (
          <div className={`mt-6 border-t border-slate-200 pt-4 ${sidebarCollapsed ? "md:hidden" : ""}`}>
            <div className="mb-2 flex items-center justify-between">
              <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                Notifications
              </h2>
              {unreadNotifCount > 0 && (
                <span className="rounded-full bg-sky-100 px-2 py-0.5 text-[10px] font-semibold text-sky-800">
                  {unreadNotifCount} unread
                </span>
              )}
            </div>
            <ul className="space-y-2 text-xs text-slate-600">
              {notificationsQuery.data!.slice(0, 5).map((n) => (
                <li
                  key={n.id}
                  className={`rounded border border-slate-100 p-2 ${n.is_read ? "bg-slate-50" : "bg-sky-50 font-medium"}`}
                >
                  <div>{n.message}</div>
                  <div className="mt-1 flex items-center gap-3">
                    {n.event_type.startsWith("handover") && (
                      <button
                        type="button"
                        onClick={() => setActiveTab(isIncomingOnly ? "onboarding" : "handovers")}
                        className="text-[10px] font-semibold text-slate-700 underline"
                      >
                        Open
                      </button>
                    )}
                    {n.event_type.includes("task") && (
                      <button
                        type="button"
                        onClick={() => setActiveTab("tasks")}
                        className="text-[10px] font-semibold text-slate-700 underline"
                      >
                        View Tasks
                      </button>
                    )}
                    {!n.is_read && (
                      <button
                        type="button"
                        onClick={() => markNotifReadMut.mutate(n.id)}
                        className="text-[10px] text-slate-500 underline"
                      >
                        Mark read
                      </button>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          </div>
        )}
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-10 hidden items-center justify-between border-b border-[var(--border-subtle)] bg-[var(--bg-header)] px-6 py-3 backdrop-blur-md md:flex">
          <div className="flex min-w-0 items-center gap-2 text-xs text-[var(--text-muted)]">
            <span className="truncate font-medium text-[var(--text-secondary)]">
              {activeOrg?.name ?? "Workspace"}
            </span>
            <ChevronRight className="h-3.5 w-3.5 shrink-0 opacity-60" />
            <span className="truncate font-semibold text-[var(--text-primary)]">
              {activeTabMeta?.label ?? "Overview"}
            </span>
          </div>
          <div className="flex items-center gap-2.5">
            {unreadNotifCount > 0 && (
              <span className="inline-flex items-center gap-1 rounded-full border border-sky-200 bg-sky-50 px-2.5 py-0.5 text-[11px] font-medium text-sky-800">
                <Bell className="h-3 w-3" />
                {unreadNotifCount}
              </span>
            )}
            {activeProject?.role && <StatusBadge value={activeProject.role} />}
            <ThemeToggle />
          </div>
        </header>

        <main className="mx-auto w-full max-w-7xl flex-1 p-4 sm:p-6 md:p-8">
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

        {(orgsQuery.isLoading || (Boolean(activeOrgId) && projectsQuery.isLoading)) && (
          <div className="mb-4 space-y-3" aria-busy="true" aria-label="Loading workspace">
            <div className="h-16 animate-pulse rounded-xl border border-slate-200 bg-white" />
            <div className="h-36 animate-pulse rounded-xl border border-slate-200 bg-white" />
          </div>
        )}

        {((!orgsQuery.isLoading && !orgsQuery.isError && !activeOrgId) || showCreateOrgForm) && (
          <section className="mb-6 max-w-lg rounded-xl border border-slate-200 bg-white p-6">
            <div className="flex items-start justify-between gap-2">
              <div>
                <h2 className="text-base font-semibold text-slate-900">
                  {activeOrgId ? "Create Another Organization" : "Create your first Organization"}
                </h2>
                <p className="mt-1 text-sm text-slate-600">
                  Every project in INHERIT belongs to an isolated organization tenant.
                </p>
              </div>
              {showCreateOrgForm && (
                <button
                  type="button"
                  onClick={() => setShowCreateOrgForm(false)}
                  className="text-xs text-slate-500 hover:text-slate-900"
                >
                  Close
                </button>
              )}
            </div>
            <div className="mt-4 space-y-3">
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700">Organization Name</label>
                <input
                  placeholder="Organization name (e.g., Acme Robotics)"
                  value={orgName}
                  onChange={(e) => {
                    const v = e.target.value;
                    setOrgName(v);
                    if (!orgSlugTouched) setOrgSlug(slugifyInput(v));
                  }}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700">URL Slug</label>
                <input
                  placeholder="Slug (e.g., acme-robotics)"
                  value={orgSlug}
                  onChange={(e) => {
                    setOrgSlugTouched(true);
                    setOrgSlug(e.target.value);
                  }}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm font-mono"
                />
              </div>
              <button
                type="button"
                onClick={() => createOrgMut.mutate()}
                disabled={!orgName.trim() || !orgSlug.trim() || createOrgMut.isPending}
                className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
              >
                {createOrgMut.isPending ? "Creating..." : "Create Organization"}
              </button>
            </div>
          </section>
        )}

        {activeOrgId &&
          ((!projectsQuery.isLoading && !projectsQuery.isError && !activeProjectId) || showCreateProjectForm) && (
          <section className="mb-6 max-w-lg rounded-xl border border-slate-200 bg-white p-6">
            <div className="flex items-start justify-between gap-2">
              <div>
                <h2 className="text-base font-semibold text-slate-900">
                  {activeProjectId ? "Create Another Project" : "Create a Project Workspace"}
                </h2>
                <p className="mt-1 text-sm text-slate-600">
                  Projects are the central knowledge continuity boundary for tasks, documents, AI provenance, and handovers.
                </p>
              </div>
              {showCreateProjectForm && (
                <button
                  type="button"
                  onClick={() => setShowCreateProjectForm(false)}
                  className="text-xs text-slate-500 hover:text-slate-900"
                >
                  Close
                </button>
              )}
            </div>
            <div className="mt-4 space-y-3">
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700">Project Name</label>
                <input
                  placeholder="Project name"
                  value={projName}
                  onChange={(e) => {
                    const v = e.target.value;
                    setProjName(v);
                    if (!projSlugTouched) setProjSlug(slugifyInput(v));
                  }}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700">URL Slug</label>
                <input
                  placeholder="Slug (lowercase-hyphen)"
                  value={projSlug}
                  onChange={(e) => {
                    setProjSlugTouched(true);
                    setProjSlug(e.target.value);
                  }}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm font-mono"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700">Description</label>
                <textarea
                  placeholder="Short description"
                  value={projDesc}
                  onChange={(e) => setProjDesc(e.target.value)}
                  rows={3}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <button
                type="button"
                onClick={() => createProjectMut.mutate()}
                disabled={!projName.trim() || !projSlug.trim() || createProjectMut.isPending}
                className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
              >
                {createProjectMut.isPending ? "Creating..." : "Create Project"}
              </button>
            </div>
          </section>
        )}

        {baseProjectPath && (
          <div className="space-y-6">
            <header className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3">
              <div>
                <div className="flex flex-wrap items-center gap-2 text-xs text-slate-600">
                  <span className="font-medium text-slate-800">
                    {activeOrg?.name ?? "Organization"} / {activeProject?.name ?? "Project"}
                  </span>
                  <StatusBadge value={activeProject?.role ?? "member"} />
                </div>
              </div>
              {!isIncomingOnly && (
                <div className="flex flex-wrap items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => setActiveTab("documents")}
                    className="rounded border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100"
                  >
                    + Upload Doc
                  </button>
                  <button
                    type="button"
                    onClick={() => setActiveTab("assistant")}
                    className="rounded border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100"
                  >
                    Ask AI
                  </button>
                  <button
                    type="button"
                    onClick={() => setActiveTab("handovers")}
                    className="rounded bg-slate-900 px-2.5 py-1 text-xs font-medium text-white hover:bg-slate-800"
                  >
                    Transition Hub
                  </button>
                </div>
              )}
            </header>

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
                onNavigateTab={setActiveTab}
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
            {activeTab === "intelligence" && (
              <ProjectIntelligencePanel
                token={token}
                baseProjectPath={baseProjectPath}
                viewerRole={activeProject?.role ?? "member"}
                onNavigateTab={(tabId) => setActiveTab(tabId as TabId)}
                onError={setActionError}
                onNotice={setActionNotice}
              />
            )}
            {activeTab === "risks" && (
              <RisksPanel
                token={token}
                baseProjectPath={baseProjectPath}
                viewerRole={activeProject?.role ?? "member"}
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
    </div>
  );
}
