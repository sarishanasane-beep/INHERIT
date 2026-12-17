import { useEffect, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { StatusBadge } from "../../components/StatusBadge";
import { apiRequest, refreshQuery } from "../../lib/api";
import type {
  HandoverGrantItem,
  HandoverSummary,
  HandoverVersionItem,
  ProjectMemberItem,
  TaskItem,
} from "../../types/api";
export { OnboardingPanel } from "./OnboardingPanel";

interface Props {
  token: string | null;
  currentUserId: string;
  baseProjectPath: string;
  initialDepartingUserId?: string;
  onError: (msg: string | null) => void;
  onNotice: (msg: string | null) => void;
}

export function HandoversPanel({
  token,
  currentUserId,
  baseProjectPath,
  initialDepartingUserId,
  onError,
  onNotice,
}: Props) {
  const qc = useQueryClient();

  // Initiation state
  const [title, setTitle] = useState("");
  const [departingUserId, setDepartingUserId] = useState(initialDepartingUserId || "");
  const [handoverReason, setHandoverReason] = useState<"leaving_project" | "role_change" | "ownership_transfer">("leaving_project");
  const [transitionDate, setTransitionDate] = useState("");
  const [incomingUserId, setIncomingUserId] = useState("");
  const [reviewerUserId, setReviewerUserId] = useState("");
  const [relevantRespsInput, setRelevantRespsInput] = useState("");
  const [initiatorNotes, setInitiatorNotes] = useState("");

  // Review / Version / Disposition / Transfer / Grant state
  const [selectedHandoverId, setSelectedHandoverId] = useState("");
  const [activeSectionTab, setActiveSectionTab] = useState<
    "context" | "work" | "decisions" | "code" | "gaps"
  >("context");
  const [reviewComment, setReviewComment] = useState("");
  const [approvalReason, setApprovalReason] = useState("");
  const [newVersionSummary, setNewVersionSummary] = useState("");
  const [clarificationNote, setClarificationNote] = useState("");
  const [flaggedClaim, setFlaggedClaim] = useState("");
  const [taskDispositions, setTaskDispositions] = useState<Record<string, string>>({});
  const [taskProposedOwners, setTaskProposedOwners] = useState<Record<string, string>>({});
  const [taskNextActions, setTaskNextActions] = useState<Record<string, string>>({});
  const [taskRationales, setTaskRationales] = useState<Record<string, string>>({});
  const [granteeUserId, setGranteeUserId] = useState("");
  const [grantDays, setGrantDays] = useState(14);
  const [transferTaskId, setTransferTaskId] = useState("");
  const [transferOwnerId, setTransferOwnerId] = useState("");
  const [confirmRevokeGrantId, setConfirmRevokeGrantId] = useState<string | null>(null);

  useEffect(() => {
    if (initialDepartingUserId) {
      setDepartingUserId(initialDepartingUserId);
    }
  }, [initialDepartingUserId]);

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
          handover_reason: handoverReason,
          expected_transition_date: transitionDate ? `${transitionDate}T00:00:00Z` : null,
          incoming_user_id: incomingUserId || null,
          reviewer_user_id: reviewerUserId || null,
          relevant_responsibilities: relevantRespsInput
            .split(",")
            .map((s) => s.trim())
            .filter(Boolean),
          initiator_notes: initiatorNotes.trim(),
        }),
      }),
    onSuccess: async (created) => {
      onError(null);
      onNotice("Handover draft created.");
      setTitle("");
      setRelevantRespsInput("");
      setInitiatorNotes("");
      setSelectedHandoverId(created.id);
      await refreshQuery(qc, ["handovers", baseProjectPath]);
    },
    onError: (err) => onError(err.message),
  });

  const regenerateMut = useMutation({
    mutationFn: () =>
      apiRequest(`${baseProjectPath}/handovers/${selectedHandoverId}/regenerate`, {
        method: "POST",
        token,
      }),
    onSuccess: async () => {
      onError(null);
      onNotice("Handover evidence pack refreshed.");
      await refreshQuery(qc, ["handover-versions", baseProjectPath, selectedHandoverId]);
      await refreshQuery(qc, ["handovers", baseProjectPath]);
    },
    onError: (err) => onError(err.message),
  });

  const createVersionMut = useMutation({
    mutationFn: () => {
      const dispositions = (tasksQuery.data ?? [])
        .filter(
          (t) =>
            Boolean(taskDispositions[t.id]) ||
            Boolean(taskProposedOwners[t.id]) ||
            Boolean(taskNextActions[t.id]?.trim())
        )
        .map((t) => ({
          task_id: t.id,
          disposition: taskDispositions[t.id] || (t.status === "blocked" ? "blocked" : "continue_as_is"),
          rationale: taskRationales[t.id]?.trim() || "Updated during handover draft revision.",
          proposed_owner_user_id: taskProposedOwners[t.id] || null,
          required_next_action: taskNextActions[t.id]?.trim() || "",
        }));
      return apiRequest(`${baseProjectPath}/handovers/${selectedHandoverId}/versions`, {
        method: "POST",
        token,
        body: JSON.stringify({
          change_summary: newVersionSummary.trim() || "Updated task dispositions & handover clarifications",
          notes: clarificationNote.trim() || "Compiled from workspace handover editor.",
          dispositions,
          flagged_claims: flaggedClaim.trim() ? [flaggedClaim.trim()] : [],
          clarifications: clarificationNote.trim() ? [clarificationNote.trim()] : [],
        }),
      });
    },
    onSuccess: async () => {
      onError(null);
      onNotice("New handover version created.");
      setNewVersionSummary("");
      setClarificationNote("");
      setFlaggedClaim("");
      await refreshQuery(qc, ["handover-versions", baseProjectPath, selectedHandoverId]);
      await refreshQuery(qc, ["handovers", baseProjectPath]);
    },
    onError: (err) => onError(err.message),
  });

  const submitReviewMut = useMutation({
    mutationFn: () =>
      apiRequest(`${baseProjectPath}/handovers/${selectedHandoverId}/submit-review`, {
        method: "POST",
        token,
        body: JSON.stringify({ review_notes: reviewComment.trim() }),
      }),
    onSuccess: async () => {
      onError(null);
      onNotice("Handover submitted for review.");
      setReviewComment("");
      await refreshQuery(qc, ["handover-versions", baseProjectPath, selectedHandoverId]);
      await refreshQuery(qc, ["handovers", baseProjectPath]);
    },
    onError: (err) => onError(err.message),
  });

  const requestChangesMut = useMutation({
    mutationFn: () =>
      apiRequest(`${baseProjectPath}/handovers/${selectedHandoverId}/request-changes`, {
        method: "POST",
        token,
        body: JSON.stringify({ review_notes: reviewComment.trim() }),
      }),
    onSuccess: async () => {
      onError(null);
      onNotice("Changes requested on handover draft.");
      setReviewComment("");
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

  const transferOwnershipMut = useMutation({
    mutationFn: (versionId: string) =>
      apiRequest(`${baseProjectPath}/handovers/${selectedHandoverId}/transfer-ownership`, {
        method: "POST",
        token,
        body: JSON.stringify({
          handover_version_id: versionId,
          transfers: [{ task_id: transferTaskId, new_owner_user_id: transferOwnerId }],
          confirm_reassignment: true,
        }),
      }),
    onSuccess: async () => {
      onError(null);
      onNotice("Task ownership transfer confirmed and recorded in Task History.");
      setTransferTaskId("");
      setTransferOwnerId("");
      await refreshQuery(qc, ["handover-versions", baseProjectPath, selectedHandoverId]);
      await refreshQuery(qc, ["tasks", baseProjectPath]);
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
  const latestVersion = versionsQuery.data?.[0];
  const latestSections = (latestVersion?.content?.sections ?? {}) as Record<string, unknown>;

  return (
    <section className="space-y-4">
      <form
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          if (title.trim() && !createHandoverMut.isPending) createHandoverMut.mutate();
        }}
        className="space-y-3 rounded-xl border border-slate-200 bg-white p-4"
      >
        <div className="flex flex-wrap gap-2">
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
          <select
            aria-label="Handover reason"
            value={handoverReason}
            onChange={(e) => setHandoverReason(e.target.value as typeof handoverReason)}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
          >
            <option value="leaving_project">Reason: Leaving project</option>
            <option value="role_change">Reason: Role change</option>
            <option value="ownership_transfer">Reason: Ownership transfer</option>
          </select>
          <input
            aria-label="Expected transition date"
            type="date"
            value={transitionDate}
            onChange={(e) => setTransitionDate(e.target.value)}
            className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
          />
          <select
            aria-label="Optional incoming member"
            value={incomingUserId}
            onChange={(e) => setIncomingUserId(e.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
          >
            <option value="">Incoming member (optional)...</option>
            {members.map((m) => (
              <option key={m.user_id} value={m.user_id}>
                Incoming: {m.display_name} ({m.role})
              </option>
            ))}
          </select>
          <select
            aria-label="Optional reviewer"
            value={reviewerUserId}
            onChange={(e) => setReviewerUserId(e.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
          >
            <option value="">Reviewer (optional)...</option>
            {members.map((m) => (
              <option key={m.user_id} value={m.user_id}>
                Reviewer: {m.display_name}
              </option>
            ))}
          </select>
        </div>

        <div className="flex flex-wrap gap-2">
          <input
            placeholder="New handover title (e.g., Backend Lead Transition)"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            className="min-w-60 flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
          />
          <input
            placeholder="Relevant responsibilities (comma-separated, optional)"
            value={relevantRespsInput}
            onChange={(e) => setRelevantRespsInput(e.target.value)}
            className="min-w-52 flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
          />
          <input
            placeholder="Initiator notes (optional)"
            value={initiatorNotes}
            onChange={(e) => setInitiatorNotes(e.target.value)}
            className="min-w-44 flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
          />
          <button
            type="submit"
            disabled={!title.trim() || createHandoverMut.isPending}
            className="rounded-lg bg-slate-900 px-4 py-1.5 text-sm font-medium text-white disabled:opacity-50"
          >
            Create Handover Draft
          </button>
        </div>
      </form>

      <div className="space-y-3">
        {handoversQuery.isLoading && (
          <div className="h-24 animate-pulse rounded-xl border border-slate-200 bg-white" />
        )}
        {!handoversQuery.isLoading && (handoversQuery.data ?? []).length === 0 && (
          <div className="rounded-xl border border-slate-200 bg-white p-5 text-xs text-slate-600">
            <div className="font-semibold text-slate-800">No handovers created yet</div>
            <p className="mt-1">
              Use the initiation form above (or click &ldquo;Initiate Handover&rdquo; from a Member Knowledge Card) to reconstruct an evidence-backed handover draft.
            </p>
          </div>
        )}
        {(handoversQuery.data ?? []).map((h) => (
          <div key={h.id} className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <div className="text-sm font-semibold text-slate-900">{h.title}</div>
                <div className="text-xs text-slate-500">
                  Version v{h.current_version_number} | Reason: {(h.handover_reason ?? "leaving_project").replaceAll("_", " ")}
                  {h.expected_transition_date ? ` | Target: ${h.expected_transition_date.slice(0, 10)}` : ""}
                </div>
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
                {/* 4-Stage Lifecycle Progress */}
                <div className="grid grid-cols-2 gap-2 text-[11px] sm:grid-cols-4">
                  {[
                    { step: "1. Reconstruct", active: true },
                    {
                      step: "2. Review",
                      active: ["under_review", "changes_requested", "awaiting_project_approval", "approved", "approved_without_departing_member", "published"].includes(h.status),
                    },
                    {
                      step: "3. Approved (Immutable)",
                      active: ["approved", "approved_without_departing_member", "published"].includes(h.status),
                    },
                    {
                      step: "4. Published & Granted",
                      active: h.status === "published",
                    },
                  ].map((st) => (
                    <div
                      key={st.step}
                      className={`rounded border px-2.5 py-1.5 font-medium ${
                        st.active
                          ? "border-slate-900 bg-slate-900 text-white"
                          : "border-slate-200 bg-slate-50 text-slate-500"
                      }`}
                    >
                      {st.step}
                    </div>
                  ))}
                </div>

                {/* 14-Section Intelligence Explorer for Latest Version */}
                {latestVersion && (
                  <div className="space-y-3 rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap gap-1.5">
                        {(
                          [
                            ["context", "1-2 Context & Responsibilities"],
                            ["work", "3-6 Work & Next Actions"],
                            ["decisions", "7-8 Decisions & Questions"],
                            ["code", "9-10 GitHub, Code Map & Docs"],
                            ["gaps", "11-14 Risks, Gaps & Clarifications"],
                          ] as const
                        ).map(([k, lbl]) => (
                          <button
                            key={k}
                            type="button"
                            onClick={() => setActiveSectionTab(k)}
                            className={`rounded border px-2 py-1 text-[11px] font-medium ${
                              activeSectionTab === k
                                ? "border-slate-900 bg-slate-900 text-white"
                                : "border-slate-300 bg-white text-slate-700"
                            }`}
                          >
                            {lbl}
                          </button>
                        ))}
                      </div>
                      <button
                        type="button"
                        disabled={regenerateMut.isPending}
                        onClick={() => regenerateMut.mutate()}
                        className="rounded border border-slate-300 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-800 hover:bg-slate-100"
                      >
                        Regenerate Evidence Pack
                      </button>
                    </div>

                    {latestVersion.approved_without_departing_member && (
                      <div role="note" className="rounded border border-amber-300 bg-amber-50 p-2 text-amber-950">
                        <strong>Disclosure:</strong> Current version approved without departing member participation.
                      </div>
                    )}

                    {activeSectionTab === "context" && (
                      <div className="space-y-2 rounded bg-white p-3">
                        <div>
                          <div className="font-semibold text-slate-800">Project Context</div>
                          <p className="mt-0.5 text-slate-700">
                            {String(latestVersion.content?.project_context ?? "No project context recorded.")}
                          </p>
                        </div>
                        <div>
                          <div className="font-semibold text-slate-800">
                            Responsibilities ({((latestSections["2_departing_member_responsibilities"] as unknown[]) ?? []).length})
                          </div>
                          {((latestSections["2_departing_member_responsibilities"] as Array<Record<string, unknown> | string>) ?? []).length === 0 ? (
                            <p className="mt-0.5 text-slate-500">No responsibilities recorded.</p>
                          ) : (
                            <ul className="mt-1 space-y-1">
                              {((latestSections["2_departing_member_responsibilities"] as Array<Record<string, unknown> | string>) ?? []).map((item, idx) =>
                                typeof item === "string" ? (
                                  <li key={`${item}-${idx}`} className="rounded bg-slate-50 px-2 py-1 text-slate-700">
                                    {item}
                                  </li>
                                ) : (
                                  <li key={idx} className="flex flex-wrap items-center justify-between gap-2 rounded bg-slate-50 px-2 py-1">
                                    <span className="text-slate-800">{String(item.responsibility ?? item.title ?? item.summary ?? "Responsibility")}</span>
                                    {Boolean(item.claim_classification) && (
                                      <StatusBadge value={String(item.claim_classification)} />
                                    )}
                                  </li>
                                )
                              )}
                            </ul>
                          )}
                        </div>
                      </div>
                    )}
                    {activeSectionTab === "work" && (
                      <div className="space-y-2 rounded bg-white p-3">
                        <div className="grid grid-cols-3 gap-2">
                          <div className="rounded bg-slate-50 p-2">
                            <div className="text-[11px] text-slate-500">Completed</div>
                            <div className="font-semibold text-slate-900">
                              {((latestSections["3_work_completed"] as unknown[]) ?? []).length}
                            </div>
                          </div>
                          <div className="rounded bg-slate-50 p-2">
                            <div className="text-[11px] text-slate-500">In Progress</div>
                            <div className="font-semibold text-slate-900">
                              {((latestSections["4_work_in_progress"] as unknown[]) ?? []).length}
                            </div>
                          </div>
                          <div className="rounded bg-slate-50 p-2">
                            <div className="text-[11px] text-slate-500">Blocked</div>
                            <div className="font-semibold text-rose-800">
                              {((latestSections["5_blocked_work"] as unknown[]) ?? []).length}
                            </div>
                          </div>
                        </div>
                        <div>
                          <div className="font-semibold text-slate-800">Recommended Next Actions</div>
                          {((latestSections["6_next_actions"] as Array<Record<string, unknown> | string>) ?? []).length === 0 ? (
                            <p className="mt-0.5 text-slate-500">No explicit next actions recorded.</p>
                          ) : (
                            <ul className="mt-1 space-y-1">
                              {((latestSections["6_next_actions"] as Array<Record<string, unknown> | string>) ?? []).map((act, idx) =>
                                typeof act === "string" ? (
                                  <li key={idx} className="rounded bg-slate-50 px-2 py-1 text-slate-700">{act}</li>
                                ) : (
                                  <li key={idx} className="flex flex-wrap items-center justify-between gap-2 rounded bg-slate-50 px-2 py-1">
                                    <span className="text-slate-800">{String(act.title ?? act.action ?? act.required_next_action ?? "Action")}</span>
                                    {Boolean(act.disposition) && <StatusBadge value={String(act.disposition)} kind="disposition" />}
                                  </li>
                                )
                              )}
                            </ul>
                          )}
                        </div>
                      </div>
                    )}
                    {activeSectionTab === "decisions" && (
                      <div className="space-y-2 rounded bg-white p-3">
                        <div>
                          <div className="font-semibold text-slate-800">Decisions (status preserved)</div>
                          {((latestSections["7_decisions_and_rationale"] as Array<Record<string, unknown> | string>) ?? []).length === 0 ? (
                            <p className="mt-0.5 text-slate-500">No decisions linked to this handover.</p>
                          ) : (
                            <ul className="mt-1 space-y-1">
                              {((latestSections["7_decisions_and_rationale"] as Array<Record<string, unknown> | string>) ?? []).map((dec, idx) =>
                                typeof dec === "string" ? (
                                  <li key={idx} className="rounded bg-slate-50 px-2 py-1 text-slate-700">{dec}</li>
                                ) : (
                                  <li key={idx} className="rounded bg-slate-50 px-2 py-1.5">
                                    <div className="flex flex-wrap items-center justify-between gap-2">
                                      <span className="font-medium text-slate-800">{String(dec.title ?? "Decision")}</span>
                                      {Boolean(dec.status) && <StatusBadge value={String(dec.status)} />}
                                    </div>
                                    {Boolean(dec.rationale) && (
                                      <p className="mt-0.5 text-[11px] text-slate-600">{String(dec.rationale)}</p>
                                    )}
                                  </li>
                                )
                              )}
                            </ul>
                          )}
                        </div>
                        <div>
                          <div className="font-semibold text-slate-800">Open Questions</div>
                          {((latestSections["8_open_questions"] as Array<Record<string, unknown> | string>) ?? []).length === 0 ? (
                            <p className="mt-0.5 text-slate-500">No open questions linked.</p>
                          ) : (
                            <ul className="mt-1 space-y-1">
                              {((latestSections["8_open_questions"] as Array<Record<string, unknown> | string>) ?? []).map((q, idx) =>
                                typeof q === "string" ? (
                                  <li key={idx} className="rounded bg-slate-50 px-2 py-1 text-slate-700">{q}</li>
                                ) : (
                                  <li key={idx} className="flex flex-wrap items-center justify-between gap-2 rounded bg-slate-50 px-2 py-1">
                                    <span className="text-slate-800">{String(q.question ?? q.title ?? "Question")}</span>
                                    {Boolean(q.status) && <StatusBadge value={String(q.status)} />}
                                  </li>
                                )
                              )}
                            </ul>
                          )}
                        </div>
                      </div>
                    )}
                    {activeSectionTab === "code" && (
                      <div className="space-y-2 rounded bg-white p-3">
                        <div>
                          <div className="font-semibold text-slate-800">GitHub &amp; Code Areas</div>
                          {(() => {
                            const codeObj = (latestSections["9_technical_architecture_and_code_areas"] as Record<string, unknown>) ?? {};
                            const comps = (codeObj.owned_components as Array<Record<string, unknown>>) ?? [];
                            const commits = (codeObj.recent_commits as Array<Record<string, unknown>>) ?? [];
                            const prs = (codeObj.pull_requests as Array<Record<string, unknown>>) ?? [];
                            if (comps.length === 0 && commits.length === 0 && prs.length === 0) {
                              return <p className="mt-0.5 text-slate-500">No Code Map components or repository commits linked.</p>;
                            }
                            return (
                              <div className="mt-1 space-y-1.5">
                                {comps.length > 0 && (
                                  <div className="flex flex-wrap gap-1.5">
                                    {comps.map((c, idx) => (
                                      <span key={idx} className="rounded border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] text-slate-800">
                                        {String(c.name ?? "Component")} {c.repo_path ? `(${String(c.repo_path)})` : ""}
                                      </span>
                                    ))}
                                  </div>
                                )}
                                {(commits.length > 0 || prs.length > 0) && (
                                  <div className="text-[11px] text-slate-600">
                                    Linked repository activity: {commits.length} commit(s), {prs.length} pull request(s).
                                  </div>
                                )}
                              </div>
                            );
                          })()}
                        </div>
                        <div>
                          <div className="font-semibold text-slate-800">Relevant Docs &amp; Sources</div>
                          {((latestSections["10_relevant_documents_and_resources"] as Array<Record<string, unknown> | string>) ?? []).length === 0 ? (
                            <p className="mt-0.5 text-slate-500">No clean documents or source records linked.</p>
                          ) : (
                            <ul className="mt-1 space-y-1">
                              {((latestSections["10_relevant_documents_and_resources"] as Array<Record<string, unknown> | string>) ?? []).map((doc, idx) =>
                                typeof doc === "string" ? (
                                  <li key={idx} className="rounded bg-slate-50 px-2 py-1 text-slate-700">{doc}</li>
                                ) : (
                                  <li key={idx} className="flex flex-wrap items-center justify-between gap-2 rounded bg-slate-50 px-2 py-1">
                                    <span className="text-slate-800">{String(doc.title ?? "Document")}</span>
                                    {Boolean(doc.source_type ?? doc.document_type) && (
                                      <StatusBadge value={String(doc.source_type ?? doc.document_type)} />
                                    )}
                                  </li>
                                )
                              )}
                            </ul>
                          )}
                        </div>
                      </div>
                    )}
                    {activeSectionTab === "gaps" && (
                      <div className="space-y-2 rounded bg-white p-3">
                        <div>
                          <div className="font-semibold text-slate-800">Dependencies &amp; Risks</div>
                          {((latestSections["11_dependencies_and_risks"] as Array<Record<string, unknown> | string>) ?? []).length === 0 ? (
                            <p className="mt-0.5 text-slate-500">No explicit dependency risks recorded.</p>
                          ) : (
                            <ul className="mt-1 list-disc space-y-0.5 pl-4 text-slate-700">
                              {((latestSections["11_dependencies_and_risks"] as Array<Record<string, unknown> | string>) ?? []).map((r, idx) => (
                                <li key={idx}>{typeof r === "string" ? r : String(r.summary ?? r.title ?? r.risk ?? "Risk item")}</li>
                              ))}
                            </ul>
                          )}
                        </div>
                        <div>
                          <div className="font-semibold text-slate-800">Knowledge Gaps</div>
                          {((latestSections["12_knowledge_gaps"] as Array<Record<string, unknown> | string>) ?? []).length === 0 ? (
                            <p className="mt-0.5 text-slate-500">No knowledge gaps flagged.</p>
                          ) : (
                            <ul className="mt-1 list-disc space-y-0.5 pl-4 text-amber-900">
                              {((latestSections["12_knowledge_gaps"] as Array<Record<string, unknown> | string>) ?? []).map((g, idx) => (
                                <li key={idx}>{typeof g === "string" ? g : String(g.gap ?? g.description ?? g.title ?? "Knowledge gap")}</li>
                              ))}
                            </ul>
                          )}
                        </div>
                        <div>
                          <div className="font-semibold text-slate-800">Incoming Priorities &amp; Items Requiring Clarification</div>
                          <div className="mt-1 grid gap-2 sm:grid-cols-2">
                            <div className="rounded bg-slate-50 p-2">
                              <div className="font-medium text-slate-700">Priorities</div>
                              <ul className="mt-1 list-disc space-y-0.5 pl-4 text-slate-600">
                                {((latestSections["13_recommended_incoming_priorities"] as Array<Record<string, unknown> | string>) ?? []).map((p, idx) => (
                                  <li key={idx}>{typeof p === "string" ? p : String(p.title ?? p.priority ?? "Priority")}</li>
                                ))}
                              </ul>
                            </div>
                            <div className="rounded bg-slate-50 p-2">
                              <div className="font-medium text-slate-700">Human Clarifications</div>
                              <ul className="mt-1 list-disc space-y-0.5 pl-4 text-slate-600">
                                {((latestSections["14_items_requiring_human_clarification"] as Array<Record<string, unknown> | string>) ?? []).map((c, idx) => (
                                  <li key={idx}>{typeof c === "string" ? c : String(c.question ?? c.note ?? c.title ?? "Clarification")}</li>
                                ))}
                              </ul>
                            </div>
                          </div>
                        </div>
                      </div>
                    )}
                  </div>
                )}

                {/* Create revised version with explicit task dispositions & proposed owners */}
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    createVersionMut.mutate();
                  }}
                  className="space-y-2 rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs"
                >
                  <div className="font-semibold text-slate-800">Create New Version, Correct Content &amp; Set Dispositions</div>
                  {(tasksQuery.data ?? []).map((t) => (
                    <div key={t.id} className="grid gap-1.5 rounded border border-slate-200 bg-white p-2 sm:grid-cols-5">
                      <span className="truncate font-medium text-slate-800">{t.title}</span>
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
                      <select
                        aria-label={`Proposed owner for ${t.title}`}
                        value={taskProposedOwners[t.id] ?? ""}
                        onChange={(e) =>
                          setTaskProposedOwners((prev) => ({ ...prev, [t.id]: e.target.value }))
                        }
                        className="rounded border border-slate-300 bg-white px-2 py-0.5 text-xs"
                      >
                        <option value="">Proposed owner...</option>
                        {members.map((m) => (
                          <option key={m.user_id} value={m.user_id}>
                            {m.display_name}
                          </option>
                        ))}
                      </select>
                      <input
                        aria-label={`Next action for ${t.title}`}
                        placeholder="Required next action..."
                        value={taskNextActions[t.id] ?? ""}
                        onChange={(e) =>
                          setTaskNextActions((prev) => ({ ...prev, [t.id]: e.target.value }))
                        }
                        className="rounded border border-slate-300 px-2 py-0.5 text-xs"
                      />
                      <input
                        aria-label={`Rationale for ${t.title}`}
                        placeholder="Rationale (optional)..."
                        value={taskRationales[t.id] ?? ""}
                        onChange={(e) =>
                          setTaskRationales((prev) => ({ ...prev, [t.id]: e.target.value }))
                        }
                        className="rounded border border-slate-300 px-2 py-0.5 text-xs"
                      />
                    </div>
                  ))}
                  <div className="grid gap-2 sm:grid-cols-2">
                    <input
                      placeholder="Add correction / clarification note..."
                      value={clarificationNote}
                      onChange={(e) => setClarificationNote(e.target.value)}
                      className="rounded border border-slate-300 bg-white px-2.5 py-1 text-xs"
                    />
                    <input
                      placeholder="Flag unsupported claim (optional)..."
                      value={flaggedClaim}
                      onChange={(e) => setFlaggedClaim(e.target.value)}
                      className="rounded border border-slate-300 bg-white px-2.5 py-1 text-xs"
                    />
                  </div>
                  <div className="flex gap-2 pt-1">
                    <input
                      placeholder="Change summary for new version"
                      value={newVersionSummary}
                      onChange={(e) => setNewVersionSummary(e.target.value)}
                      className="flex-1 rounded border border-slate-300 bg-white px-2.5 py-1 text-xs"
                    />
                    <button
                      type="submit"
                      disabled={createVersionMut.isPending}
                      className="rounded border border-slate-300 bg-white px-3 py-1 font-medium text-slate-800 hover:bg-slate-100"
                    >
                      Save New Version
                    </button>
                  </div>
                </form>

                {/* Review Submission & Change Requests */}
                {latestVersion && !latestVersion.is_immutable && (
                  <div className="flex flex-wrap items-center gap-2 rounded-lg border border-slate-200 bg-white p-3 text-xs">
                    <input
                      placeholder="Review notes or requested changes explanation..."
                      value={reviewComment}
                      onChange={(e) => setReviewComment(e.target.value)}
                      className="min-w-52 flex-1 rounded border border-slate-300 px-2.5 py-1"
                    />
                    <button
                      type="button"
                      disabled={submitReviewMut.isPending}
                      onClick={() => submitReviewMut.mutate()}
                      className="rounded border border-slate-300 bg-slate-50 px-2.5 py-1 font-medium text-slate-800"
                    >
                      Submit for Review
                    </button>
                    <button
                      type="button"
                      disabled={!reviewComment.trim() || requestChangesMut.isPending}
                      onClick={() => requestChangesMut.mutate()}
                      className="rounded border border-rose-300 bg-rose-50 px-2.5 py-1 font-medium text-rose-800 disabled:opacity-50"
                    >
                      Request Changes
                    </button>
                  </div>
                )}

                {/* Versions List */}
                {versionsQuery.data.map((ver) => (
                  <div key={ver.id} className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-semibold text-slate-800">
                        v{ver.version_number} — {ver.change_summary}{" "}
                        {ver.is_immutable ? "(Immutable)" : "(Editable Draft)"}
                      </span>
                      <StatusBadge value={ver.status} />
                    </div>
                    {ver.review_notes && (
                      <div className="mt-1 rounded border border-rose-200 bg-rose-50 px-2 py-1 text-[11px] text-rose-900">
                        Review note: {ver.review_notes}
                      </div>
                    )}
                    {ver.items.length > 0 && (
                      <div className="mt-2 flex flex-wrap gap-1.5">
                        {ver.items.map((it) => (
                          <StatusBadge key={it.id} value={it.disposition} kind="disposition" />
                        ))}
                      </div>
                    )}
                    {ver.approvals.length > 0 && (
                      <div className="mt-2 text-[11px] text-slate-600">
                        Approvals: {ver.approvals.map((a) => `${a.approval_type} (${a.reason})`).join("; ")}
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

                    {(ver.status === "approved" ||
                      ver.status === "approved_without_departing_member" ||
                      ver.status === "published") && (
                      <div className="mt-3 space-y-2 border-t border-slate-200 pt-2">
                        {/* Explicit Task Ownership Confirmation */}
                        <div className="flex flex-wrap items-center gap-2">
                          <select
                            aria-label={`Transfer task for v${ver.version_number}`}
                            value={transferTaskId}
                            onChange={(e) => setTransferTaskId(e.target.value)}
                            className="rounded border border-slate-300 bg-white px-2 py-1 text-xs"
                          >
                            <option value="">Select task to transfer owner...</option>
                            {(tasksQuery.data ?? []).map((t) => (
                              <option key={t.id} value={t.id}>
                                {t.title} ({t.status})
                              </option>
                            ))}
                          </select>
                          <select
                            aria-label={`Confirm new task owner for v${ver.version_number}`}
                            value={transferOwnerId}
                            onChange={(e) => setTransferOwnerId(e.target.value)}
                            className="rounded border border-slate-300 bg-white px-2 py-1 text-xs"
                          >
                            <option value="">Select confirmed new owner...</option>
                            {members.map((m) => (
                              <option key={m.user_id} value={m.user_id}>
                                {m.display_name} ({m.role})
                              </option>
                            ))}
                          </select>
                          <button
                            type="button"
                            disabled={!transferTaskId || !transferOwnerId || transferOwnershipMut.isPending}
                            onClick={() => transferOwnershipMut.mutate(ver.id)}
                            className="rounded border border-slate-900 bg-white px-2.5 py-1 text-xs font-medium text-slate-900 disabled:opacity-50"
                          >
                            Confirm &amp; Transfer Task Ownership
                          </button>
                        </div>

                        {/* Publish & Grant Scoped Access */}
                        <div className="flex flex-wrap items-center gap-2">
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
                            max={90}
                            value={grantDays}
                            onChange={(e) => setGrantDays(Number(e.target.value) || 14)}
                            className="w-20 rounded border border-slate-300 bg-white px-2 py-1 text-xs"
                          />
                          <button
                            type="button"
                            disabled={!granteeUserId || publishGrantMut.isPending}
                            onClick={() => publishGrantMut.mutate(ver.id)}
                            className="rounded bg-emerald-700 px-3 py-1 text-xs font-medium text-white disabled:opacity-50"
                          >
                            Publish &amp; Grant Access
                          </button>
                        </div>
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
                        ) : confirmRevokeGrantId === g.id ? (
                          <div className="flex items-center gap-1.5">
                            <button
                              type="button"
                              onClick={() => {
                                revokeGrantMut.mutate(g.id);
                                setConfirmRevokeGrantId(null);
                              }}
                              className="rounded bg-rose-700 px-2 py-0.5 text-xs font-medium text-white"
                            >
                              Confirm Revoke
                            </button>
                            <button
                              type="button"
                              onClick={() => setConfirmRevokeGrantId(null)}
                              className="rounded border border-slate-300 bg-white px-2 py-0.5 text-xs text-slate-700"
                            >
                              Cancel
                            </button>
                          </div>
                        ) : (
                          <button
                            type="button"
                            onClick={() => setConfirmRevokeGrantId(g.id)}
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
