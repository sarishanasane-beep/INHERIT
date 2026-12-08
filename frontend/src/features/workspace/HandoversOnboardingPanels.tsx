import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { StatusBadge } from "../../components/StatusBadge";
import { apiRequest, refreshQuery } from "../../lib/api";
import type {
  HandoverGrantItem,
  HandoverSummary,
  HandoverVersionItem,
  OnboardingData,
  ProjectMemberItem,
  TaskItem,
} from "../../types/api";

interface Props {
  token: string | null;
  currentUserId: string;
  baseProjectPath: string;
  onError: (msg: string | null) => void;
  onNotice: (msg: string | null) => void;
}

export function HandoversPanel({
  token,
  currentUserId,
  baseProjectPath,
  onError,
  onNotice,
}: Props) {
  const qc = useQueryClient();
  const [title, setTitle] = useState("");
  const [departingUserId, setDepartingUserId] = useState("");
  const [selectedHandoverId, setSelectedHandoverId] = useState("");
  const [approvalReason, setApprovalReason] = useState("");
  const [newVersionSummary, setNewVersionSummary] = useState("");
  const [taskDispositions, setTaskDispositions] = useState<Record<string, string>>({});
  const [granteeUserId, setGranteeUserId] = useState("");
  const [grantDays, setGrantDays] = useState(14);

  const handoversQuery = useQuery({
    queryKey: ["handovers", baseProjectPath],
    enabled: Boolean(baseProjectPath),
    queryFn: () => apiRequest<HandoverSummary[]>(`${baseProjectPath}/handovers`, { token }),
  });

  const membersQuery = useQuery({
    queryKey: ["project-members", baseProjectPath],
    enabled: Boolean(baseProjectPath),
    queryFn: () => apiRequest<ProjectMemberItem[]>(`${baseProjectPath}/members`, { token }),
  });

  const tasksQuery = useQuery({
    queryKey: ["tasks", baseProjectPath],
    enabled: Boolean(baseProjectPath && selectedHandoverId),
    queryFn: () => apiRequest<TaskItem[]>(`${baseProjectPath}/tasks`, { token }).catch(() => []),
  });

  const versionsQuery = useQuery({
    queryKey: ["handover-versions", baseProjectPath, selectedHandoverId],
    enabled: Boolean(baseProjectPath && selectedHandoverId),
    queryFn: () =>
      apiRequest<HandoverVersionItem[]>(
        `${baseProjectPath}/handovers/${selectedHandoverId}/versions`,
        { token }
      ),
  });

  const grantsQuery = useQuery({
    queryKey: ["handover-grants", baseProjectPath, selectedHandoverId],
    enabled: Boolean(baseProjectPath && selectedHandoverId),
    queryFn: () =>
      apiRequest<HandoverGrantItem[]>(`${baseProjectPath}/handovers/${selectedHandoverId}/grants`, {
        token,
      }).catch(() => []),
  });

  const createHandoverMut = useMutation({
    mutationFn: () =>
      apiRequest<HandoverSummary>(`${baseProjectPath}/handovers`, {
        method: "POST",
        token,
        body: JSON.stringify({
          departing_user_id: departingUserId || currentUserId,
          title: title.trim(),
        }),
      }),
    onSuccess: async (created) => {
      onError(null);
      onNotice("Handover draft created.");
      setTitle("");
      setSelectedHandoverId(created.id);
      await refreshQuery(qc, ["handovers", baseProjectPath]);
    },
    onError: (err) => onError(err.message),
  });

  const createVersionMut = useMutation({
    mutationFn: () => {
      const dispositions = (tasksQuery.data ?? [])
        .filter((t) => Boolean(taskDispositions[t.id]))
        .map((t) => ({
          task_id: t.id,
          disposition: taskDispositions[t.id],
          rationale: "Updated during handover draft revision.",
        }));
      return apiRequest(`${baseProjectPath}/handovers/${selectedHandoverId}/versions`, {
        method: "POST",
        token,
        body: JSON.stringify({
          change_summary: newVersionSummary.trim() || "Updated task dispositions",
          notes: "Compiled from workspace handover editor.",
          dispositions,
        }),
      });
    },
    onSuccess: async () => {
      onError(null);
      onNotice("New handover version created.");
      setNewVersionSummary("");
      await refreshQuery(qc, ["handover-versions", baseProjectPath, selectedHandoverId]);
      await refreshQuery(qc, ["handovers", baseProjectPath]);
    },
    onError: (err) => onError(err.message),
  });

  const approveMut = useMutation({
    mutationFn: ({
      handoverId,
      versionId,
      approvalType,
    }: {
      handoverId: string;
      versionId: string;
      approvalType: "departing_member" | "project_owner" | "approved_without_departing_member";
    }) =>
      apiRequest(`${baseProjectPath}/handovers/${handoverId}/approve`, {
        method: "POST",
        token,
        body: JSON.stringify({
          handover_version_id: versionId,
          approval_type: approvalType,
          reason: approvalReason.trim() || "Approved in INHERIT workspace.",
        }),
      }),
    onSuccess: async () => {
      onError(null);
      onNotice("Handover approval recorded.");
      setApprovalReason("");
      await refreshQuery(qc, ["handover-versions", baseProjectPath, selectedHandoverId]);
      await refreshQuery(qc, ["handovers", baseProjectPath]);
    },
    onError: (err) => onError(err.message),
  });

  const publishGrantMut = useMutation({
    mutationFn: (versionId: string) =>
      apiRequest(`${baseProjectPath}/handovers/${selectedHandoverId}/publish-grant`, {
        method: "POST",
        token,
        body: JSON.stringify({
          handover_version_id: versionId,
          grantee_user_id: granteeUserId,
          expires_in_days: grantDays,
        }),
      }),
    onSuccess: async () => {
      onError(null);
      onNotice("Handover published and incoming member access granted.");
      await refreshQuery(qc, ["handovers", baseProjectPath]);
      await refreshQuery(qc, ["handover-versions", baseProjectPath, selectedHandoverId]);
      await refreshQuery(qc, ["handover-grants", baseProjectPath, selectedHandoverId]);
    },
    onError: (err) => onError(err.message),
  });

  const revokeGrantMut = useMutation({
    mutationFn: (grantId: string) =>
      apiRequest(`${baseProjectPath}/handovers/${selectedHandoverId}/grants/${grantId}/revoke`, {
        method: "POST",
        token,
      }),
    onSuccess: () => {
      onError(null);
      onNotice("Handover access grant revoked immediately.");
      qc.invalidateQueries({ queryKey: ["handover-grants", baseProjectPath, selectedHandoverId] });
    },
    onError: (err) => onError(err.message),
  });

  const members = membersQuery.data ?? [];

  return (
    <section className="space-y-4">
      <form
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          if (title.trim()) createHandoverMut.mutate();
        }}
        className="flex flex-wrap gap-2 rounded-xl border border-slate-200 bg-white p-3"
      >
        <select
          aria-label="Departing member"
          value={departingUserId || currentUserId}
          onChange={(e) => setDepartingUserId(e.target.value)}
          className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
        >
          {members.length === 0 && <option value={currentUserId}>Current user</option>}
          {members.map((m) => (
            <option key={m.user_id} value={m.user_id}>
              Departing: {m.display_name} ({m.role})
            </option>
          ))}
        </select>
        <input
          placeholder="New handover title (e.g., Backend Lead Transition)"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          className="min-w-60 flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
        />
        <button type="submit" className="rounded-lg bg-slate-900 px-4 py-1.5 text-sm font-medium text-white">
          Create Handover Draft
        </button>
      </form>

      <div className="space-y-3">
        {(handoversQuery.data ?? []).map((h) => (
          <div key={h.id} className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <div className="text-sm font-semibold text-slate-900">{h.title}</div>
                <div className="text-xs text-slate-500">Version v{h.current_version_number}</div>
              </div>
              <div className="flex items-center gap-2">
                <StatusBadge value={h.status} />
                <button
                  type="button"
                  onClick={() => setSelectedHandoverId(h.id)}
                  className="rounded border border-slate-300 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  Review Versions
                </button>
              </div>
            </div>

            {selectedHandoverId === h.id && versionsQuery.data && (
              <div className="mt-4 space-y-4 border-t border-slate-100 pt-4">
                {/* Create revised version with explicit task dispositions */}
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    createVersionMut.mutate();
                  }}
                  className="space-y-2 rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs"
                >
                  <div className="font-semibold text-slate-800">Create New Version &amp; Set Dispositions</div>
                  {(tasksQuery.data ?? []).slice(0, 6).map((t) => (
                    <div key={t.id} className="flex items-center justify-between gap-2">
                      <span className="truncate text-slate-700">{t.title}</span>
                      <select
                        aria-label={`Disposition for ${t.title}`}
                        value={taskDispositions[t.id] ?? ""}
                        onChange={(e) =>
                          setTaskDispositions((prev) => ({ ...prev, [t.id]: e.target.value }))
                        }
                        className="rounded border border-slate-300 bg-white px-2 py-0.5 text-xs"
                      >
                        <option value="">Keep default</option>
                        <option value="continue_as_is">continue_as_is</option>
                        <option value="needs_rework">needs_rework</option>
                        <option value="blocked">blocked</option>
                        <option value="drop">drop</option>
                      </select>
                    </div>
                  ))}
                  <div className="flex gap-2 pt-1">
                    <input
                      placeholder="Change summary for new version"
                      value={newVersionSummary}
                      onChange={(e) => setNewVersionSummary(e.target.value)}
                      className="flex-1 rounded border border-slate-300 bg-white px-2.5 py-1 text-xs"
                    />
                    <button
                      type="submit"
                      className="rounded border border-slate-300 bg-white px-3 py-1 font-medium text-slate-800 hover:bg-slate-100"
                    >
                      Save New Version
                    </button>
                  </div>
                </form>

                {/* Versions List */}
                {versionsQuery.data.map((ver) => (
                  <div key={ver.id} className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-slate-800">
                        v{ver.version_number} — {ver.change_summary}
                      </span>
                      <StatusBadge value={ver.status} />
                    </div>
                    {ver.items.length > 0 && (
                      <div className="mt-2 flex flex-wrap gap-1.5">
                        {ver.items.map((it) => (
                          <StatusBadge key={it.id} value={it.disposition} kind="disposition" />
                        ))}
                      </div>
                    )}
                    {ver.approvals.length > 0 && (
                      <div className="mt-2 text-[11px] text-slate-600">
                        Approvals: {ver.approvals.map((a) => a.approval_type).join(", ")}
                      </div>
                    )}
                    {!ver.is_immutable && (
                      <div className="mt-3 flex flex-wrap gap-2">
                        <button
                          type="button"
                          onClick={() =>
                            approveMut.mutate({
                              handoverId: h.id,
                              versionId: ver.id,
                              approvalType: "project_owner",
                            })
                          }
                          className="rounded bg-slate-900 px-2.5 py-1 text-xs font-medium text-white"
                        >
                          Approve Version
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            approveMut.mutate({
                              handoverId: h.id,
                              versionId: ver.id,
                              approvalType: "departing_member",
                            })
                          }
                          className="rounded border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-800"
                        >
                          Sign as Departing Member
                        </button>
                        <input
                          placeholder="Reason if departing member unavailable"
                          value={approvalReason}
                          onChange={(e) => setApprovalReason(e.target.value)}
                          className="rounded border border-slate-300 bg-white px-2 py-1 text-xs"
                        />
                        <button
                          type="button"
                          disabled={!approvalReason.trim()}
                          onClick={() =>
                            approveMut.mutate({
                              handoverId: h.id,
                              versionId: ver.id,
                              approvalType: "approved_without_departing_member",
                            })
                          }
                          className="rounded border border-amber-400 bg-amber-50 px-2.5 py-1 text-xs font-medium text-amber-900 disabled:opacity-50"
                        >
                          Approve Without Departing Member
                        </button>
                      </div>
                    )}

                    {(ver.status === "approved" || ver.status === "published") && (
                      <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-slate-200 pt-2">
                        <select
                          aria-label={`Grant access to member for v${ver.version_number}`}
                          value={granteeUserId}
                          onChange={(e) => setGranteeUserId(e.target.value)}
                          className="rounded border border-slate-300 bg-white px-2 py-1 text-xs"
                        >
                          <option value="">Select incoming member to grant...</option>
                          {members.map((m) => (
                            <option key={m.user_id} value={m.user_id}>
                              {m.display_name} ({m.role})
                            </option>
                          ))}
                        </select>
                        <input
                          type="number"
                          min={1}
                          max={180}
                          value={grantDays}
                          onChange={(e) => setGrantDays(Number(e.target.value) || 14)}
                          className="w-20 rounded border border-slate-300 bg-white px-2 py-1 text-xs"
                        />
                        <button
                          type="button"
                          disabled={!granteeUserId}
                          onClick={() => publishGrantMut.mutate(ver.id)}
                          className="rounded bg-emerald-700 px-3 py-1 text-xs font-medium text-white disabled:opacity-50"
                        >
                          Publish &amp; Grant Access
                        </button>
                      </div>
                    )}
                  </div>
                ))}

                {/* Active & Revoked Access Grants */}
                {(grantsQuery.data?.length ?? 0) > 0 && (
                  <div className="space-y-2 rounded-lg border border-slate-200 bg-white p-3 text-xs">
                    <div className="font-semibold text-slate-800">Handover Access Grants</div>
                    {grantsQuery.data?.map((g) => (
                      <div
                        key={g.id}
                        className="flex items-center justify-between rounded bg-slate-50 px-2.5 py-1.5"
                      >
                        <div>
                          <span className="font-medium text-slate-800">
                            {g.grantee_display_name} ({g.grantee_email})
                          </span>
                          <span className="ml-2 text-slate-500">
                            expires {new Date(g.expires_at).toLocaleDateString()}
                          </span>
                        </div>
                        {g.revoked_at ? (
                          <StatusBadge value="rejected" />
                        ) : (
                          <button
                            type="button"
                            onClick={() => revokeGrantMut.mutate(g.id)}
                            className="rounded border border-rose-300 bg-rose-50 px-2 py-0.5 text-xs font-medium text-rose-800"
                          >
                            Revoke Grant
                          </button>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
        ))}
      </div>
    </section>
  );
}

export function OnboardingPanel({ token, baseProjectPath, onError, onNotice }: Props) {
  const qc = useQueryClient();
  const [selectedHandoverId, setSelectedHandoverId] = useState("");
  const [ackNotes, setAckNotes] = useState("");

  const handoversQuery = useQuery({
    queryKey: ["handovers", baseProjectPath],
    enabled: Boolean(baseProjectPath),
    queryFn: () => apiRequest<HandoverSummary[]>(`${baseProjectPath}/handovers`, { token }),
  });

  const activeHandoverId = selectedHandoverId || handoversQuery.data?.[0]?.id || "";

  const onboardingQuery = useQuery({
    queryKey: ["onboarding", baseProjectPath, activeHandoverId],
    enabled: Boolean(baseProjectPath && activeHandoverId),
    queryFn: () =>
      apiRequest<OnboardingData>(`${baseProjectPath}/handovers/${activeHandoverId}/onboarding`, {
        token,
      }),
  });

  const ackMut = useMutation({
    mutationFn: (versionId: string) =>
      apiRequest(`${baseProjectPath}/handovers/${activeHandoverId}/acknowledge`, {
        method: "POST",
        token,
        body: JSON.stringify({
          handover_version_id: versionId,
          notes: ackNotes.trim() || "Reviewed handover package and acknowledged continuity scope.",
        }),
      }),
    onSuccess: () => {
      onError(null);
      onNotice("Handover receipt acknowledged.");
      setAckNotes("");
      qc.invalidateQueries({ queryKey: ["onboarding", baseProjectPath, activeHandoverId] });
    },
    onError: (err) => onError(err.message),
  });

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white p-4">
        <span className="text-xs font-semibold text-slate-700">Available Published Handovers:</span>
        <select
          aria-label="Select onboarding handover"
          value={activeHandoverId}
          onChange={(e) => setSelectedHandoverId(e.target.value)}
          className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs"
        >
          {(handoversQuery.data ?? []).map((h) => (
            <option key={h.id} value={h.id}>
              {h.title} ({h.status})
            </option>
          ))}
        </select>
      </div>

      {onboardingQuery.error && (
        <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-xs text-rose-800">
          {onboardingQuery.error instanceof Error
            ? onboardingQuery.error.message
            : "Onboarding handover access denied or unavailable."}
        </div>
      )}

      {!handoversQuery.isLoading && (handoversQuery.data ?? []).length === 0 && (
        <div role="status" className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs text-amber-900">
          No active published handover grants are currently available for your account.
        </div>
      )}

      {onboardingQuery.data && (
        <div className="space-y-4 rounded-xl border border-slate-200 bg-white p-5">
          <div className="flex items-center justify-between">
            <h3 className="text-base font-semibold text-slate-900">
              Incoming Member Onboarding Package (v{onboardingQuery.data.version_number})
            </h3>
            <StatusBadge value="published" />
          </div>

          {(onboardingQuery.data.task_dispositions ?? []).length > 0 && (
            <div className="space-y-2">
              <div className="text-xs font-semibold text-slate-700">Task Dispositions</div>
              {onboardingQuery.data.task_dispositions.map((it) => (
                <div
                  key={it.task_id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-100 bg-slate-50 p-2.5 text-xs"
                >
                  <span>Task {it.task_id} ({it.task_status_snapshot})</span>
                  <StatusBadge value={it.disposition} kind="disposition" />
                </div>
              ))}
            </div>
          )}

          {(onboardingQuery.data.starter_plan ?? []).length > 0 && (
            <div className="space-y-1.5">
              <div className="text-xs font-semibold text-slate-700">Onboarding Starter Plan</div>
              {onboardingQuery.data.starter_plan.map((step) => (
                <div key={step.day} className="rounded bg-slate-50 px-2.5 py-1.5 text-xs text-slate-700">
                  <strong>{step.day}:</strong> {step.focus}
                </div>
              ))}
            </div>
          )}

          <pre className="max-h-64 overflow-auto rounded-lg border border-slate-100 bg-slate-50 p-3 text-[11px] text-slate-700">
            {JSON.stringify(onboardingQuery.data.content, null, 2)}
          </pre>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (onboardingQuery.data) {
                ackMut.mutate(onboardingQuery.data.version_id);
              }
            }}
            className="flex flex-wrap gap-2 border-t border-slate-100 pt-3"
          >
            <input
              placeholder="Acknowledgement notes..."
              value={ackNotes}
              onChange={(e) => setAckNotes(e.target.value)}
              className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
            />
            <button
              type="submit"
              className="rounded-lg bg-slate-900 px-4 py-1.5 text-xs font-medium text-white"
            >
              Acknowledge Handover
            </button>
          </form>

          {onboardingQuery.data.acknowledged && (
            <div className="text-xs font-medium text-emerald-700">
              Handover receipt status: Acknowledged
            </div>
          )}
        </div>
      )}
    </section>
  );
}
