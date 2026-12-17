import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { StatusBadge } from "../../components/StatusBadge";
import { apiRequest, refreshQuery } from "../../lib/api";
import type {
  ConversationItem,
  MemberKnowledgeCard,
  MessageItem,
  OrgMemberItem,
  Project,
  ProjectMemberItem,
} from "../../types/api";

import type { WorkspaceTabId } from "../../pages/WorkspacePage";

interface Props {
  token: string | null;
  activeOrgId: string;
  activeProjectId: string;
  baseProjectPath: string;
  project?: Project;
  overview?: {
    project: { name: string; description: string; tech_stack: string; your_role: string };
    counts: Record<string, number>;
  };
  onError: (msg: string | null) => void;
  onNotice: (msg: string | null) => void;
  onNavigateTab?: (tab: WorkspaceTabId) => void;
}

const COUNT_KEY_TO_TAB: Record<string, WorkspaceTabId> = {
  tasks_total: "tasks",
  tasks_active: "tasks",
  tasks_blocked: "tasks",
  tasks: "tasks",
  open_tasks: "tasks",
  blocked_tasks: "tasks",
  documents: "documents",
  knowledge_facts: "knowledge",
  decisions: "decisions",
  open_questions: "questions",
  handovers: "handovers",
  code_components: "code-map",
  members: "team",
};

