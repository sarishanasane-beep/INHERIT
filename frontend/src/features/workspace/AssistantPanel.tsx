import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
} from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowDown,
  BookOpen,
  Check,
  ChevronDown,
  ChevronRight,
  Copy,
  FileText,
  MessageSquare,
  Pencil,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
  Send,
  ShieldCheck,
  Sparkles,
  Square,
  Trash2,
  X,
} from "lucide-react";
import { MarkdownRenderer } from "../../components/MarkdownRenderer";
import { StatusBadge } from "../../components/StatusBadge";
import { apiRequest } from "../../lib/api";
import type {
  AssistantCitation,
  AssistantCitationDetail,
  AssistantClaimItem,
  ConversationItem,
  MessageItem,
} from "../../types/api";

export type AssistantMode = "general" | "project_intelligence";

interface Props {
  token: string | null;
  baseProjectPath: string;
  onError: (msg: string | null) => void;
  onNotice: (msg: string | null) => void;
  onNavigateTab?: (tab: "documents" | "knowledge" | "github") => void;
}

const PROJECT_SAMPLE_PROMPTS = [
  "What has been built and what is the tech stack?",
  "Why was a technical decision made or superseded?",
  "Which tasks are blocked or unfinished?",
  "What are the unresolved questions and risks?",
  "What should a new member understand first?",
  "What changed in authentication or security recently?",
];

