import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Send } from "lucide-react";
import { apiRequest } from "../../lib/api";
import type { AssistantCitation, ConversationItem, MessageItem } from "../../types/api";

interface Props {
  token: string | null;
  baseProjectPath: string;
  onError: (msg: string | null) => void;
  onNotice: (msg: string | null) => void;
}

export function AssistantPanel({ token, baseProjectPath, onError, onNotice }: Props) {
  const qc = useQueryClient();
  const [question, setQuestion] = useState("");
  const [lastFailedQuestion, setLastFailedQuestion] = useState<string | null>(null);
  const [activeConversationId, setActiveConversationId] = useState("");
  const [latestReply, setLatestReply] = useState<{
    message_id: string;
    answer: string;
    uncertainty_note?: string | null;
    citations: AssistantCitation[];
  } | null>(null);

  const convosQuery = useQuery({
    queryKey: ["assistant-convos", baseProjectPath],
    enabled: Boolean(baseProjectPath),
    queryFn: () =>
      apiRequest<ConversationItem[]>(`${baseProjectPath}/assistant/conversations`, { token }),
  });

  const messagesQuery = useQuery({
    queryKey: ["assistant-messages", baseProjectPath, activeConversationId],
    enabled: Boolean(baseProjectPath && activeConversationId),
    queryFn: () =>
      apiRequest<MessageItem[]>(`${baseProjectPath}/conversations/${activeConversationId}/messages`, {
        token,
      }),
  });

  const askMut = useMutation({
    mutationFn: (qText: string) =>
      apiRequest<{
        conversation_id: string;
        message_id: string;
        answer: string;
        uncertainty_note: string | null;
        citations: AssistantCitation[];
      }>(`${baseProjectPath}/assistant/ask`, {
        method: "POST",
        token,
        body: JSON.stringify({
          question: qText,
          conversation_id: activeConversationId || null,
        }),
      }),
    onSuccess: (res) => {
      onError(null);
      setLastFailedQuestion(null);
      setQuestion("");
      if (res.conversation_id) setActiveConversationId(res.conversation_id);
      setLatestReply(res);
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
    },
    onError: (err) => onError(err.message),
  });

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    const trimmed = question.trim();
    if (!trimmed) return;
    askMut.mutate(trimmed);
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
            onClick={() => {
              setActiveConversationId("");
              setLatestReply(null);
            }}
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
              onClick={() => {
                setActiveConversationId(c.id);
                setLatestReply(null);
              }}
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
            Private by default until explicitly shared. Grounded against project sources you are authorized to access.
          </p>
          <p className="mt-1 text-[11px] text-amber-800">
            External AI disclosure: When live AI inference is enabled for your environment, questions and authorized project excerpts may be processed by the configured external AI provider.
          </p>
          <form onSubmit={handleSubmit} className="mt-3 flex gap-2">
            <input
              placeholder="Ask a question grounded in project evidence..."
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
            />
            <button
              type="submit"
              disabled={askMut.isPending}
              className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-4 py-1.5 text-sm font-medium text-white disabled:opacity-50"
            >
              <Send className="h-3.5 w-3.5" />
              Ask
            </button>
          </form>
          {lastFailedQuestion && (
            <div className="mt-2">
              <button
                type="button"
                onClick={() => askMut.mutate(lastFailedQuestion)}
                className="rounded border border-slate-300 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                Retry Last Question
              </button>
            </div>
          )}
        </div>

        {/* Thread History */}
        {activeConversationId && (messagesQuery.data?.length ?? 0) > 0 && (
          <div className="space-y-2 rounded-xl border border-slate-200 bg-white p-4">
            <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              Conversation Messages
            </h3>
            {messagesQuery.data?.map((m) => (
              <div
                key={m.id}
                className={`rounded-lg border p-3 text-xs ${
                  m.role === "assistant"
                    ? "border-indigo-100 bg-indigo-50/40"
                    : "border-slate-200 bg-slate-50"
                }`}
              >
                <div className="flex items-center justify-between text-[11px] text-slate-500">
                  <span className="font-semibold text-slate-700">{m.role}</span>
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
                <p className="mt-1 whitespace-pre-wrap text-sm text-slate-900">{m.content}</p>
                {m.citations.length > 0 && (
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {m.citations.map((c) => (
                      <span
                        key={`${m.id}-${c.record_id}`}
                        className="rounded border border-slate-200 bg-white px-2 py-0.5 text-[11px] text-slate-700"
                      >
                        [{c.record_type}] {c.title}
                        {c.location_label ? ` (${c.location_label})` : ""}
                      </span>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </div>
        )}

        {/* Latest Reply fallback when mock/first turn hasn't refetched messages yet */}
        {latestReply && (!messagesQuery.data || messagesQuery.data.length === 0) && (
          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              Assistant Answer
            </div>
            <p className="mt-2 whitespace-pre-wrap text-sm text-slate-800">{latestReply.answer}</p>
            {latestReply.uncertainty_note && (
              <p className="mt-2 text-xs text-amber-800">{latestReply.uncertainty_note}</p>
            )}
            <div className="mt-3 flex flex-wrap gap-1.5">
              {latestReply.citations.map((c) => (
                <span
                  key={c.record_id}
                  className="rounded border border-slate-200 bg-slate-50 px-2 py-0.5 text-xs text-slate-700"
                >
                  [{c.record_type}] {c.title}
                  {c.location_label ? ` (${c.location_label})` : ""}
                </span>
              ))}
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
