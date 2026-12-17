import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { StatusBadge } from "../../components/StatusBadge";
import { apiRequest, refreshQuery } from "../../lib/api";
import type {
  AssistantCitation,
  AssistantCitationDetail,
  HandoverAskResponse,
  HandoverSummary,
  OnboardingData,
} from "../../types/api";

interface Props {
  token: string | null;
  currentUserId: string;
  baseProjectPath: string;
  viewerRole?: string;
  onError: (msg: string | null) => void;
  onNotice: (msg: string | null) => void;
}

const ONBOARDING_STARTER_PROMPTS = [
  "Why was this architecture chosen?",
  "What is blocking active tasks right now?",
  "Which files or Code Map components are most critical?",
  "What was the next planned action for handed-over tasks?",
];

export function OnboardingPanel({
  token,
  baseProjectPath,
  viewerRole = "member",
  onError,
  onNotice,
}: Props) {
  const qc = useQueryClient();
  const [selectedHandoverId, setSelectedHandoverId] = useState("");
  const [ackNotes, setAckNotes] = useState("");
  const [showRawSnapshot, setShowRawSnapshot] = useState(false);

  // Admin adjustment form
  const [showAdjuster, setShowAdjuster] = useState(false);
  const [day1FocusInput, setDay1FocusInput] = useState("");
  const [week1FocusInput, setWeek1FocusInput] = useState("");
  const [checkpointsInput, setCheckpointsInput] = useState("");
  const [adjustNotes, setAdjustNotes] = useState("");

  // "Ask the Previous Owner" scoped Q&A state
  const [qaQuestion, setQaQuestion] = useState("");
  const [qaConversationId, setQaConversationId] = useState<string | null>(null);
  const [qaTurns, setQaTurns] = useState<HandoverAskResponse[]>([]);
  const [selectedCitation, setSelectedCitation] = useState<{
    conversationId: string;
    citation: AssistantCitation;
  } | null>(null);

  const isAdmin = viewerRole === "project_owner" || viewerRole === "project_admin";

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

  const citationDetailQuery = useQuery({
    queryKey: [
      "handover-citation-detail",
      baseProjectPath,
      activeHandoverId,
      selectedCitation?.conversationId,
      selectedCitation?.citation.record_id,
    ],
    enabled: Boolean(baseProjectPath && activeHandoverId && selectedCitation),
    queryFn: () =>
      apiRequest<AssistantCitationDetail>(
        `${baseProjectPath}/handovers/${activeHandoverId}/conversations/${selectedCitation!.conversationId}/citations/${selectedCitation!.citation.record_id}`,
        { token }
      ),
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

  const adjustMut = useMutation({
    mutationFn: () =>
      apiRequest(`${baseProjectPath}/handovers/${activeHandoverId}/onboarding`, {
        method: "PATCH",
        token,
        body: JSON.stringify({
          day_1_focus: day1FocusInput.split("\n").map((s) => s.trim()).filter(Boolean),
          week_1_focus: week1FocusInput.split("\n").map((s) => s.trim()).filter(Boolean),
          checkpoints: checkpointsInput.split("\n").map((s) => s.trim()).filter(Boolean),
          notes: adjustNotes.trim(),
        }),
      }),
    onSuccess: async () => {
      onError(null);
      onNotice("Onboarding plan focus updated.");
      setShowAdjuster(false);
      await refreshQuery(qc, ["onboarding", baseProjectPath, activeHandoverId]);
    },
    onError: (err) => onError(err.message),
  });

  const askMut = useMutation({
    mutationFn: (q: string) =>
      apiRequest<HandoverAskResponse>(`${baseProjectPath}/handovers/${activeHandoverId}/ask`, {
        method: "POST",
        token,
        body: JSON.stringify({
          question: q,
          conversation_id: qaConversationId,
        }),
      }),
    onSuccess: (res) => {
      onError(null);
      setQaQuestion("");
      setQaConversationId(res.conversation_id);
      setQaTurns((prev) => [...prev, res]);
    },
    onError: (err) => onError(err.message),
  });

  const escalateQuestionMut = useMutation({
    mutationFn: (qText: string) =>
      apiRequest(`${baseProjectPath}/handovers/${activeHandoverId}/questions`, {
        method: "POST",
        token,
        body: JSON.stringify({
          question: qText,
          description: "Escalated from incoming-member handover Q&A due to insufficient recorded evidence.",
          priority: "high",
        }),
      }),
    onSuccess: () => {
      onError(null);
      onNotice("Unanswered question logged to Open Questions for project team resolution.");
    },
    onError: (err) => onError(err.message),
  });

  const data = onboardingQuery.data;

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white p-4">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs font-semibold text-slate-700">Available Published Handovers:</span>
          <select
            aria-label="Select onboarding handover"
            value={activeHandoverId}
            onChange={(e) => {
              setSelectedHandoverId(e.target.value);
              setQaTurns([]);
              setQaConversationId(null);
              setSelectedCitation(null);
            }}
            className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs"
          >
            {(handoversQuery.data ?? []).map((h) => (
              <option key={h.id} value={h.id}>
                {h.title} ({h.status})
              </option>
            ))}
          </select>
        </div>
        {isAdmin && data && (
          <button
            type="button"
            onClick={() => setShowAdjuster((v) => !v)}
            className="rounded border border-slate-300 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100"
          >
            {showAdjuster ? "Close Plan Adjustments" : "Adjust Onboarding Plan"}
          </button>
        )}
      </div>

      {(handoversQuery.isLoading || (Boolean(activeHandoverId) && onboardingQuery.isLoading)) && (
        <div className="space-y-3" aria-busy="true" aria-label="Loading onboarding package">
          <div className="h-20 animate-pulse rounded-xl border border-slate-200 bg-white" />
          <div className="h-44 animate-pulse rounded-xl border border-slate-200 bg-white" />
        </div>
      )}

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

      {data && (
        <div className="space-y-5 rounded-xl border border-slate-200 bg-white p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-base font-semibold text-slate-900">
                Incoming Member Onboarding Package (v{data.version_number})
              </h3>
              <p className="text-xs text-slate-500">
                Personalized for role: <strong>{data.day_1_plan?.personalized_for_role ?? viewerRole}</strong>
              </p>
            </div>
            <div className="flex items-center gap-2">
              {data.access_grant?.is_temporary && data.access_grant.expires_at && (
                <span className="rounded border border-sky-200 bg-sky-50 px-2 py-0.5 text-[11px] text-sky-900">
                  Temporary scoped access expires {new Date(data.access_grant.expires_at).toLocaleDateString()}
                </span>
              )}
              <StatusBadge value="published" />
            </div>
          </div>

          {data.approved_without_departing_member && data.approval_disclosure && (
            <div role="note" className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-xs text-amber-950">
              <strong>Approval Disclosure:</strong> {data.approval_disclosure}
            </div>
          )}

          {data.access_grant?.scope && (
            <div className="flex flex-wrap items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-[11px]">
              <span className="font-semibold text-slate-700">Granted Scope:</span>
              {(["handover_overview", "tasks", "decisions", "documents", "github", "assistant_qna"] as const).map((key) => {
                const enabled = data.access_grant?.scope?.[key] ?? true;
                return (
                  <span
                    key={key}
                    className={`rounded border px-2 py-0.5 font-medium ${
                      enabled
                        ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                        : "border-slate-200 bg-white text-slate-400 line-through"
                    }`}
                  >
                    {key.replaceAll("_", " ")}
                  </span>
                );
              })}
              <span className="rounded border border-slate-300 bg-white px-2 py-0.5 font-medium text-slate-600">
                private AI excluded
              </span>
            </div>
          )}

          {showAdjuster && (
            <form
              onSubmit={(e: FormEvent) => {
                e.preventDefault();
                if (!adjustMut.isPending) adjustMut.mutate();
              }}
              className="space-y-2 rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs"
            >
              <div className="font-semibold text-slate-800">
                Adjust Onboarding Focus (preserves immutable approved handover snapshot)
              </div>
              <textarea
                aria-label="Day 1 focus items"
                placeholder="Day 1 priority focus lines (one per line)"
                value={day1FocusInput}
                onChange={(e) => setDay1FocusInput(e.target.value)}
                rows={2}
                className="w-full rounded border border-slate-300 bg-white p-2"
              />
              <textarea
                aria-label="Week 1 focus items"
                placeholder="Week 1 priority focus lines (one per line)"
                value={week1FocusInput}
                onChange={(e) => setWeek1FocusInput(e.target.value)}
                rows={2}
                className="w-full rounded border border-slate-300 bg-white p-2"
              />
              <textarea
                aria-label="Suggested checkpoints"
                placeholder="Suggested checkpoints (one per line)"
                value={checkpointsInput}
                onChange={(e) => setCheckpointsInput(e.target.value)}
                rows={2}
                className="w-full rounded border border-slate-300 bg-white p-2"
              />
              <input
                placeholder="Adjustment note..."
                value={adjustNotes}
                onChange={(e) => setAdjustNotes(e.target.value)}
                className="w-full rounded border border-slate-300 bg-white px-2.5 py-1"
              />
              <button
                type="submit"
                disabled={adjustMut.isPending}
                className="rounded bg-slate-900 px-3 py-1 font-medium text-white disabled:opacity-50"
              >
                Save Onboarding Adjustments
              </button>
            </form>
          )}

          {/* Day 1 Plan */}
          {data.day_1_plan && (
            <div className="space-y-3 rounded-lg border border-slate-200 bg-slate-50 p-4 text-xs">
              <div className="text-sm font-semibold text-slate-900">Day 1 Onboarding Plan</div>
              {(data.day_1_plan.adjusted_focus ?? []).length > 0 && (
                <div className="rounded border border-sky-200 bg-white p-2">
                  <div className="font-semibold text-sky-900">Custom Day 1 Focus:</div>
                  <ul className="mt-1 list-disc pl-4">
                    {data.day_1_plan.adjusted_focus!.map((f) => (
                      <li key={f}>{f}</li>
                    ))}
                  </ul>
                </div>
              )}
              <div className="grid gap-3 md:grid-cols-2">
                <div className="rounded border border-slate-200 bg-white p-3">
                  <div className="font-semibold text-slate-800">Important Documentation</div>
                  {(data.day_1_plan.important_documentation ?? []).length === 0 ? (
                    <p className="mt-1 text-slate-500">No verified documents linked yet.</p>
                  ) : (
                    <ul className="mt-1 space-y-1">
                      {data.day_1_plan.important_documentation!.map((d) => (
                        <li key={d.document_id}>
                          <strong>{d.title}</strong> — <span className="text-slate-500">{d.why_it_matters}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
                <div className="rounded border border-slate-200 bg-white p-3">
                  <div className="font-semibold text-slate-800">Immediate Blockers &amp; Unanswered Questions</div>
                  {(data.day_1_plan.immediate_blockers ?? []).map((b) => (
                    <div key={b.task_id} className="mt-1 text-rose-800">
                      Blocked: {b.title}
                    </div>
                  ))}
                  {(data.day_1_plan.important_unanswered_questions ?? []).map((q) => (
                    <div key={q.id} className="mt-1 text-amber-900">
                      Open Q: {q.question}
                    </div>
                  ))}
                  {(data.day_1_plan.immediate_blockers ?? []).length === 0 &&
                    (data.day_1_plan.important_unanswered_questions ?? []).length === 0 && (
                      <p className="mt-1 text-slate-500">No immediate blockers recorded.</p>
                    )}
                </div>
                <div className="rounded border border-slate-200 bg-white p-3">
                  <div className="font-semibold text-slate-800">Repositories &amp; Critical Code Areas</div>
                  <div className="mt-1 text-slate-600">
                    Repos: {(data.day_1_plan.relevant_repositories ?? []).map((r) => r.full_name).join(", ") || "None connected"}
                  </div>
                  <div className="mt-1 text-slate-600">
                    Components: {(data.day_1_plan.critical_code_areas ?? []).map((c) => c.name).join(", ") || "None recorded"}
                  </div>
                </div>
                <div className="rounded border border-slate-200 bg-white p-3">
                  <div className="font-semibold text-slate-800">People to Coordinate With</div>
                  <ul className="mt-1 space-y-0.5 text-slate-600">
                    {(data.day_1_plan.coordination_contacts ?? []).map((c) => (
                      <li key={c.user_id}>
                        {c.display_name} ({c.role})
                      </li>
                    ))}
                  </ul>
                </div>
              </div>
            </div>
          )}

          {/* Week 1 Plan */}
          {data.week_1_plan && (
            <div className="space-y-3 rounded-lg border border-slate-200 bg-slate-50 p-4 text-xs">
              <div className="text-sm font-semibold text-slate-900">Week 1 Prioritized Plan</div>
              {(data.week_1_plan.tasks_to_continue ?? []).length > 0 && (
                <div className="space-y-1.5">
                  <div className="font-semibold text-slate-800">Tasks to Understand &amp; Continue</div>
                  {data.week_1_plan.tasks_to_continue!.map((t, idx) => (
                    <div key={String(t.task_id ?? idx)} className="rounded border border-slate-200 bg-white p-2.5">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-medium text-slate-900">{String(t.title ?? "Task")}</span>
                        <StatusBadge value={String(t.disposition ?? "continue_as_is")} kind="disposition" />
                      </div>
                      <div className="mt-1 text-slate-600">{String(t.why_it_matters ?? "")}</div>
                      <div className="mt-0.5 text-[11px] text-slate-500">
                        Next step: {String(t.required_next_action ?? "")}
                      </div>
                    </div>
                  ))}
                </div>
              )}
              {(data.week_1_plan.suggested_checkpoints ?? []).length > 0 && (
                <div>
                  <div className="font-semibold text-slate-800">Suggested Checkpoints</div>
                  <ul className="mt-1 list-disc pl-4 text-slate-700">
                    {data.week_1_plan.suggested_checkpoints!.map((cp) => (
                      <li key={cp}>{cp}</li>
                    ))}
                  </ul>
                </div>
              )}
              {data.week_1_plan.deadline_policy && (
                <p className="text-[11px] text-slate-500">{data.week_1_plan.deadline_policy}</p>
              )}
            </div>
          )}

          {(data.task_dispositions ?? []).length > 0 && (
            <div className="space-y-2">
              <div className="text-xs font-semibold text-slate-700">Task Dispositions</div>
              {data.task_dispositions.map((it) => (
                <div
                  key={it.task_id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-100 bg-slate-50 p-2.5 text-xs"
                >
                  <div>
                    <span>
                      Task {it.task_id} ({it.task_status_snapshot})
                    </span>
                    {it.ownership_confirmed && (
                      <span className="ml-2 rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] text-emerald-800">
                        ownership transferred
                      </span>
                    )}
                  </div>
                  <StatusBadge value={it.disposition} kind="disposition" />
                </div>
              ))}
            </div>
          )}

          {(data.starter_plan ?? []).length > 0 && (
            <div className="space-y-1.5">
              <div className="text-xs font-semibold text-slate-700">Onboarding Starter Plan</div>
              {data.starter_plan.map((step) => (
                <div key={step.day} className="rounded bg-slate-50 px-2.5 py-1.5 text-xs text-slate-700">
                  <strong>{step.day}:</strong> {step.focus}
                </div>
              ))}
            </div>
          )}

          {/* Ask the Previous Owner (Evidence-Grounded Handover Q&A) */}
          <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-4 text-xs">
            <div>
              <h4 className="text-sm font-semibold text-slate-900">Ask About This Handover (Ask the Previous Owner)</h4>
              <p className="text-[11px] text-slate-600">
                Answers are generated strictly from permitted handover and project evidence — not live personal messages or private AI notes.
              </p>
            </div>
            <div className="flex flex-wrap gap-1.5">
              {ONBOARDING_STARTER_PROMPTS.map((sp) => (
                <button
                  key={sp}
                  type="button"
                  onClick={() => setQaQuestion(sp)}
                  className="rounded-full border border-slate-300 bg-white px-2.5 py-1 text-[11px] text-slate-700 hover:bg-slate-100"
                >
                  {sp}
                </button>
              ))}
            </div>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                if (qaQuestion.trim() && !askMut.isPending) {
                  askMut.mutate(qaQuestion.trim());
                }
              }}
              className="flex gap-2"
            >
              <input
                aria-label="Ask a handover question"
                placeholder="Ask why a decision was made, what blocks a task, or which files matter..."
                value={qaQuestion}
                onChange={(e) => setQaQuestion(e.target.value)}
                className="flex-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs"
              />
              <button
                type="submit"
                disabled={!qaQuestion.trim() || askMut.isPending}
                className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50"
              >
                {askMut.isPending ? "Checking Evidence..." : "Ask Handover Q&A"}
              </button>
            </form>

            {qaTurns.map((turn) => (
              <div key={turn.message_id} className="space-y-2 rounded-lg border border-slate-200 bg-white p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <StatusBadge value={turn.uncertainty_classification} />
                  <span className="text-[10px] text-slate-500">{turn.speaker_disclosure}</span>
                </div>
                <p className="whitespace-pre-wrap text-slate-800">{turn.answer}</p>
                {turn.citations.length > 0 && (
                  <div className="flex flex-wrap gap-1.5">
                    {turn.citations.map((cit) => (
                      <button
                        key={cit.record_id}
                        type="button"
                        onClick={() =>
                          setSelectedCitation({ conversationId: turn.conversation_id, citation: cit })
                        }
                        className="rounded border border-slate-300 bg-slate-50 px-2 py-0.5 text-[11px] text-slate-700 hover:bg-slate-100"
                      >
                        [{cit.record_type}] {cit.title}
                      </button>
                    ))}
                  </div>
                )}
                {turn.abstained && turn.escalation_question_suggestion && (
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded border border-amber-200 bg-amber-50 p-2">
                    <span className="text-[11px] text-amber-900">
                      Information was not recorded in permitted sources.
                    </span>
                    <button
                      type="button"
                      disabled={escalateQuestionMut.isPending}
                      onClick={() => escalateQuestionMut.mutate(turn.escalation_question_suggestion!)}
                      className="rounded border border-amber-400 bg-white px-2.5 py-0.5 text-[11px] font-medium text-amber-950"
                    >
                      Log as Open Question
                    </button>
                  </div>
                )}
              </div>
            ))}

            {selectedCitation && citationDetailQuery.data && (
              <div className="rounded-lg border border-slate-300 bg-white p-3">
                <div className="flex items-center justify-between">
                  <div className="font-semibold text-slate-900">
                    Inspecting Source: {citationDetailQuery.data.source_title ?? citationDetailQuery.data.title}
                  </div>
                  <button
                    type="button"
                    onClick={() => setSelectedCitation(null)}
                    className="text-[11px] text-slate-500 underline"
                  >
                    Close Source
                  </button>
                </div>
                <pre className="mt-2 max-h-40 overflow-auto whitespace-pre-wrap rounded bg-slate-50 p-2 text-[11px] text-slate-700">
                  {citationDetailQuery.data.chunk_content || citationDetailQuery.data.source_content}
                </pre>
              </div>
            )}
          </div>

          <div>
            <button
              type="button"
              onClick={() => setShowRawSnapshot((v) => !v)}
              className="text-xs font-medium text-slate-600 underline"
            >
              {showRawSnapshot ? "Hide Raw Handover Snapshot JSON" : "Inspect Raw Handover Snapshot JSON"}
            </button>
            {showRawSnapshot && (
              <pre className="mt-2 max-h-64 overflow-auto rounded-lg border border-slate-100 bg-slate-50 p-3 text-[11px] text-slate-700">
                {JSON.stringify(data.content, null, 2)}
              </pre>
            )}
          </div>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              ackMut.mutate(data.version_id);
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
              disabled={ackMut.isPending}
              className="rounded-lg bg-slate-900 px-4 py-1.5 text-xs font-medium text-white disabled:opacity-50"
            >
              Acknowledge Handover
            </button>
          </form>

          {data.acknowledged && (
            <div className="text-xs font-medium text-emerald-700">
              Handover receipt status: Acknowledged
            </div>
          )}
        </div>
      )}
    </section>
  );
}
