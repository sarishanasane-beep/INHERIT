import { useEffect, useMemo, useState, type FormEvent, type KeyboardEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BookOpen, ChevronDown, ChevronRight, FileText, Send } from "lucide-react";
import { StatusBadge } from "../../components/StatusBadge";
import { apiRequest } from "../../lib/api";
import type {
  AssistantCitation,
  AssistantCitationDetail,
  AssistantClaimItem,
  ConversationItem,
  MessageItem,
} from "../../types/api";

interface Props {
  token: string | null;
  baseProjectPath: string;
  onError: (msg: string | null) => void;
  onNotice: (msg: string | null) => void;
  onNavigateTab?: (tab: "documents" | "knowledge" | "github") => void;
}

const SAMPLE_PROMPTS = [
  "What has been built and what is the tech stack?",
  "Why was a technical decision made or superseded?",
  "Which tasks are blocked or unfinished?",
  "What are the unresolved questions and risks?",
  "What should a new member understand first?",
  "What changed in authentication or security recently?",
  "Which pull requests modified database migrations?",
  "Which files have no associated documentation?",
];

const UNCERTAINTY_DISPLAY: Record<string, string> = {
  directly_supported: "Supported by project evidence",
  partially_supported: "Partially supported",
  conflicting_evidence: "Conflicting records",
  insufficient_evidence: "Insufficient evidence",
  ai_generated_interpretation: "AI interpretation requiring confirmation",
};