const GENERAL_SAMPLE_PROMPTS = [
  "Explain how PostgreSQL Row-Level Security works with an example.",
  "Compare idempotency key strategies for REST APIs.",
  "Write a Python async retry helper with exponential backoff.",
  "Help me structure a clear technical handover checklist.",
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

export function formatLocalTimestamp(iso: string | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return new Intl.DateTimeFormat(undefined, {
    hour: "2-digit",
    minute: "2-digit",
    month: "short",
    day: "numeric",
  }).format(d);
}

function getDateGroupLabel(iso: string | undefined): "Today" | "Yesterday" | "Previous 7 Days" | "Older" {
  if (!iso) return "Older";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "Older";
  const now = new Date();
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const startOfMsgDay = new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const diffDays = Math.round((startOfToday - startOfMsgDay) / 86_400_000);
  if (diffDays <= 0) return "Today";
  if (diffDays === 1) return "Yesterday";
  if (diffDays <= 7) return "Previous 7 Days";
  return "Older";
}

function sanitizeUserErrorMessage(raw: string): string {
  if (!raw) return "Something went wrong while generating a response. Please try again.";
  if (raw.includes("validation error") || raw.includes("JSONDecodeError") || raw.startsWith("{")) {
    return "The assistant could not complete that response right now. Please try again.";
  }
  return raw;
}

export function AssistantPanel({ token, baseProjectPath, onError, onNotice, onNavigateTab }: Props) {
  const qc = useQueryClient();
  const storageKey = `inherit_assistant_convo_${baseProjectPath}`;

  const [question, setQuestion] = useState("");
  const [selectedMode, setSelectedMode] = useState<AssistantMode>("project_intelligence");
  const [draftIdemKey, setDraftIdemKey] = useState<string>(() => makeIdempotencyKey());
  const [lastFailedQuestion, setLastFailedQuestion] = useState<string | null>(null);
  const [localError, setLocalError] = useState<string | null>(null);
  const [pendingQuestion, setPendingQuestion] = useState<string | null>(null);
  const [activeConversationId, setActiveConversationId] = useState<string>(() =>
    baseProjectPath ? sessionStorage.getItem(storageKey) || "" : ""
  );
  const [searchQuery, setSearchQuery] = useState("");
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false);
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameDraft, setRenameDraft] = useState("");
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [editingMessageId, setEditingMessageId] = useState<string | null>(null);
  const [editingMessageDraft, setEditingMessageDraft] = useState("");
  const [copiedMsgId, setCopiedMsgId] = useState<string | null>(null);

  const [expandedCitation, setExpandedCitation] = useState<{
    messageId: string;
    citation: AssistantCitation;
  } | null>(null);
  const [showClaimsForMessage, setShowClaimsForMessage] = useState<Record<string, boolean>>({});
  const [latestReply, setLatestReply] = useState<{
    message_id: string;
    mode?: AssistantMode;
    answer: string;
    uncertainty_note?: string | null;
    uncertainty_classification?: string | null;
    uncertainty_label?: string | null;
    abstained?: boolean;
    claims?: AssistantClaimItem[];
    follow_up_questions?: string[];
    citations: AssistantCitation[];
  } | null>(null);

  const messagesContainerRef = useRef<HTMLDivElement | null>(null);
  const composerRef = useRef<HTMLTextAreaElement | null>(null);
  const abortControllerRef = useRef<AbortController | null>(null);
  const isNearBottomRef = useRef(true);
  const [showJumpToLatest, setShowJumpToLatest] = useState(false);

  useEffect(() => {
    if (!baseProjectPath) return;
    const saved = sessionStorage.getItem(storageKey) || "";
    setActiveConversationId(saved);
    setQuestion("");
    setDraftIdemKey(makeIdempotencyKey());
    setLastFailedQuestion(null);
    setLocalError(null);
    setPendingQuestion(null);
    setShowClaimsForMessage({});
    setLatestReply(null);
    setExpandedCitation(null);
    setRenamingId(null);
    setDeletingId(null);
    isNearBottomRef.current = true;
  }, [baseProjectPath, storageKey]);

  function scrollToBottom(behavior: ScrollBehavior = "auto") {
    const el = messagesContainerRef.current;
    if (!el) return;
    if (typeof el.scrollTo === "function") {
      el.scrollTo({ top: el.scrollHeight, behavior });
    } else {
      el.scrollTop = el.scrollHeight;
    }
    isNearBottomRef.current = true;
    setShowJumpToLatest(false);
  }

  function handleMessagesScroll() {
    const el = messagesContainerRef.current;
    if (!el) return;
    const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
    const nearBottom = distanceFromBottom < 80;
    isNearBottomRef.current = nearBottom;
    setShowJumpToLatest(!nearBottom);
  }

  function selectConversation(id: string) {
    setActiveConversationId(id);
    setLatestReply(null);
    setExpandedCitation(null);
    setLocalError(null);
    setLastFailedQuestion(null);
    setMobileSidebarOpen(false);
    isNearBottomRef.current = true;
    setShowJumpToLatest(false);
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

  const activeConversation = useMemo(
    () => (convosQuery.data ?? []).find((c) => c.id === activeConversationId) ?? null,
    [convosQuery.data, activeConversationId]
  );

  // Sync mode indicator to the active conversation's persisted mode without silently switching
  useEffect(() => {
    if (activeConversation?.mode) {
      setSelectedMode(activeConversation.mode);
    }
  }, [activeConversation?.id, activeConversation?.mode]);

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
    mutationFn: async ({
      qText,
      modeToUse,
      idemKey,
    }: {
      qText: string;
      modeToUse: AssistantMode;
      idemKey: string;
    }) => {
      const controller = new AbortController();
      abortControllerRef.current = controller;
      return apiRequest<{
        conversation_id: string;
        mode?: AssistantMode;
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
        signal: controller.signal,
        body: JSON.stringify({
          question: qText,
          conversation_id: activeConversationId || null,
          mode: activeConversation?.mode ?? modeToUse,
          idempotency_key: idemKey,
        }),
      });
    },
    onSuccess: (res) => {
      abortControllerRef.current = null;
      onError(null);
      setLocalError(null);
      setLastFailedQuestion(null);
      setPendingQuestion(null);
      setEditingMessageId(null);
      setEditingMessageDraft("");
      setQuestion("");
      setDraftIdemKey(makeIdempotencyKey());
      if (res.conversation_id) {
        setActiveConversationId(res.conversation_id);
        if (baseProjectPath) sessionStorage.setItem(storageKey, res.conversation_id);
      }
      if (res.mode) {
        setSelectedMode(res.mode);
      }
      setLatestReply(res);
      setExpandedCitation(null);
      isNearBottomRef.current = true;
      qc.invalidateQueries({ queryKey: ["assistant-convos", baseProjectPath] });
      if (res.conversation_id) {
        qc.invalidateQueries({
          queryKey: ["assistant-messages", baseProjectPath, res.conversation_id],
        });
      }
    },
    onError: (err, variables) => {
      abortControllerRef.current = null;
      setPendingQuestion(null);
      if (err instanceof DOMException && err.name === "AbortError") {
        setLocalError("Request stopped before a response arrived.");
        return;
      }
      const friendly = sanitizeUserErrorMessage(err.message);
      setLastFailedQuestion(variables.qText);
      setLocalError(friendly);
      onError(friendly);
    },
  });

  const editResendMut = useMutation({
    mutationFn: async ({
      messageId,
      editedText,
      idemKey,
    }: {
      messageId: string;
      editedText: string;
      idemKey: string;
    }) => {
      const controller = new AbortController();
      abortControllerRef.current = controller;
      return apiRequest<{
        conversation_id: string;
        mode?: AssistantMode;
        message_id: string;
        answer: string;
        uncertainty_note: string | null;
        uncertainty_classification?: string | null;
        uncertainty_label?: string | null;
        abstained?: boolean;
        claims?: AssistantClaimItem[];
        follow_up_questions?: string[];
        citations: AssistantCitation[];
      }>(`${baseProjectPath}/assistant/conversations/${activeConversationId}/messages/${messageId}/edit`, {
        method: "POST",
        token,
        signal: controller.signal,
        body: JSON.stringify({ question: editedText, idempotency_key: idemKey }),
      });
    },
    onSuccess: (res) => {
      abortControllerRef.current = null;
      onError(null);
      setLocalError(null);
      setEditingMessageId(null);
      setEditingMessageDraft("");
      setLatestReply(res);
      setExpandedCitation(null);
      isNearBottomRef.current = true;
      qc.invalidateQueries({ queryKey: ["assistant-convos", baseProjectPath] });
      if (activeConversationId) {
        qc.invalidateQueries({
          queryKey: ["assistant-messages", baseProjectPath, activeConversationId],
        });
      }
    },
    onError: (err) => {
      abortControllerRef.current = null;
      if (err instanceof DOMException && err.name === "AbortError") {
        setLocalError("Edit request stopped before a response arrived.");
        return;
      }
      const friendly = sanitizeUserErrorMessage(err.message);
      setLocalError(friendly);
      onError(friendly);
    },
  });

  const regenerateMut = useMutation({
    mutationFn: async ({ messageId, idemKey }: { messageId: string; idemKey: string }) => {
      const controller = new AbortController();
      abortControllerRef.current = controller;
      return apiRequest<{
        conversation_id: string;
        mode?: AssistantMode;
        message_id: string;
        answer: string;
        uncertainty_note: string | null;
        uncertainty_classification?: string | null;
        uncertainty_label?: string | null;
        abstained?: boolean;
        claims?: AssistantClaimItem[];
        follow_up_questions?: string[];
        citations: AssistantCitation[];
      }>(
        `${baseProjectPath}/assistant/conversations/${activeConversationId}/messages/${messageId}/regenerate`,
        {
          method: "POST",
          token,
          signal: controller.signal,
          body: JSON.stringify({ idempotency_key: idemKey }),
        }
      );
    },
    onSuccess: (res) => {
      abortControllerRef.current = null;
      onError(null);
      setLocalError(null);
      setLatestReply(res);
      setExpandedCitation(null);
      isNearBottomRef.current = true;
      qc.invalidateQueries({ queryKey: ["assistant-convos", baseProjectPath] });
      if (activeConversationId) {
        qc.invalidateQueries({
          queryKey: ["assistant-messages", baseProjectPath, activeConversationId],
        });
      }
    },
    onError: (err) => {
      abortControllerRef.current = null;
      if (err instanceof DOMException && err.name === "AbortError") {
        setLocalError("Regeneration stopped before a response arrived.");
        return;
      }
      const friendly = sanitizeUserErrorMessage(err.message);
      setLocalError(friendly);
      onError(friendly);
    },
  });

  const renameMut = useMutation({
    mutationFn: ({ id, title }: { id: string; title: string }) =>
      apiRequest<ConversationItem>(`${baseProjectPath}/assistant/conversations/${id}`, {
        method: "PATCH",
        token,
        body: JSON.stringify({ title }),
      }),
    onSuccess: () => {
      setRenamingId(null);
      setRenameDraft("");
      qc.invalidateQueries({ queryKey: ["assistant-convos", baseProjectPath] });
    },
    onError: (err) => setLocalError(sanitizeUserErrorMessage(err.message)),
  });

  const deleteMut = useMutation({
    mutationFn: (id: string) =>
      apiRequest<void>(`${baseProjectPath}/assistant/conversations/${id}`, {
        method: "DELETE",
        token,
      }),
    onSuccess: (_, deletedId) => {
      setDeletingId(null);
      if (activeConversationId === deletedId) {
        selectConversation("");
      }
      qc.invalidateQueries({ queryKey: ["assistant-convos", baseProjectPath] });
    },
    onError: (err) => setLocalError(sanitizeUserErrorMessage(err.message)),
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
    onError: (err) => setLocalError(sanitizeUserErrorMessage(err.message)),
  });

  const renderedMessages = useMemo(
    () => (Array.isArray(messagesQuery.data) ? messagesQuery.data : []),
    [messagesQuery.data]
  );
  const effectiveMode: AssistantMode = activeConversation?.mode ?? selectedMode;

  useEffect(() => {
    if (isNearBottomRef.current) {
      scrollToBottom("auto");
    }
  }, [renderedMessages.length, pendingQuestion, latestReply?.message_id]);

  const filteredConversations = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    const list = convosQuery.data ?? [];
    if (!q) return list;
    return list.filter((c) => c.title.toLowerCase().includes(q));
  }, [convosQuery.data, searchQuery]);

  const groupedConversations = useMemo(() => {
    const groups: Record<"Today" | "Yesterday" | "Previous 7 Days" | "Older", ConversationItem[]> = {
      Today: [],
      Yesterday: [],
      "Previous 7 Days": [],
      Older: [],
    };
    for (const c of filteredConversations) {
      const label = getDateGroupLabel(c.updated_at || c.created_at);
      groups[label].push(c);
    }
    return groups;
  }, [filteredConversations]);

  function submitQuestion(raw: string, overrideIdemKey?: string) {
    const trimmed = raw.trim();
    if (!trimmed || askMut.isPending) return;
    setLocalError(null);
    setPendingQuestion(trimmed);
    isNearBottomRef.current = true;
    askMut.mutate({
      qText: trimmed,
      modeToUse: effectiveMode,
      idemKey: overrideIdemKey ?? draftIdemKey,
    });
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

  function handleStopGeneration() {
    abortControllerRef.current?.abort();
  }

  async function handleCopyMessage(id: string, text: string) {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedMsgId(id);
      setTimeout(() => setCopiedMsgId((cur) => (cur === id ? null : cur)), 1800);
    } catch {
      // Clipboard unavailable
    }
  }

  const isAnyRequestPending =
    askMut.isPending || editResendMut.isPending || regenerateMut.isPending;

  function handleRegenerateForMessage(assistantMsgId: string) {
    if (isAnyRequestPending || !activeConversationId) return;
    setLocalError(null);
    regenerateMut.mutate({ messageId: assistantMsgId, idemKey: makeIdempotencyKey() });
  }

  function handleStartEditMessage(msg: MessageItem) {
    setEditingMessageId(msg.id);
    setEditingMessageDraft(msg.content);
  }

  function handleSubmitEditedMessage(messageId: string) {
    const trimmed = editingMessageDraft.trim();
    if (!trimmed || isAnyRequestPending || !activeConversationId) return;
    setLocalError(null);
    editResendMut.mutate({
      messageId,
      editedText: trimmed,
      idemKey: makeIdempotencyKey(),
    });
  }

  function renderCitationsBlock(messageId: string, citations: AssistantCitation[]) {
    if (citations.length === 0) return null;
    const isExpandedForMsg = expandedCitation?.messageId === messageId;
    return (
      <div className="mt-3 space-y-2 border-t border-slate-100 pt-2.5">
        <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
          Verified Sources ({citations.length})
        </div>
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
                className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] transition ${
                  active
                    ? "border-slate-900 bg-slate-900 text-white"
                    : "border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100"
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
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs text-slate-700">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="font-semibold text-slate-900">
                Provenance: [{expandedCitation.citation.record_type}]{" "}
                {expandedCitation.citation.title}
              </div>
              <div className="flex flex-wrap items-center gap-1">
                {expandedCitation.citation.location_label && (
                  <span className="rounded bg-white px-1.5 py-0.5 text-[10px] font-medium text-slate-700">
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

            <div className="mt-2 rounded border border-slate-200 bg-white p-2">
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
                    className="inline-flex items-center gap-1 rounded border border-slate-300 bg-white px-2 py-0.5 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
                  >
                    <FileText className="h-3 w-3" />
                    Inspect in Documents
                  </button>
                )}
                {expandedCitation.citation.record_type.startsWith("github_") && (
                  <button
                    type="button"
                    onClick={() => onNavigateTab("github")}
                    className="inline-flex items-center gap-1 rounded border border-slate-300 bg-white px-2 py-0.5 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
                  >
                    <FileText className="h-3 w-3" />
                    Inspect in GitHub &amp; Changes
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => onNavigateTab("knowledge")}
                  className="inline-flex items-center gap-1 rounded border border-slate-300 bg-white px-2 py-0.5 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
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

  const sidebarContent = (
    <div className="flex h-full flex-col">
      <div className="flex items-center justify-between gap-2 border-b border-slate-200 px-3 py-3">
        <span className="text-xs font-semibold uppercase tracking-wider text-slate-500">
          Conversations
        </span>
        <button
          type="button"
          onClick={() => selectConversation("")}
          className="inline-flex items-center gap-1 rounded-lg bg-slate-900 px-2.5 py-1 text-xs font-medium text-white hover:bg-slate-800"
        >
          <Plus className="h-3.5 w-3.5" />
          New Chat
        </button>
      </div>

      <div className="border-b border-slate-100 p-2.5">
        <div className="relative">
          <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400" />
          <input
            type="search"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search conversations..."
            aria-label="Search conversations"
            className="w-full rounded-lg border border-slate-200 bg-slate-50 py-1.5 pl-8 pr-2.5 text-xs text-slate-800 placeholder:text-slate-400 focus:border-slate-400 focus:bg-white focus:outline-none"
          />
        </div>
      </div>

      <div className="flex-1 space-y-4 overflow-y-auto p-2.5">
        {(["Today", "Yesterday", "Previous 7 Days", "Older"] as const).map((group) => {
          const items = groupedConversations[group];
          if (items.length === 0) return null;
          return (
            <div key={group}>
              <div className="mb-1 px-2 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                {group}
              </div>
              <div className="space-y-1">
                {items.map((c) => {
                  const isActive = activeConversationId === c.id;
                  const isRenaming = renamingId === c.id;
                  const isDeleting = deletingId === c.id;
                  const modeBadge = c.mode === "general" ? "General" : "Project";

                  if (isRenaming) {
                    return (
                      <form
                        key={c.id}
                        onSubmit={(e) => {
                          e.preventDefault();
                          if (renameDraft.trim()) {
                            renameMut.mutate({ id: c.id, title: renameDraft.trim() });
                          }
                        }}
                        className="flex items-center gap-1 rounded-lg border border-slate-300 bg-white p-1.5"
                      >
                        <input
                          value={renameDraft}
                          onChange={(e) => setRenameDraft(e.target.value)}
                          aria-label="Conversation title"
                          autoFocus
                          className="min-w-0 flex-1 rounded px-1.5 py-0.5 text-xs focus:outline-none"
                        />
                        <button
                          type="submit"
                          aria-label="Save title"
                          className="rounded p-1 text-emerald-700 hover:bg-emerald-50"
                        >
                          <Check className="h-3.5 w-3.5" />
                        </button>
                        <button
                          type="button"
                          aria-label="Cancel rename"
                          onClick={() => setRenamingId(null)}
                          className="rounded p-1 text-slate-500 hover:bg-slate-100"
                        >
                          <X className="h-3.5 w-3.5" />
                        </button>
                      </form>
                    );
                  }

                  if (isDeleting) {
                    return (
                      <div
                        key={c.id}
                        className="flex items-center justify-between gap-1 rounded-lg border border-rose-200 bg-rose-50 p-2 text-xs text-rose-900"
                      >
                        <span className="truncate font-medium">Delete chat?</span>
                        <div className="flex items-center gap-1">
                          <button
                            type="button"
                            onClick={() => deleteMut.mutate(c.id)}
                            disabled={deleteMut.isPending}
                            className="rounded bg-rose-700 px-2 py-0.5 text-[11px] font-medium text-white hover:bg-rose-800"
                          >
                            Delete
                          </button>
                          <button
                            type="button"
                            onClick={() => setDeletingId(null)}
                            className="rounded border border-rose-200 bg-white px-2 py-0.5 text-[11px] text-slate-700"
                          >
                            Cancel
                          </button>
                        </div>
                      </div>
                    );
                  }

                  return (
                    <div
                      key={c.id}
                      className={`group flex items-center justify-between gap-1 rounded-lg border px-2.5 py-2 transition ${
                        isActive
                          ? "border-slate-900 bg-slate-900 text-white"
                          : "border-transparent bg-slate-50/70 text-slate-700 hover:border-slate-200 hover:bg-slate-100"
                      }`}
                    >
                      <button
                        type="button"
                        onClick={() => selectConversation(c.id)}
                        className="min-w-0 flex-1 text-left"
                      >
                        <div className="truncate text-xs font-medium">{c.title}</div>
                        <div
                          className={`mt-0.5 flex items-center gap-1.5 text-[10px] ${
                            isActive ? "text-slate-300" : "text-slate-400"
                          }`}
                        >
                          <span>{modeBadge}</span>
                          <span>•</span>
                          <span>{formatLocalTimestamp(c.updated_at || c.created_at)}</span>
                        </div>
                      </button>
                      <div className="flex shrink-0 items-center gap-0.5 opacity-80 group-hover:opacity-100">
                        <button
                          type="button"
                          aria-label={`Rename ${c.title}`}
                          onClick={(e) => {
                            e.stopPropagation();
                            setDeletingId(null);
                            setRenamingId(c.id);
                            setRenameDraft(c.title);
                          }}
                          className={`rounded p-1 ${
                            isActive ? "hover:bg-slate-800 text-slate-300" : "hover:bg-slate-200 text-slate-500"
                          }`}
                        >
                          <Pencil className="h-3 w-3" />
                        </button>
                        <button
                          type="button"
                          aria-label={`Delete ${c.title}`}
                          onClick={(e) => {
                            e.stopPropagation();
                            setRenamingId(null);
                            setDeletingId(c.id);
                          }}
                          className={`rounded p-1 ${
                            isActive ? "hover:bg-slate-800 text-slate-300" : "hover:bg-rose-100 text-slate-500 hover:text-rose-700"
                          }`}
                        >
                          <Trash2 className="h-3 w-3" />
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          );
        })}

        {filteredConversations.length === 0 && (
          <p className="px-2 py-4 text-center text-xs text-slate-400">
            {searchQuery.trim() ? "No matching conversations." : "No conversations yet."}
          </p>
        )}
      </div>

      <div className="border-t border-slate-100 px-3 py-2 text-[11px] text-slate-500">
        Private to you by default
      </div>
    </div>
  );

  const samplePrompts =
    effectiveMode === "general" ? GENERAL_SAMPLE_PROMPTS : PROJECT_SAMPLE_PROMPTS;

  return (
    <section
      aria-label="AI Assistant Workspace"
      className="relative flex h-[calc(100vh-11.5rem)] min-h-[540px] overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm"
    >
      {/* Desktop Conversation Sidebar */}
      <aside className="hidden w-72 shrink-0 border-r border-slate-200 bg-slate-50/40 md:flex md:flex-col">
        {sidebarContent}
      </aside>

      {/* Mobile Sidebar Drawer */}
      {mobileSidebarOpen && (
        <div className="absolute inset-0 z-30 flex md:hidden">
          <div className="w-72 border-r border-slate-200 bg-white shadow-xl">
            {sidebarContent}
          </div>
          <button
            type="button"
            aria-label="Close conversation sidebar"
            onClick={() => setMobileSidebarOpen(false)}
            className="flex-1 bg-slate-900/30"
          />
        </div>
      )}

      {/* Main Conversation Area + Fixed Bottom Composer */}
      <div className="flex min-w-0 flex-1 flex-col bg-slate-50/30">
        {/* Top Conversation Header */}
        <header className="flex shrink-0 items-center justify-between gap-2 border-b border-slate-200 bg-white px-4 py-2.5">
          <div className="flex min-w-0 items-center gap-2">
            <button
              type="button"
              onClick={() => setMobileSidebarOpen(true)}
              className="rounded-lg border border-slate-200 px-2 py-1 text-xs font-medium text-slate-700 md:hidden"
            >
              Chats
            </button>
            <MessageSquare className="hidden h-4 w-4 shrink-0 text-slate-500 sm:block" />
            <h2 className="truncate text-sm font-semibold text-slate-900">
              {activeConversation?.title || "New Conversation"}
            </h2>
            <span
              className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                effectiveMode === "general"
                  ? "bg-sky-100 text-sky-800"
                  : "bg-indigo-100 text-indigo-800"
              }`}
            >
              {effectiveMode === "general" ? "General AI" : "Project Intelligence"}
            </span>
          </div>
          <div className="flex items-center gap-2 text-[11px] text-slate-500">
            <span className="hidden sm:inline">Private</span>
            <button
              type="button"
              onClick={() => selectConversation("")}
              className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 md:hidden"
            >
              <Plus className="h-3 w-3" />
              New
            </button>
          </div>
        </header>

        {/* Scrollable Message Area */}
        <div
          ref={messagesContainerRef}
          onScroll={handleMessagesScroll}
          className="relative flex-1 overflow-y-auto px-4 py-5 md:px-6"
        >
          {/* Empty State */}
          {!activeConversationId && !latestReply && !pendingQuestion && (
            <div className="mx-auto flex max-w-2xl flex-col items-center justify-center py-8 text-center">
              <div className="mb-3 flex h-11 w-11 items-center justify-center rounded-2xl bg-slate-900 text-white">
                {effectiveMode === "general" ? (
                  <Sparkles className="h-5 w-5" />
                ) : (
                  <ShieldCheck className="h-5 w-5" />
                )}
              </div>
              <h3 className="text-base font-semibold text-slate-900">
                {effectiveMode === "general"
                  ? "General AI Assistant"
                  : "Project Intelligence Assistant"}
              </h3>
              <p className="mt-1.5 max-w-lg text-xs leading-relaxed text-slate-600">
                {effectiveMode === "general"
                  ? "Ask coding, architecture, writing, or general technical questions. General AI does not access your private project records."
                  : "Ask questions grounded in your project's uploaded documents, technical decisions, tasks, open questions, and handovers—with verified citations."}
              </p>
              <div className="mt-5 grid w-full gap-2 sm:grid-cols-2">
                {samplePrompts.map((sample) => (
                  <button
                    key={sample}
                    type="button"
                    onClick={() => {
                      setQuestion(sample);
                      setDraftIdemKey(makeIdempotencyKey());
                      composerRef.current?.focus();
                    }}
                    className="rounded-xl border border-slate-200 bg-white p-3 text-left text-xs text-slate-700 shadow-sm transition hover:border-slate-300 hover:bg-slate-50"
                  >
                    {sample}
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* Persisted Thread Messages */}
          <div className="mx-auto max-w-3xl space-y-5">
            {renderedMessages.map((m) => {
              const isUser = m.role === "user";
              if (isUser) {
                const isEditing = editingMessageId === m.id;
                return (
                  <div key={m.id} className="flex justify-end">
                    <div className="group max-w-[82%] space-y-1">
                      {isEditing ? (
                        <form
                          onSubmit={(e) => {
                            e.preventDefault();
                            handleSubmitEditedMessage(m.id);
                          }}
                          className="space-y-2 rounded-2xl border border-slate-300 bg-white p-3 text-slate-900 shadow-sm"
                        >
                          <textarea
                            rows={2}
                            aria-label="Edit user message"
                            value={editingMessageDraft}
                            onChange={(e) => setEditingMessageDraft(e.target.value)}
                            className="w-full min-w-[240px] resize-y rounded-lg border border-slate-300 px-2.5 py-1.5 text-sm focus:border-slate-500 focus:outline-none"
                          />
                          <div className="flex items-center justify-end gap-1.5">
                            <button
                              type="button"
                              onClick={() => {
                                setEditingMessageId(null);
                                setEditingMessageDraft("");
                              }}
                              className="rounded-lg border border-slate-200 px-2.5 py-1 text-xs text-slate-600 hover:bg-slate-50"
                            >
                              Cancel
                            </button>
                            <button
                              type="submit"
                              disabled={!editingMessageDraft.trim() || isAnyRequestPending}
                              className="rounded-lg bg-slate-900 px-3 py-1 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
                            >
                              {editResendMut.isPending ? "Saving..." : "Save & Resend"}
                            </button>
                          </div>
                        </form>
                      ) : (
                        <>
                          <div className="rounded-2xl rounded-br-sm bg-slate-900 px-4 py-2.5 text-sm text-white shadow-sm">
                            <p className="whitespace-pre-wrap leading-relaxed">{m.content}</p>
                          </div>
                          <div className="flex items-center justify-end gap-2 px-1 text-[10px] text-slate-400">
                            <button
                              type="button"
                              disabled={isAnyRequestPending}
                              onClick={() => handleStartEditMessage(m)}
                              className="opacity-0 transition hover:text-slate-700 group-hover:opacity-100 focus:opacity-100 disabled:opacity-40"
                            >
                              Edit &amp; resend
                            </button>
                            <span>{formatLocalTimestamp(m.created_at)}</span>
                          </div>
                        </>
                      )}
                    </div>
                  </div>
                );
              }

              const uncKey = m.uncertainty_classification || "";
              const uncText = m.uncertainty_label || UNCERTAINTY_DISPLAY[uncKey];
              const claims = m.claims ?? [];
              const claimsOpen = Boolean(showClaimsForMessage[m.id]);
              const isProjectAnswer =
                effectiveMode === "project_intelligence" ||
                m.citations.length > 0 ||
                claims.length > 0;

              return (
                <div key={m.id} className="flex justify-start">
                  <div className="w-full max-w-[92%] space-y-2 rounded-2xl rounded-bl-sm border border-slate-200 bg-white p-4 shadow-sm">
                    <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="font-semibold text-slate-800">
                          {effectiveMode === "general" ? "General AI" : "Project Intelligence"}
                        </span>
                        {isProjectAnswer && uncKey && <StatusBadge value={uncKey} />}
                        {isProjectAnswer && uncText && (
                          <span className="font-medium text-slate-600">{uncText}</span>
                        )}
                      </div>
                      <div className="flex items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => handleCopyMessage(m.id, m.content)}
                          className="inline-flex items-center gap-1 rounded border border-slate-200 px-2 py-0.5 text-[11px] text-slate-600 hover:bg-slate-50"
                        >
                          {copiedMsgId === m.id ? (
                            <Check className="h-3 w-3 text-emerald-600" />
                          ) : (
                            <Copy className="h-3 w-3" />
                          )}
                          {copiedMsgId === m.id ? "Copied" : "Copy"}
                        </button>
                        <button
                          type="button"
                          disabled={isAnyRequestPending}
                          onClick={() => handleRegenerateForMessage(m.id)}
                          className="inline-flex items-center gap-1 rounded border border-slate-200 px-2 py-0.5 text-[11px] text-slate-600 hover:bg-slate-50 disabled:opacity-50"
                        >
                          <RefreshCw className="h-3 w-3" />
                          Regenerate
                        </button>
                        {effectiveMode === "project_intelligence" && !m.shared_to_project && (
                          <button
                            type="button"
                            onClick={() => shareMut.mutate(m.id)}
                            className="rounded border border-slate-200 bg-white px-2 py-0.5 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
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
                    </div>

                    <MarkdownRenderer content={m.content} />

                    {isProjectAnswer && m.uncertainty_note && (
                      <p
                        className={`rounded-lg border px-2.5 py-1.5 text-[11px] ${
                          m.uncertainty_classification === "conflicting_evidence"
                            ? "border-rose-200 bg-rose-50 text-rose-900"
                            : "border-amber-200 bg-amber-50/70 text-amber-900"
                        }`}
                      >
                        {m.uncertainty_note}
                      </p>
                    )}

                    {isProjectAnswer && claims.length > 0 && (
                      <div>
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
                            {claims.map((cl, cIdx) => (
                              <li
                                key={`${m.id}-cl-${cIdx}`}
                                className="rounded border border-slate-200 bg-slate-50 p-2 text-[11px]"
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

                    {isProjectAnswer && (m.follow_up_questions?.length ?? 0) > 0 && (
                      <div className="flex flex-wrap gap-1.5 pt-1">
                        {m.follow_up_questions!.map((fq) => (
                          <button
                            key={fq}
                            type="button"
                            onClick={() => {
                              setQuestion(fq);
                              setDraftIdemKey(makeIdempotencyKey());
                              composerRef.current?.focus();
                            }}
                            className="rounded-md border border-indigo-200 bg-indigo-50/40 px-2 py-0.5 text-[11px] text-indigo-800 hover:bg-indigo-50"
                          >
                            Follow-up: {fq}
                          </button>
                        ))}
                      </div>
                    )}

                    <div className="text-right text-[10px] text-slate-400">
                      {formatLocalTimestamp(m.created_at)}
                    </div>
                  </div>
                </div>
              );
            })}

            {/* Optimistic latest reply fallback before messages query finishes */}
            {latestReply && renderedMessages.length === 0 && (
              <div className="flex justify-start">
                <div className="w-full max-w-[92%] space-y-2 rounded-2xl rounded-bl-sm border border-slate-200 bg-white p-4 shadow-sm">
                  <div className="flex flex-wrap items-center gap-2 text-[11px]">
                    <span className="font-semibold text-slate-800">
                      {effectiveMode === "general" ? "General AI" : "Project Intelligence"}
                    </span>
                    {effectiveMode === "project_intelligence" && latestReply.uncertainty_classification && (
                      <StatusBadge value={latestReply.uncertainty_classification} />
                    )}
                  </div>
                  <MarkdownRenderer content={latestReply.answer} />
                  {effectiveMode === "project_intelligence" && latestReply.uncertainty_note && (
                    <p className="text-xs text-amber-800">{latestReply.uncertainty_note}</p>
                  )}
                  {renderCitationsBlock(latestReply.message_id, latestReply.citations)}
                </div>
              </div>
            )}

            {/* Optimistic pending user turn + Thinking indicator */}
            {pendingQuestion && askMut.isPending && (
              <>
                <div className="flex justify-end">
                  <div className="max-w-[82%] rounded-2xl rounded-br-sm bg-slate-900 px-4 py-2.5 text-sm text-white shadow-sm">
                    <p className="whitespace-pre-wrap leading-relaxed">{pendingQuestion}</p>
                  </div>
                </div>
                <div className="flex justify-start" role="status" aria-live="polite">
                  <div className="flex items-center gap-2 rounded-2xl rounded-bl-sm border border-slate-200 bg-white px-4 py-3 text-xs text-slate-600 shadow-sm">
                    <span className="h-2 w-2 animate-pulse rounded-full bg-slate-500" />
                    <span>
                      {effectiveMode === "general"
                        ? "Thinking..."
                        : "Searching permitted project records & validating citations..."}
                    </span>
                  </div>
                </div>
              </>
            )}

            {/* Friendly Error State */}
            {localError && (
              <div
                role="alert"
                className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-900"
              >
                <span>{localError}</span>
                {lastFailedQuestion && (
                  <button
                    type="button"
                    onClick={() => submitQuestion(lastFailedQuestion)}
                    disabled={askMut.isPending}
                    className="inline-flex items-center gap-1 rounded-lg border border-rose-300 bg-white px-2.5 py-1 font-medium text-rose-800 hover:bg-rose-100"
                  >
                    <RotateCcw className="h-3 w-3" />
                    Retry Last Question
                  </button>
                )}
              </div>
            )}
          </div>

          {showJumpToLatest && (
            <button
              type="button"
              onClick={() => scrollToBottom("smooth")}
              className="sticky bottom-3 left-1/2 -translate-x-1/2 inline-flex items-center gap-1 rounded-full border border-slate-300 bg-white px-3 py-1 text-xs font-medium text-slate-700 shadow-md hover:bg-slate-50"
            >
              <ArrowDown className="h-3.5 w-3.5" />
              Jump to latest
            </button>
          )}
        </div>

        {/* Fixed Bottom Composer */}
        <div className="shrink-0 border-t border-slate-200 bg-white p-3 md:px-6 md:py-3.5">
          <div className="mx-auto max-w-3xl space-y-2">
            {/* Mode Selector above Composer */}
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div
                role="radiogroup"
                aria-label="Assistant mode"
                className="inline-flex rounded-lg border border-slate-200 bg-slate-100 p-0.5"
              >
                <button
                  type="button"
                  role="radio"
                  aria-checked={effectiveMode === "general"}
                  disabled={Boolean(activeConversation)}
                  onClick={() => setSelectedMode("general")}
                  className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition ${
                    effectiveMode === "general"
                      ? "bg-white text-slate-900 shadow-sm"
                      : "text-slate-600 hover:text-slate-900 disabled:opacity-50"
                  }`}
                >
                  <Sparkles className="h-3.5 w-3.5" />
                  General AI
                </button>
                <button
                  type="button"
                  role="radio"
                  aria-checked={effectiveMode === "project_intelligence"}
                  disabled={Boolean(activeConversation)}
                  onClick={() => setSelectedMode("project_intelligence")}
                  className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition ${
                    effectiveMode === "project_intelligence"
                      ? "bg-white text-slate-900 shadow-sm"
                      : "text-slate-600 hover:text-slate-900 disabled:opacity-50"
                  }`}
                >
                  <ShieldCheck className="h-3.5 w-3.5" />
                  Project Intelligence
                </button>
              </div>
              <span className="text-[11px] text-slate-500">
                {activeConversation ? (
                  <>
                    Mode locked to thread.{" "}
                    <button
                      type="button"
                      onClick={() => selectConversation("")}
                      className="font-medium text-slate-700 underline hover:text-slate-900"
                    >
                      New chat
                    </button>{" "}
                    to switch.
                  </>
                ) : effectiveMode === "general" ? (
                  "General knowledge & coding (no project record access)"
                ) : (
                  "Evidence-grounded answers with verified project citations"
                )}
              </span>
            </div>

            <form onSubmit={handleSubmit} className="flex items-end gap-2">
              <textarea
                ref={composerRef}
                rows={2}
                placeholder={
                  effectiveMode === "general"
                    ? "Ask any general or coding question... (Enter to send, Shift+Enter for newline)"
                    : "Ask a question grounded in project evidence... (Enter to send, Shift+Enter for newline)"
                }
                value={question}
                onChange={(e) => {
                  setQuestion(e.target.value);
                  setDraftIdemKey(makeIdempotencyKey());
                }}
                onKeyDown={handleKeyDown}
                className="max-h-40 min-h-[44px] flex-1 resize-y rounded-xl border border-slate-300 bg-slate-50/50 px-3.5 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-slate-500 focus:bg-white focus:outline-none"
              />
              {askMut.isPending ? (
                <button
                  type="button"
                  onClick={handleStopGeneration}
                  className="inline-flex h-11 items-center justify-center gap-1.5 rounded-xl border border-slate-300 bg-white px-4 text-sm font-medium text-slate-800 hover:bg-slate-50"
                >
                  <Square className="h-3.5 w-3.5 fill-current" />
                  Stop
                </button>
              ) : (
                <button
                  type="submit"
                  disabled={!question.trim()}
                  className="inline-flex h-11 items-center justify-center gap-1.5 rounded-xl bg-slate-900 px-4 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-40"
                >
                  <Send className="h-3.5 w-3.5" />
                  Send
                </button>
              )}
            </form>
          </div>
        </div>
      </div>
    </section>
  );
}
