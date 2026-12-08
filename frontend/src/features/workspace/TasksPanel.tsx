import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { StatusBadge } from "../../components/StatusBadge";
import { apiRequest, refreshQuery } from "../../lib/api";
import type {
  ProjectMemberItem,
  TaskDependencyItem,
  TaskHistoryItem,
  TaskItem,
} from "../../types/api";

interface Props {
  token: string | null;
  baseProjectPath: string;
  onError: (msg: string | null) => void;
  onNotice: (msg: string | null) => void;
}

export function TasksPanel({ token, baseProjectPath, onError, onNotice }: Props) {
  const qc = useQueryClient();
  const [title, setTitle] = useState("");
  const [priority, setPriority] = useState<TaskItem["priority"]>("medium");
  const [assigneeId, setAssigneeId] = useState("");
  const [dueDate, setDueDate] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [selectedTaskId, setSelectedTaskId] = useState("");
  const [dependsOnId, setDependsOnId] = useState("");

  const tasksQuery = useQuery({
    queryKey: ["tasks", baseProjectPath],
    enabled: Boolean(baseProjectPath),
    queryFn: () => apiRequest<TaskItem[]>(`${baseProjectPath}/tasks`, { token }),
  });

  const membersQuery = useQuery({
    queryKey: ["project-members", baseProjectPath],
    enabled: Boolean(baseProjectPath),
    queryFn: () => apiRequest<ProjectMemberItem[]>(`${baseProjectPath}/members`, { token }),
  });

  const depsQuery = useQuery({
    queryKey: ["task-deps", baseProjectPath, selectedTaskId],
    enabled: Boolean(baseProjectPath && selectedTaskId),
    queryFn: () =>
      apiRequest<TaskDependencyItem[]>(`${baseProjectPath}/tasks/${selectedTaskId}/dependencies`, {
        token,
      }),
  });

  const historyQuery = useQuery({
    queryKey: ["task-history", baseProjectPath, selectedTaskId],
    enabled: Boolean(baseProjectPath && selectedTaskId),
    queryFn: () =>
      apiRequest<TaskHistoryItem[]>(`${baseProjectPath}/tasks/${selectedTaskId}/history`, {
        token,
      }),
  });

  const createTaskMut = useMutation({
    mutationFn: () =>
      apiRequest(`${baseProjectPath}/tasks`, {
        method: "POST",
        token,
        body: JSON.stringify({
          title: title.trim(),
          priority,
          assignee_user_id: assigneeId || null,
          due_date: dueDate ? new Date(`${dueDate}T12:00:00Z`).toISOString() : null,
        }),
      }),
    onSuccess: async () => {
      onError(null);
      onNotice("Task created.");
      setTitle("");
      setDueDate("");
      await refreshQuery(qc, ["tasks", baseProjectPath]);
      await refreshQuery(qc, ["overview", baseProjectPath]);
    },
    onError: (err) => onError(err.message),
  });

  const patchTaskMut = useMutation({
    mutationFn: ({
      taskId,
      patch,
    }: {
      taskId: string;
      patch: Partial<{ status: string; priority: string; assignee_user_id: string | null }>;
    }) =>
      apiRequest(`${baseProjectPath}/tasks/${taskId}`, {
        method: "PATCH",
        token,
        body: JSON.stringify(patch),
      }),
    onSuccess: () => {
      onError(null);
      qc.invalidateQueries({ queryKey: ["tasks", baseProjectPath] });
      qc.invalidateQueries({ queryKey: ["task-history", baseProjectPath, selectedTaskId] });
      qc.invalidateQueries({ queryKey: ["overview", baseProjectPath] });
    },
    onError: (err) => onError(err.message),
  });

  const addDepMut = useMutation({
    mutationFn: () =>
      apiRequest(`${baseProjectPath}/tasks/${selectedTaskId}/dependencies`, {
        method: "POST",
        token,
        body: JSON.stringify({ depends_on_task_id: dependsOnId }),
      }),
    onSuccess: async () => {
      onError(null);
      setDependsOnId("");
      await refreshQuery(qc, ["task-deps", baseProjectPath, selectedTaskId]);
    },
    onError: (err) => onError(err.message),
  });

  const allTasks = tasksQuery.data ?? [];
  const visibleTasks = statusFilter ? allTasks.filter((t) => t.status === statusFilter) : allTasks;
  const membersById = new Map((membersQuery.data ?? []).map((m) => [m.user_id, m]));

  return (
    <section className="space-y-4">
      <form
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          if (title.trim()) createTaskMut.mutate();
        }}
        className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white p-3"
      >
        <input
          placeholder="New task title"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          className="min-w-52 flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
        />
        <select
          aria-label="New task priority"
          value={priority}
          onChange={(e) => setPriority(e.target.value as TaskItem["priority"])}
          className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
        >
          <option value="low">low</option>
          <option value="medium">medium</option>
          <option value="high">high</option>
          <option value="urgent">urgent</option>
        </select>
        <select
          aria-label="New task assignee"
          value={assigneeId}
          onChange={(e) => setAssigneeId(e.target.value)}
          className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
        >
          <option value="">Unassigned</option>
          {(membersQuery.data ?? []).map((m) => (
            <option key={m.user_id} value={m.user_id}>
              {m.display_name}
            </option>
          ))}
        </select>
        <input
          type="date"
          aria-label="New task due date"
          value={dueDate}
          onChange={(e) => setDueDate(e.target.value)}
          className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
        />
        <button
          type="submit"
          className="rounded-lg bg-slate-900 px-4 py-1.5 text-sm font-medium text-white"
        >
          Add Task
        </button>
      </form>

      <div className="flex items-center gap-2">
        <span className="text-xs font-medium text-slate-600">Filter by status:</span>
        <select
          aria-label="Filter tasks by status"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs"
        >
          <option value="">All ({allTasks.length})</option>
          <option value="backlog">backlog</option>
          <option value="to_do">to_do</option>
          <option value="in_progress">in_progress</option>
          <option value="in_review">in_review</option>
          <option value="blocked">blocked</option>
          <option value="completed">completed</option>
          <option value="cancelled">cancelled</option>
        </select>
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <div className="space-y-2 lg:col-span-2">
          {visibleTasks.map((t) => (
            <div
              key={t.id}
              className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white p-3.5"
            >
              <div>
                <div className="text-sm font-medium text-slate-900">{t.title}</div>
                <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                  <StatusBadge value={t.status} kind="task" />
                  <span>priority: {t.priority}</span>
                  {t.assignee_user_id && (
                    <span>
                      assignee: {membersById.get(t.assignee_user_id)?.display_name ?? t.assignee_user_id}
                    </span>
                  )}
                  {t.due_date && <span>due: {new Date(t.due_date).toLocaleDateString()}</span>}
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <select
                  aria-label={`Status for ${t.title}`}
                  value={t.status}
                  onChange={(e) =>
                    patchTaskMut.mutate({ taskId: t.id, patch: { status: e.target.value } })
                  }
                  className="rounded border border-slate-300 bg-white px-2 py-1 text-xs"
                >
                  <option value="backlog">backlog</option>
                  <option value="to_do">to_do</option>
                  <option value="in_progress">in_progress</option>
                  <option value="in_review">in_review</option>
                  <option value="blocked">blocked</option>
                  <option value="completed">completed</option>
                  <option value="cancelled">cancelled</option>
                </select>
                <button
                  type="button"
                  onClick={() => setSelectedTaskId(t.id)}
                  className="rounded border border-slate-300 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  Details &amp; History
                </button>
              </div>
            </div>
          ))}
          {visibleTasks.length === 0 && (
            <p className="text-sm text-slate-500">No tasks match the current filter.</p>
          )}
        </div>

        {/* Side panel for dependencies and history */}
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <h3 className="text-sm font-semibold text-slate-900">Task Dependencies &amp; History</h3>
          {selectedTaskId ? (
            <div className="mt-3 space-y-4 text-xs">
              <div>
                <div className="font-semibold text-slate-700">Dependencies</div>
                <ul className="mt-1 space-y-1">
                  {(depsQuery.data ?? []).map((d) => (
                    <li
                      key={d.id}
                      className="flex items-center justify-between rounded bg-slate-50 px-2 py-1"
                    >
                      <span>{d.depends_on_title}</span>
                      <StatusBadge value={d.depends_on_status} />
                    </li>
                  ))}
                  {depsQuery.data?.length === 0 && (
                    <li className="text-slate-500">No upstream dependencies linked.</li>
                  )}
                </ul>
                <div className="mt-2 flex gap-1.5">
                  <select
                    aria-label="Depends on task"
                    value={dependsOnId}
                    onChange={(e) => setDependsOnId(e.target.value)}
                    className="flex-1 rounded border border-slate-300 bg-white px-2 py-1 text-xs"
                  >
                    <option value="">Link blocking task...</option>
                    {allTasks
                      .filter((x) => x.id !== selectedTaskId)
                      .map((x) => (
                        <option key={x.id} value={x.id}>
                          {x.title}
                        </option>
                      ))}
                  </select>
                  <button
                    type="button"
                    disabled={!dependsOnId}
                    onClick={() => addDepMut.mutate()}
                    className="rounded bg-slate-900 px-2.5 py-1 text-xs font-medium text-white disabled:opacity-50"
                  >
                    Link
                  </button>
                </div>
              </div>

              <div className="border-t border-slate-100 pt-3">
                <div className="font-semibold text-slate-700">Change History</div>
                <ul className="mt-1 max-h-48 space-y-1.5 overflow-y-auto">
                  {(historyQuery.data ?? []).map((h) => (
                    <li key={h.id} className="rounded bg-slate-50 p-2 text-[11px] text-slate-600">
                      <span className="font-semibold text-slate-800">{h.field_name}</span>:{" "}
                      {h.old_value ?? "(none)"} &rarr; {h.new_value ?? "(none)"}
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          ) : (
            <p className="mt-2 text-xs text-slate-500">
              Select "Details &amp; History" on a task to view dependencies and audit history.
            </p>
          )}
        </div>
      </div>
    </section>
  );
}