export function OverviewPanel({
  token,
  activeOrgId,
  activeProjectId,
  baseProjectPath,
  project,
  overview,
  onError,
  onNotice,
  onNavigateTab,
}: Props) {
  const qc = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(project?.name ?? "");
  const [description, setDescription] = useState(project?.description ?? "");
  const [goals, setGoals] = useState(project?.goals ?? "");
  const [techStack, setTechStack] = useState(project?.tech_stack ?? "");
  const [status, setStatus] = useState(project?.status ?? "active");
  const [githubUrl, setGithubUrl] = useState(project?.repository_url ?? "");

  const [convoTitle, setConvoTitle] = useState("");
  const [selectedConvoId, setSelectedConvoId] = useState("");
  const [messageText, setMessageText] = useState("");

  const sharedConvosQuery = useQuery({
    queryKey: ["shared-convos", baseProjectPath],
    enabled: Boolean(baseProjectPath),
    queryFn: () =>
      apiRequest<ConversationItem[]>(`${baseProjectPath}/conversations`, { token }).then((items) =>
        items.filter((c) => c.visibility === "project_shared")
      ),
  });

  const activeConvoId = selectedConvoId || sharedConvosQuery.data?.[0]?.id || "";

  const convoMessagesQuery = useQuery({
    queryKey: ["convo-messages", baseProjectPath, activeConvoId],
    enabled: Boolean(baseProjectPath && activeConvoId),
    queryFn: () =>
      apiRequest<MessageItem[]>(`${baseProjectPath}/conversations/${activeConvoId}/messages`, {
        token,
      }),
  });

  const updateProjMut = useMutation({
    mutationFn: () =>
      apiRequest<Project>(`/organizations/${activeOrgId}/projects/${activeProjectId}`, {
        method: "PATCH",
        token,
        body: JSON.stringify({
          name: name.trim() || undefined,
          description,
          goals,
          tech_stack: techStack,
          status,
        }),
      }),
    onSuccess: async () => {
      onError(null);
      onNotice("Project settings updated.");
      setEditing(false);
      await refreshQuery(qc, ["projects", activeOrgId]);
      await refreshQuery(qc, ["overview", baseProjectPath]);
    },
    onError: (err) => onError(err.message),
  });

  const connectGithubMut = useMutation({
    mutationFn: () =>
      apiRequest(`${baseProjectPath}/integrations/github`, {
        method: "POST",
        token,
        body: JSON.stringify({ repo_url: githubUrl.trim(), branch: "main" }),
      }),
    onSuccess: () => {
      onError(null);
      onNotice("Public GitHub repository configured.");
      qc.invalidateQueries({ queryKey: ["projects", activeOrgId] });
      qc.invalidateQueries({ queryKey: ["github-repos", baseProjectPath] });
      qc.invalidateQueries({ queryKey: ["codemap", baseProjectPath] });
    },
    onError: (err) => onError(err.message),
  });

  const createConvoMut = useMutation({
    mutationFn: () =>
      apiRequest<ConversationItem>(`${baseProjectPath}/conversations`, {
        method: "POST",
        token,
        body: JSON.stringify({ title: convoTitle.trim(), visibility: "project_shared" }),
      }),
    onSuccess: (created) => {
      onError(null);
      setConvoTitle("");
      setSelectedConvoId(created.id);
      qc.invalidateQueries({ queryKey: ["shared-convos", baseProjectPath] });
    },
    onError: (err) => onError(err.message),
  });

  const postMsgMut = useMutation({
    mutationFn: () =>
      apiRequest<MessageItem>(`${baseProjectPath}/conversations/${activeConvoId}/messages`, {
        method: "POST",
        token,
        body: JSON.stringify({ content: messageText.trim() }),
      }),
    onSuccess: () => {
      onError(null);
      setMessageText("");
      qc.invalidateQueries({ queryKey: ["convo-messages", baseProjectPath, activeConvoId] });
    },
    onError: (err) => onError(err.message),
  });

  function startEdit() {
    setName(project?.name ?? overview?.project?.name ?? "");
    setDescription(project?.description ?? overview?.project?.description ?? "");
    setGoals(project?.goals ?? "");
    setTechStack(project?.tech_stack ?? overview?.project?.tech_stack ?? "");
    setStatus(project?.status ?? "active");
    setEditing(true);
  }

  return (
    <div className="space-y-6">
      <div className="rounded-xl border border-slate-200 bg-white p-5">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-base font-semibold text-slate-900">
                {overview?.project?.name ?? project?.name}
              </h2>
              <StatusBadge value={project?.status ?? "active"} />
            </div>
            <p className="mt-1 text-sm text-slate-600">
              {overview?.project?.description || project?.description || "No project description recorded."}
            </p>
            {project?.goals && (
              <p className="mt-2 text-xs text-slate-600">
                <span className="font-semibold text-slate-700">Goals:</span> {project.goals}
              </p>
            )}
            <p className="mt-2 text-xs text-slate-500">
              Tech stack: {overview?.project?.tech_stack || project?.tech_stack || "Unspecified"} | Your role:{" "}
              <span className="font-semibold text-slate-700">
                {overview?.project?.your_role ?? project?.role ?? "member"}
              </span>
            </p>
            {project?.repository_url && (
              <p className="mt-1 text-xs text-slate-500">
                GitHub repository: <span className="font-mono text-slate-700">{project.repository_url}</span>
              </p>
            )}
          </div>
          <button
            type="button"
            onClick={() => (editing ? setEditing(false) : startEdit())}
            className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            {editing ? "Cancel Settings" : "Edit Project Settings"}
          </button>
        </div>

        {overview?.counts && (
          <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
            {Object.entries(overview.counts).map(([k, v]) => {
              const targetTab = COUNT_KEY_TO_TAB[k];
              if (targetTab && onNavigateTab) {
                return (
                  <button
                    key={k}
                    type="button"
                    onClick={() => onNavigateTab(targetTab)}
                    className="rounded-lg border border-slate-100 bg-slate-50 p-3 text-left transition hover:border-slate-300 hover:bg-slate-100"
                  >
                    <div className="text-xs text-slate-500">{k.replaceAll("_", " ")}</div>
                    <div className="mt-1 text-lg font-semibold text-slate-900">{v}</div>
                  </button>
                );
              }
              return (
                <div key={k} className="rounded-lg border border-slate-100 bg-slate-50 p-3">
                  <div className="text-xs text-slate-500">{k.replaceAll("_", " ")}</div>
                  <div className="mt-1 text-lg font-semibold text-slate-900">{v}</div>
                </div>
              );
            })}
          </div>
        )}

        {overview?.counts &&
          (overview.counts.tasks_total ?? overview.counts.tasks ?? 0) === 0 &&
          (overview.counts.documents ?? 0) === 0 &&
          onNavigateTab && (
            <div className="mt-4 rounded-lg border border-sky-200 bg-sky-50 p-3 text-xs text-sky-950">
              <div className="font-semibold">New Project Continuity Checklist</div>
              <p className="mt-0.5 text-sky-900">
                Accumulate evidence early so future team transitions never lose context:
              </p>
              <div className="mt-2 flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() => onNavigateTab("team")}
                  className="rounded border border-sky-300 bg-white px-2.5 py-1 font-medium text-sky-900 hover:bg-sky-100"
                >
                  1. Invite Team
                </button>
                <button
                  type="button"
                  onClick={() => onNavigateTab("documents")}
                  className="rounded border border-sky-300 bg-white px-2.5 py-1 font-medium text-sky-900 hover:bg-sky-100"
                >
                  2. Upload Documents
                </button>
                <button
                  type="button"
                  onClick={() => onNavigateTab("tasks")}
                  className="rounded border border-sky-300 bg-white px-2.5 py-1 font-medium text-sky-900 hover:bg-sky-100"
                >
                  3. Track Tasks
                </button>
                <button
                  type="button"
                  onClick={() => onNavigateTab("decisions")}
                  className="rounded border border-sky-300 bg-white px-2.5 py-1 font-medium text-sky-900 hover:bg-sky-100"
                >
                  4. Record Decisions
                </button>
              </div>
            </div>
          )}

        {editing && (
          <form
            onSubmit={(e: FormEvent) => {
              e.preventDefault();
              updateProjMut.mutate();
            }}
            className="mt-5 grid gap-3 border-t border-slate-100 pt-4 sm:grid-cols-2"
          >
            <input
              aria-label="Edit project name"
              placeholder="Project name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
            />
            <select
              aria-label="Project status"
              value={status}
              onChange={(e) => setStatus(e.target.value)}
              className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm"
            >
              <option value="planning">planning</option>
              <option value="active">active</option>
              <option value="paused">paused</option>
              <option value="completed">completed</option>
              <option value="archived">archived</option>
            </select>
            <input
              aria-label="Edit project goals"
              placeholder="Project goals"
              value={goals}
              onChange={(e) => setGoals(e.target.value)}
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm sm:col-span-2"
            />
            <input
              aria-label="Edit tech stack"
              placeholder="Tech stack"
              value={techStack}
              onChange={(e) => setTechStack(e.target.value)}
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm sm:col-span-2"
            />
            <textarea
              aria-label="Edit project description"
              placeholder="Description"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              rows={2}
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm sm:col-span-2"
            />
            <div>
              <button
                type="submit"
                className="rounded-lg bg-slate-900 px-4 py-1.5 text-xs font-medium text-white"
              >
                Save Project Settings
              </button>
            </div>
          </form>
        )}
      </div>

      {/* Public GitHub Integration */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (githubUrl.trim()) connectGithubMut.mutate();
        }}
        className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white p-4"
      >
        <span className="text-xs font-semibold text-slate-700">Public GitHub Repo:</span>
        <input
          placeholder="https://github.com/owner/repo"
          value={githubUrl}
          onChange={(e) => setGithubUrl(e.target.value)}
          className="min-w-64 flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
        />
        <button
          type="submit"
          className="rounded-lg border border-slate-300 bg-slate-50 px-3 py-1.5 text-xs font-medium text-slate-800 hover:bg-slate-100"
        >
          Link Repository
        </button>
        {onNavigateTab && (
          <button
            type="button"
            onClick={() => onNavigateTab("github")}
            className="rounded-lg px-2.5 py-1.5 text-xs font-medium text-slate-600 underline hover:text-slate-900"
          >
            Sync &amp; Commits
          </button>
        )}
      </form>

      {/* Shared Project Conversations */}
      <div className="rounded-xl border border-slate-200 bg-white p-5">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-semibold text-slate-900">Shared Continuity Discussions</h3>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (convoTitle.trim()) createConvoMut.mutate();
            }}
            className="flex gap-2"
          >
            <input
              placeholder="New thread topic"
              value={convoTitle}
              onChange={(e) => setConvoTitle(e.target.value)}
              className="rounded-lg border border-slate-300 px-2.5 py-1 text-xs"
            />
            <button
              type="submit"
              className="rounded-lg bg-slate-900 px-3 py-1 text-xs font-medium text-white"
            >
              Start Thread
            </button>
          </form>
        </div>

        <div className="grid gap-4 lg:grid-cols-3">
          <div className="space-y-1.5">
            {(sharedConvosQuery.data ?? []).map((c) => (
              <button
                key={c.id}
                type="button"
                onClick={() => setSelectedConvoId(c.id)}
                className={`w-full rounded-lg border px-3 py-2 text-left text-xs ${
                  activeConvoId === c.id
                    ? "border-slate-900 bg-slate-900 text-white"
                    : "border-slate-200 bg-slate-50 text-slate-800"
                }`}
              >
                <div className="font-medium">{c.title}</div>
              </button>
            ))}
            {sharedConvosQuery.data?.length === 0 && (
              <p className="text-xs text-slate-500">No shared discussion threads yet.</p>
            )}
          </div>

          <div className="space-y-3 lg:col-span-2">
            {activeConvoId ? (
              <>
                <div className="max-h-56 space-y-2 overflow-y-auto rounded-lg border border-slate-100 bg-slate-50 p-3">
                  {(convoMessagesQuery.data ?? []).map((m) => (
                    <div key={m.id} className="rounded border border-slate-200 bg-white p-2.5 text-xs">
                      <div className="flex justify-between text-[11px] text-slate-500">
                        <span className="font-semibold text-slate-700">{m.role}</span>
                        <span>{new Date(m.created_at).toLocaleString()}</span>
                      </div>
                      <p className="mt-1 whitespace-pre-wrap text-slate-800">{m.content}</p>
                    </div>
                  ))}
                  {convoMessagesQuery.data?.length === 0 && (
                    <p className="text-xs text-slate-500">No messages in this thread yet.</p>
                  )}
                </div>
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (messageText.trim()) postMsgMut.mutate();
                  }}
                  className="flex gap-2"
                >
                  <input
                    placeholder="Post shared continuity note..."
                    value={messageText}
                    onChange={(e) => setMessageText(e.target.value)}
                    className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                  />
                  <button
                    type="submit"
                    className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-medium text-white"
                  >
                    Post
                  </button>
                </form>
              </>
            ) : (
              <p className="text-xs text-slate-500">Select or start a shared discussion thread.</p>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

export function TeamMembersPanel({
  token,
  activeOrgId,
  baseProjectPath,
  onError,
  onNotice,
  onInitiateHandover,
}: Pick<Props, "token" | "activeOrgId" | "baseProjectPath" | "onError" | "onNotice"> & {
  onInitiateHandover?: (userId: string) => void;
}) {
  const qc = useQueryClient();
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteName, setInviteName] = useState("");
  const [inviteOrgRole, setInviteOrgRole] = useState("org_member");
  const [selectedUserId, setSelectedUserId] = useState("");
  const [projectRole, setProjectRole] = useState<"member" | "incoming_member" | "viewer" | "project_admin">("member");
  const [cardUserId, setCardUserId] = useState("");
  const [disputeNote, setDisputeNote] = useState("");

  const orgMembersQuery = useQuery({
    queryKey: ["org-members", activeOrgId],
    enabled: Boolean(activeOrgId),
    queryFn: () => apiRequest<OrgMemberItem[]>(`/organizations/${activeOrgId}/members`, { token }),
  });

  const projectMembersQuery = useQuery({
    queryKey: ["project-members", baseProjectPath],
    enabled: Boolean(baseProjectPath),
    queryFn: () => apiRequest<ProjectMemberItem[]>(`${baseProjectPath}/members`, { token }),
  });

  const memberCardQuery = useQuery({
    queryKey: ["member-card", baseProjectPath, cardUserId],
    enabled: Boolean(baseProjectPath && cardUserId),
    queryFn: () =>
      apiRequest<MemberKnowledgeCard>(`${baseProjectPath}/member-cards/${cardUserId}`, { token }),
  });

  const addOrgMemberMut = useMutation({
    mutationFn: () =>
      apiRequest(`/organizations/${activeOrgId}/members`, {
        method: "POST",
        token,
        body: JSON.stringify({
          email: inviteEmail.trim(),
          display_name: inviteName.trim() || undefined,
          role: inviteOrgRole,
        }),
      }),
    onSuccess: () => {
      onError(null);
      onNotice("Organization member added.");
      setInviteEmail("");
      setInviteName("");
      qc.invalidateQueries({ queryKey: ["org-members", activeOrgId] });
    },
    onError: (err) => onError(err.message),
  });

  const addProjectMemberMut = useMutation({
    mutationFn: () =>
      apiRequest(`${baseProjectPath}/members`, {
        method: "POST",
        token,
        body: JSON.stringify({ user_id: selectedUserId, role: projectRole }),
      }),
    onSuccess: () => {
      onError(null);
      onNotice("Member assigned to project.");
      setSelectedUserId("");
      qc.invalidateQueries({ queryKey: ["project-members", baseProjectPath] });
    },
    onError: (err) => onError(err.message),
  });

  const disputeCardMut = useMutation({
    mutationFn: () =>
      apiRequest<MemberKnowledgeCard>(`${baseProjectPath}/member-cards/${cardUserId}/dispute`, {
        method: "POST",
        token,
        body: JSON.stringify({ dispute_notes: disputeNote.trim() }),
      }),
    onSuccess: () => {
      onError(null);
      onNotice("Member card clarification note recorded.");
      setDisputeNote("");
      qc.invalidateQueries({ queryKey: ["member-card", baseProjectPath, cardUserId] });
    },
    onError: (err) => onError(err.message),
  });

  return (
    <div className="space-y-6">
      <div className="grid gap-4 lg:grid-cols-2">
        {/* Add Org Member */}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (inviteEmail.trim()) addOrgMemberMut.mutate();
          }}
          className="space-y-2 rounded-xl border border-slate-200 bg-white p-4"
        >
          <h3 className="text-sm font-semibold text-slate-900">Invite / Register Organization Member</h3>
          <div className="grid gap-2 sm:grid-cols-2">
            <input
              placeholder="colleague@inherit.local"
              value={inviteEmail}
              onChange={(e) => setInviteEmail(e.target.value)}
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
            />
            <input
              placeholder="Display name"
              value={inviteName}
              onChange={(e) => setInviteName(e.target.value)}
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
            />
          </div>
          <div className="flex gap-2">
            <select
              aria-label="Organization role"
              value={inviteOrgRole}
              onChange={(e) => setInviteOrgRole(e.target.value)}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
            >
              <option value="org_member">org_member</option>
              <option value="org_admin">org_admin</option>
            </select>
            <button
              type="submit"
              className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-medium text-white"
            >
              Add to Organization
            </button>
          </div>
        </form>

        {/* Assign to Project */}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (selectedUserId) addProjectMemberMut.mutate();
          }}
          className="space-y-2 rounded-xl border border-slate-200 bg-white p-4"
        >
          <h3 className="text-sm font-semibold text-slate-900">Assign Organization Member to Project</h3>
          <div className="flex flex-wrap gap-2">
            <select
              aria-label="Select organization member"
              value={selectedUserId}
              onChange={(e) => setSelectedUserId(e.target.value)}
              className="min-w-48 flex-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
            >
              <option value="">Select organization member...</option>
              {(orgMembersQuery.data ?? []).map((m) => (
                <option key={m.user_id} value={m.user_id}>
                  {m.display_name} ({m.email})
                </option>
              ))}
            </select>
            <select
              aria-label="Project role"
              value={projectRole}
              onChange={(e) => setProjectRole(e.target.value as typeof projectRole)}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
            >
              <option value="member">member</option>
              <option value="incoming_member">incoming_member</option>
              <option value="project_admin">project_admin</option>
              <option value="viewer">viewer</option>
            </select>
            <button
              type="submit"
              disabled={!selectedUserId}
              className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50"
            >
              Assign to Project
            </button>
          </div>
        </form>
      </div>

      {/* Project Members + Knowledge Cards */}
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="space-y-2 rounded-xl border border-slate-200 bg-white p-4">
          <h3 className="text-sm font-semibold text-slate-900">Project Roster</h3>
          {(projectMembersQuery.data ?? []).map((pm) => (
            <div
              key={pm.id}
              className="flex items-center justify-between rounded-lg border border-slate-100 bg-slate-50 px-3 py-2 text-xs"
            >
              <div>
                <div className="font-semibold text-slate-900">{pm.display_name}</div>
                <div className="text-slate-500">{pm.email}</div>
              </div>
              <div className="flex items-center gap-2">
                <StatusBadge value={pm.role} />
                <button
                  type="button"
                  onClick={() => setCardUserId(pm.user_id)}
                  className="rounded border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100"
                >
                  Knowledge Card
                </button>
              </div>
            </div>
          ))}
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-semibold text-slate-900">Member Knowledge Card</h3>
            {memberCardQuery.data && onInitiateHandover && (
              <button
                type="button"
                onClick={() => onInitiateHandover(memberCardQuery.data.user_id)}
                className="rounded-lg bg-slate-900 px-3 py-1 text-xs font-medium text-white hover:bg-slate-800"
              >
                Initiate Handover
              </button>
            )}
          </div>
          {memberCardQuery.isLoading && (
            <p className="mt-2 text-xs text-slate-500">Loading member continuity evidence...</p>
          )}
          {memberCardQuery.error && (
            <div role="alert" className="mt-2 rounded border border-rose-200 bg-rose-50 p-2 text-xs text-rose-800">
              {memberCardQuery.error instanceof Error
                ? memberCardQuery.error.message
                : "Unable to load member knowledge card."}
            </div>
          )}
          {memberCardQuery.data ? (
            <div className="mt-3 space-y-3 text-xs text-slate-700">
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                <div className="rounded bg-slate-50 p-2">
                  Open tasks: <strong>{(memberCardQuery.data.open_work ?? []).length}</strong>
                </div>
                <div className="rounded bg-slate-50 p-2">
                  Completed: <strong>{(memberCardQuery.data.completed_work ?? []).length}</strong>
                </div>
                <div className="rounded bg-slate-50 p-2">
                  Components: <strong>{(memberCardQuery.data.owned_components ?? []).length}</strong>
                </div>
                <div className="rounded bg-slate-50 p-2">
                  Evidence sources:{" "}
                  <strong>{(memberCardQuery.data.supporting_source_ids ?? []).length}</strong>
                </div>
              </div>

              <div>
                <div className="font-semibold text-slate-800">Responsibilities &amp; Work Areas</div>
                <ul className="mt-1 list-disc space-y-0.5 pl-4 text-slate-600">
                  {(memberCardQuery.data.responsibilities ?? []).map((r) => (
                    <li key={r}>{r}</li>
                  ))}
                </ul>
              </div>

              {(memberCardQuery.data.decisions ?? []).length > 0 && (
                <div>
                  <div className="font-semibold text-slate-800">Contributed Decisions</div>
                  <div className="mt-1 space-y-1">
                    {memberCardQuery.data.decisions!.map((d) => (
                      <div key={d.id} className="flex items-center justify-between rounded bg-slate-50 px-2 py-1">
                        <span>{d.title}</span>
                        <StatusBadge value={d.status} />
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {(memberCardQuery.data.github_contributions?.commits?.length ?? 0) > 0 && (
                <div className="rounded border border-slate-200 bg-slate-50 p-2.5">
                  <div className="font-semibold text-slate-800">
                    GitHub Activity ({memberCardQuery.data.github_contributions!.commits.length} commit(s))
                  </div>
                  <p className="text-[11px] text-slate-500">
                    Commit authorship shows repository activity, not confirmed ongoing ownership.
                  </p>
                </div>
              )}

              {memberCardQuery.data.substantive_claims && memberCardQuery.data.substantive_claims.length > 0 && (
                <div>
                  <div className="font-semibold text-slate-800">Evidence-Linked Claims &amp; Provenance</div>
                  <div className="mt-1 space-y-1">
                    {memberCardQuery.data.substantive_claims.slice(0, 6).map((cl, idx) => (
                      <div key={`${cl.statement}-${idx}`} className="rounded border border-slate-100 bg-slate-50 p-2">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <StatusBadge value={cl.claim_classification} />
                          <span className="text-[11px] text-slate-500">sources: {cl.source_ids.length}</span>
                        </div>
                        <div className="mt-1 text-slate-700">{cl.statement}</div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {memberCardQuery.data.knowledge_coverage && (
                <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 space-y-1.5">
                  <div className="font-semibold text-slate-900">Knowledge Coverage Overview</div>
                  <div className="text-[11px] text-slate-600">
                    Strong evidence: {(memberCardQuery.data.knowledge_coverage.strong_evidence_areas ?? []).length} |
                    Limited areas: {(memberCardQuery.data.knowledge_coverage.limited_evidence_areas ?? []).length} |
                    Blocked: {memberCardQuery.data.knowledge_coverage.blocked_work_count ?? 0} |
                    Overdue: {memberCardQuery.data.knowledge_coverage.overdue_work_count ?? 0}
                  </div>
                  {(memberCardQuery.data.knowledge_coverage.knowledge_requiring_transfer ?? []).length > 0 && (
                    <ul className="list-disc pl-4 text-[11px] text-amber-900">
                      {memberCardQuery.data.knowledge_coverage.knowledge_requiring_transfer!.slice(0, 4).map((item) => (
                        <li key={item}>{item}</li>
                      ))}
                    </ul>
                  )}
                  <p className="text-[10px] text-slate-500">
                    {memberCardQuery.data.knowledge_coverage.methodology}
                  </p>
                </div>
              )}

              {memberCardQuery.data.dispute_notes && (
                <div className="rounded border border-amber-200 bg-amber-50 p-2 text-[11px] text-amber-900">
                  <strong>Member Clarification / Dispute:</strong> {memberCardQuery.data.dispute_notes}
                </div>
              )}

              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  if (disputeNote.trim() && !disputeCardMut.isPending) disputeCardMut.mutate();
                }}
                className="flex gap-2 border-t border-slate-100 pt-2"
              >
                <input
                  placeholder="Flag inaccurate claim or add card clarification..."
                  value={disputeNote}
                  onChange={(e) => setDisputeNote(e.target.value)}
                  className="flex-1 rounded border border-slate-300 px-2.5 py-1 text-xs"
                />
                <button
                  type="submit"
                  disabled={!disputeNote.trim() || disputeCardMut.isPending}
                  className="rounded border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 disabled:opacity-50"
                >
                  Save Note
                </button>
              </form>

              <p className="text-slate-600">
                Evidence sources linked: {(memberCardQuery.data.supporting_source_ids ?? []).length}
              </p>
              <p className="text-[11px] text-slate-400">
                {memberCardQuery.data.note} {memberCardQuery.data.privacy_guarantee ?? ""}
              </p>
            </div>
          ) : (
            !memberCardQuery.isLoading && (
              <p className="mt-2 text-xs text-slate-500">
                Click "Knowledge Card" next to any project member to inspect their continuity footprint.
              </p>
            )
          )}
        </div>
      </div>
    </div>
  );
}