function makeIdempotencyKey(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return `ask-${crypto.randomUUID()}`;
  }
  return `ask-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

export function AssistantPanel({ token, baseProjectPath, onError, onNotice, onNavigateTab }: Props) {
  const qc = useQueryClient();
  const storageKey = `inherit_assistant_convo_${baseProjectPath}`;

  const [question, setQuestion] = useState("");
  const [draftIdemKey, setDraftIdemKey] = useState<string>(() => makeIdempotencyKey());
  const [lastFailedQuestion, setLastFailedQuestion] = useState<string | null>(null);
  const [activeConversationId, setActiveConversationId] = useState<string>(() =>
    baseProjectPath ? sessionStorage.getItem(storageKey) || "" : ""
  );
  const [expandedCitation, setExpandedCitation] = useState<{
    messageId: string;
    citation: AssistantCitation;
  } | null>(null);
  const [showClaimsForMessage, setShowClaimsForMessage] = useState<Record<string, boolean>>({});
  const [latestReply, setLatestReply] = useState<{
    message_id: string;
    answer: string;
    uncertainty_note?: string | null;
    uncertainty_classification?: string | null;
    uncertainty_label?: string | null;
    abstained?: boolean;
    claims?: AssistantClaimItem[];
    follow_up_questions?: string[];
    citations: AssistantCitation[];
  } | null>(null);

  useEffect(() => {
    if (!baseProjectPath) return;
    const saved = sessionStorage.getItem(storageKey) || "";
    setActiveConversationId(saved);
    setQuestion("");
    setDraftIdemKey(makeIdempotencyKey());
    setLastFailedQuestion(null);
    setShowClaimsForMessage({});
    setLatestReply(null);
    setExpandedCitation(null);
  }, [baseProjectPath, storageKey]);

  function selectConversation(id: string) {
    setActiveConversationId(id);
    setLatestReply(null);
    setExpandedCitation(null);
    if (baseProjectPath) {
      if (id) {
        sessionStorage.setItem(storageKey, id);
      } else {
        sessionStorage.removeItem(storageKey);
      }
    }
  }

  const convosQuery = useQuery({
    queryKey: ["assistant-convos", baseProjectPath],
    enabled: Boolean(baseProjectPath),
    queryFn: () =>
      apiRequest<ConversationItem[]>(`${baseProjectPath}/assistant/conversations`, { token }),
  });

  // Drop stale restored thread IDs only when not actively showing or fetching a new reply
  useEffect(() => {
    const convos = convosQuery.data;
    if (!convos || convosQuery.isFetching || latestReply !== null) return;
    if (activeConversationId && !convos.some((c) => c.id === activeConversationId)) {
      selectConversation("");
    }
  }, [convosQuery.data, convosQuery.isFetching, activeConversationId, latestReply]);

  const messagesQuery = useQuery({
    queryKey: ["assistant-messages", baseProjectPath, activeConversationId],
    enabled: Boolean(baseProjectPath && activeConversationId),
    queryFn: () =>
      apiRequest<MessageItem[]>(`${baseProjectPath}/conversations/${activeConversationId}/messages`, {
        token,
      }),
  });

  const citationDetailQuery = useQuery({
    queryKey: [
      "assistant-citation-detail",
      baseProjectPath,
      activeConversationId,
      expandedCitation?.citation.record_id ?? "",
    ],
    enabled: Boolean(baseProjectPath && activeConversationId && expandedCitation),
    queryFn: () =>
      apiRequest<AssistantCitationDetail>(
        `${baseProjectPath}/assistant/conversations/${activeConversationId}/citations/${encodeURIComponent(
          expandedCitation!.citation.record_id
        )}`,
        { token }
      ),
  });

  const askMut = useMutation({
    mutationFn: (qText: string) =>
      apiRequest<{
        conversation_id: string;
        message_id: string;
        answer: string;
        uncertainty_note: string | null;
        uncertainty_classification?: string | null;
        uncertainty_label?: string | null;
        abstained?: boolean;
        claims?: AssistantClaimItem[];
        follow_up_questions?: string[];
        citations: AssistantCitation[];
      }>(`${baseProjectPath}/assistant/ask`, {
        method: "POST",
        token,
        body: JSON.stringify({
          question: qText,
          conversation_id: activeConversationId || null,
          idempotency_key: draftIdemKey,
        }),
      }),
    onSuccess: (res) => {
      onError(null);
      setLastFailedQuestion(null);
      setQuestion("");
      setDraftIdemKey(makeIdempotencyKey());
      if (res.conversation_id) {
        setActiveConversationId(res.conversation_id);
        if (baseProjectPath) sessionStorage.setItem(storageKey, res.conversation_id);
      }
      setLatestReply(res);
      setExpandedCitation(null);
      qc.invalidateQueries({ queryKey: ["assistant-convos", baseProjectPath] });
      if (res.conversation_id) {
        qc.invalidateQueries({
          queryKey: ["assistant-messages", baseProjectPath, res.conversation_id],
        });
      }
    },
    onError: (err, qText) => {
      setLastFailedQuestion(qText);
      onError(err.message);
    },
  });

  const shareMut = useMutation({
    mutationFn: (messageId: string) =>
      apiRequest(`${baseProjectPath}/assistant/messages/${messageId}/share`, {
        method: "POST",
        token,
      }),
    onSuccess: () => {
      onError(null);
      onNotice("Assistant answer shared to project continuity feed.");
      if (activeConversationId) {
        qc.invalidateQueries({
          queryKey: ["assistant-messages", baseProjectPath, activeConversationId],
        });
      }
      qc.invalidateQueries({ queryKey: ["sources", baseProjectPath] });
    },
    onError: (err) => onError(err.message),
  });

  function submitQuestion(raw: string) {
    const trimmed = raw.trim();
    if (!trimmed || askMut.isPending) return;
    askMut.mutate(trimmed);
  }

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    submitQuestion(question);
  }

  function handleKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      submitQuestion(question);
    }
  }

  const renderedMessages = useMemo(() => messagesQuery.data ?? [], [messagesQuery.data]);

  function renderCitationsBlock(messageId: string, citations: AssistantCitation[]) {
    if (citations.length === 0) return null;
    const isExpandedForMsg = expandedCitation?.messageId === messageId;
    return (
      <div className="mt-2.5 space-y-2 border-t border-slate-200/70 pt-2">
        <div className="flex flex-wrap gap-1.5">
          {citations.map((c) => {
            const active =
              isExpandedForMsg && expandedCitation?.citation.record_id === c.record_id;
            return (
              <button
                key={`${messageId}-${c.record_id}`}
                type="button"
                aria-expanded={active}
                onClick={() =>
                  setExpandedCitation(active ? null : { messageId, citation: c })
                }
                className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 text-[11px] transition ${
                  active
                    ? "border-slate-900 bg-slate-900 text-white"
                    : "border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
                }`}
              >
                {active ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}
                <span>
                  [{c.record_type}] {c.title}
                  {c.location_label ? ` (${c.location_label})` : ""}
                </span>
                {c.superseded && <span className="ml-1 text-[10px] underline">superseded</span>}
              </button>
            );
          })}
        </div>

        {isExpandedForMsg && expandedCitation && (
          <div className="rounded-lg border border-slate-200 bg-white p-3 text-xs text-slate-700 shadow-sm">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="font-semibold text-slate-900">
                Provenance: [{expandedCitation.citation.record_type}]{" "}
                {expandedCitation.citation.title}
              </div>
              <div className="flex flex-wrap items-center gap-1">
                {expandedCitation.citation.location_label && (
                  <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-700">
                    {expandedCitation.citation.location_label}
                  </span>
                )}
                {expandedCitation.citation.validation_status && (
                  <StatusBadge
                    value={expandedCitation.citation.validation_status}
                    kind="validation"
                  />
                )}
                {expandedCitation.citation.origin && (
                  <StatusBadge value={expandedCitation.citation.origin} kind="origin" />
                )}
              </div>
            </div>

            {citationDetailQuery.isLoading && (
              <p className="mt-1.5 text-[11px] text-slate-500">Loading verified source provenance...</p>
            )}
            {citationDetailQuery.isError && (
              <p className="mt-1.5 text-[11px] text-rose-700">
                {(citationDetailQuery.error as Error).message}
              </p>
            )}

            <div className="mt-2 rounded border border-slate-100 bg-slate-50 p-2">
              <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                Verified Excerpt
              </div>
              <p className="mt-1 whitespace-pre-wrap text-slate-800">
                {citationDetailQuery.data?.chunk_content ||
                  citationDetailQuery.data?.source_content ||
                  expandedCitation.citation.excerpt ||
                  "Citation metadata verified in project registry."}
              </p>
              {citationDetailQuery.data?.start_char != null &&
                citationDetailQuery.data?.end_char != null && (
                  <div className="mt-1 font-mono text-[10px] text-slate-500">
                    chars {citationDetailQuery.data.start_char}-{citationDetailQuery.data.end_char}
                    {citationDetailQuery.data.page_number != null
                      ? ` | Page ${citationDetailQuery.data.page_number}`
                      : ""}
                    {citationDetailQuery.data.section_title
                      ? ` | Section: ${citationDetailQuery.data.section_title}`
                      : ""}
                    {citationDetailQuery.data.row_range
                      ? ` | ${citationDetailQuery.data.row_range}`
                      : ""}
                  </div>
                )}
            </div>

            {onNavigateTab && (
              <div className="mt-2 flex flex-wrap gap-2">
                {expandedCitation.citation.document_id && (
                  <button
                    type="button"
                    onClick={() => onNavigateTab("documents")}
                    className="inline-flex items-center gap-1 rounded border border-slate-300 px-2 py-0.5 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
                  >
                    <FileText className="h-3 w-3" />
                    Inspect in Documents
                  </button>
                )}
                {expandedCitation.citation.record_type.startsWith("github_") && (
                  <button
                    type="button"
                    onClick={() => onNavigateTab("github")}
                    className="inline-flex items-center gap-1 rounded border border-slate-300 px-2 py-0.5 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
                  >
                    <FileText className="h-3 w-3" />
                    Inspect in GitHub &amp; Changes
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => onNavigateTab("knowledge")}
                  className="inline-flex items-center gap-1 rounded border border-slate-300 px-2 py-0.5 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
                >
                  <BookOpen className="h-3 w-3" />
                  View Knowledge Ledger
                </button>
              </div>
            )}
          </div>
        )}
      </div>
    );
  }

  return (
    <section className="grid gap-4 lg:grid-cols-4">
      <aside className="space-y-2 rounded-xl border border-slate-200 bg-white p-4">
        <div className="flex items-center justify-between">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
            Private AI Threads
          </h3>
          <button
            type="button"
            onClick={() => selectConversation("")}
            className="rounded border border-slate-300 px-2 py-0.5 text-[11px] font-medium text-slate-700"
          >
            New Thread
          </button>
        </div>
        <div className="space-y-1.5">
          {(convosQuery.data ?? []).map((c) => (
            <button
              key={c.id}
              type="button"
              onClick={() => selectConversation(c.id)}
              className={`w-full rounded-lg border px-2.5 py-2 text-left text-xs ${
                activeConversationId === c.id
                  ? "border-slate-900 bg-slate-900 text-white"
                  : "border-slate-200 bg-slate-50 text-slate-700"
              }`}
            >
              <div className="truncate font-medium">{c.title}</div>
            </button>
          ))}
          {convosQuery.data?.length === 0 && (
            <p className="text-xs text-slate-500">No private AI threads yet.</p>
          )}
        </div>
      </aside>

      <div className="space-y-4 lg:col-span-3">
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <p className="text-xs text-slate-500">
            Private by default until explicitly shared. Grounded strictly against verified project records you are authorized to access.
          </p>
          <p className="mt-1 text-[11px] text-amber-800">
            External AI disclosure: When live AI inference is enabled for your environment, questions and permitted excerpts may be processed by the configured provider.
          </p>
          <form onSubmit={handleSubmit} className="mt-3 flex flex-col gap-2 sm:flex-row">
            <textarea
              rows={2}
              placeholder="Ask a question grounded in project evidence... (Enter to ask, Shift+Enter for newline)"
              value={question}
              onChange={(e) => {
                setQuestion(e.target.value);
                setDraftIdemKey(makeIdempotencyKey());
              }}
              onKeyDown={handleKeyDown}
              className="flex-1 resize-y rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
            />
            <button
              type="submit"
              disabled={askMut.isPending || !question.trim()}
              className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-slate-900 px-4 py-1.5 text-sm font-medium text-white disabled:opacity-50"
            >
              <Send className="h-3.5 w-3.5" />
              {askMut.isPending ? "Analyzing..." : "Ask"}
            </button>
          </form>
          {askMut.isPending && (
            <p className="mt-2 text-xs text-slate-500">
              Planning retrieval, checking permissions, and validating citations...
            </p>
          )}
          {lastFailedQuestion && (
            <div className="mt-2 flex items-center gap-2">
              <button
                type="button"
                onClick={() => submitQuestion(lastFailedQuestion)}
                disabled={askMut.isPending}
                className="rounded border border-slate-300 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                Retry Last Question
              </button>
              <span className="text-[11px] text-slate-500">Your draft and idempotency key were preserved.</span>
            </div>
          )}
        </div>

        {/* Empty State Guide */}
        {!activeConversationId && !latestReply && (
          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              What You Can Ask This Project Assistant
            </h3>
            <p className="mt-1 text-xs text-slate-600">
              Answers cite uploaded documents, chunks, technical decisions, blocked tasks, open questions, and permitted handovers—or abstain when evidence is missing.
            </p>
            <div className="mt-3 flex flex-wrap gap-2">
              {SAMPLE_PROMPTS.map((sample) => (
                <button
                  key={sample}
                  type="button"
                  onClick={() => {
                    setQuestion(sample);
                    setDraftIdemKey(makeIdempotencyKey());
                  }}
                  className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs text-slate-700 hover:bg-slate-100"
                >
                  {sample}
                </button>
              ))}
            </div>
          </div>
        )}

        {/* Thread History */}
        {activeConversationId && renderedMessages.length > 0 && (
          <div className="space-y-3 rounded-xl border border-slate-200 bg-white p-4">
            <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              Conversation Messages
            </h3>
            {renderedMessages.map((m) => {
              const uncKey = m.uncertainty_classification || "";
              const uncText = m.uncertainty_label || UNCERTAINTY_DISPLAY[uncKey];
              const claims = m.claims ?? [];
              const claimsOpen = Boolean(showClaimsForMessage[m.id]);
              return (
                <div
                  key={m.id}
                  className={`rounded-lg border p-3 text-xs ${
                    m.role === "assistant"
                      ? m.uncertainty_classification === "conflicting_evidence"
                        ? "border-rose-200 bg-rose-50/40"
                        : "border-indigo-100 bg-indigo-50/40"
                      : "border-slate-200 bg-slate-50"
                  }`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="font-semibold text-slate-700">{m.role}</span>
                      {m.role === "assistant" && uncKey && (
                        <StatusBadge value={uncKey} />
                      )}
                      {m.role === "assistant" && uncText && (
                        <span className="font-medium text-slate-700">{uncText}</span>
                      )}
                    </div>
                    {m.role === "assistant" && !m.shared_to_project && (
                      <button
                        type="button"
                        onClick={() => shareMut.mutate(m.id)}
                        className="rounded border border-slate-300 bg-white px-2 py-0.5 text-[11px] font-medium text-slate-700"
                      >
                        Share to Project
                      </button>
                    )}
                    {m.shared_to_project && (
                      <span className="rounded bg-emerald-50 px-2 py-0.5 text-[11px] text-emerald-700">
                        Shared
                      </span>
                    )}
                  </div>

                  <p className="mt-1.5 whitespace-pre-wrap text-sm text-slate-900">{m.content}</p>

                  {m.role === "assistant" && m.uncertainty_note && (
                    <p
                      className={`mt-2 rounded border px-2 py-1 text-[11px] ${
                        m.uncertainty_classification === "conflicting_evidence"
                          ? "border-rose-200 bg-rose-50 text-rose-900"
                          : "border-amber-200 bg-amber-50/70 text-amber-900"
                      }`}
                    >
                      {m.uncertainty_note}
                    </p>
                  )}

                  {m.role === "assistant" && claims.length > 0 && (
                    <div className="mt-2">
                      <button
                        type="button"
                        onClick={() =>
                          setShowClaimsForMessage((prev) => ({ ...prev, [m.id]: !claimsOpen }))
                        }
                        className="text-[11px] font-medium text-slate-600 underline"
                      >
                        {claimsOpen ? "Hide Claim Breakdown" : `Show Claim Breakdown (${claims.length})`}
                      </button>
                      {claimsOpen && (
                        <ul className="mt-1.5 space-y-1.5">
                          {claims.map((cl, idx) => (
                            <li
                              key={`${m.id}-cl-${idx}`}
                              className="rounded border border-slate-200 bg-white p-2 text-[11px]"
                            >
                              <div className="flex flex-wrap items-center gap-1.5">
                                <StatusBadge value={cl.support_classification} />
                                {cl.evidence_ids.length > 0 && (
                                  <span className="font-mono text-[10px] text-slate-500">
                                    [{cl.evidence_ids.join(", ")}]
                                  </span>
                                )}
                              </div>
                              <div className="mt-1 text-slate-800">{cl.claim_text}</div>
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  )}

                  {renderCitationsBlock(m.id, m.citations)}

                  {m.role === "assistant" && (m.follow_up_questions?.length ?? 0) > 0 && (
                    <div className="mt-2 flex flex-wrap gap-1.5">
                      {m.follow_up_questions!.map((fq) => (
                        <button
                          key={fq}
                          type="button"
                          onClick={() => {
                            setQuestion(fq);
                            setDraftIdemKey(makeIdempotencyKey());
                          }}
                          className="rounded border border-indigo-200 bg-white px-2 py-0.5 text-[11px] text-indigo-800 hover:bg-indigo-50"
                        >
                          Follow-up: {fq}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}

        {/* Latest Reply fallback when mock/first turn hasn't refetched messages yet */}
        {latestReply && renderedMessages.length === 0 && (
          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="flex flex-wrap items-center gap-2">
              <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                Assistant Answer
              </div>
              {latestReply.uncertainty_classification && (
                <StatusBadge value={latestReply.uncertainty_classification} />
              )}
              {latestReply.uncertainty_label && (
                <span className="text-xs font-medium text-slate-700">
                  {latestReply.uncertainty_label}
                </span>
              )}
            </div>
            <p className="mt-2 whitespace-pre-wrap text-sm text-slate-800">{latestReply.answer}</p>
            {latestReply.uncertainty_note && (
              <p className="mt-2 text-xs text-amber-800">{latestReply.uncertainty_note}</p>
            )}
            {renderCitationsBlock(latestReply.message_id, latestReply.citations)}
          </div>
        )}
      </div>
    </section>
  );
}
