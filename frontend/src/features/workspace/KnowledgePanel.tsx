import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Search } from "lucide-react";
import { StatusBadge } from "../../components/StatusBadge";
import { apiRequest } from "../../lib/api";
import type {
  CorrectionRequestItem,
  KnowledgeFactDetailItem,
  KnowledgeFactItem,
  SourceItem,
} from "../../types/api";

interface Props {
  token: string | null;
  baseProjectPath: string;
  onError: (msg: string | null) => void;
  onNotice: (msg: string | null) => void;
}

function renderHighlightedExcerpt(content: string, needle: string) {
  const cleanNeedle = needle.trim();
  if (!cleanNeedle || cleanNeedle.length < 4) {
    return content;
  }
  const idx = content.indexOf(cleanNeedle);
  if (idx === -1) {
    return content;
  }
  const before = content.slice(0, idx);
  const match = content.slice(idx, idx + cleanNeedle.length);
  const after = content.slice(idx + cleanNeedle.length);
  return (
    <>
      {before}
      <mark className="rounded bg-amber-200 px-0.5 text-slate-900">{match}</mark>
      {after}
    </>
  );
}

export function KnowledgePanel({ token, baseProjectPath, onError, onNotice }: Props) {
  const qc = useQueryClient();
  const [queryText, setQueryText] = useState("");
  const [validationFilter, setValidationFilter] = useState("");
  const [claimTypeFilter, setClaimTypeFilter] = useState("");
  const [selectedFactId, setSelectedFactId] = useState("");
  const [correctionReason, setCorrectionReason] = useState("");
  const [correctionSuggested, setCorrectionSuggested] = useState("");

  const factsQuery = useQuery({
    queryKey: ["facts", baseProjectPath, validationFilter, claimTypeFilter],
    enabled: Boolean(baseProjectPath),
    queryFn: () => {
      const params = new URLSearchParams();
      if (validationFilter) params.set("validation_status", validationFilter);
      if (claimTypeFilter) params.set("claim_type", claimTypeFilter);
      const qs = params.toString();
      return apiRequest<KnowledgeFactItem[]>(
        `${baseProjectPath}/knowledge/facts${qs ? `?${qs}` : ""}`,
        { token }
      );
    },
  });

  const factDetailQuery = useQuery({
    queryKey: ["fact-detail", baseProjectPath, selectedFactId],
    enabled: Boolean(baseProjectPath && selectedFactId),
    queryFn: () =>
      apiRequest<KnowledgeFactDetailItem>(`${baseProjectPath}/knowledge/facts/${selectedFactId}`, {
        token,
      }),
  });

  const sourcesQuery = useQuery({
    queryKey: ["sources", baseProjectPath],
    enabled: Boolean(baseProjectPath),
    queryFn: () => apiRequest<SourceItem[]>(`${baseProjectPath}/knowledge/sources`, { token }),
  });

  const correctionsQuery = useQuery({
    queryKey: ["corrections", baseProjectPath],
    enabled: Boolean(baseProjectPath),
    queryFn: () =>
      apiRequest<CorrectionRequestItem[]>(`${baseProjectPath}/knowledge/corrections`, { token }),
  });

  const searchQuery = useQuery({
    queryKey: ["knowledge-search", baseProjectPath, queryText],
    enabled: Boolean(baseProjectPath && queryText.trim().length >= 2),
    queryFn: () =>
      apiRequest<
        Array<{
          record_type: string;
          record_id: string;
          title: string;
          snippet: string;
          origin?: string | null;
          validation_status?: string | null;
          location_label?: string | null;
        }>
      >(`${baseProjectPath}/knowledge/search?q=${encodeURIComponent(queryText.trim())}`, { token }),
  });

  const extractMut = useMutation({
    mutationFn: (sourceId: string) =>
      apiRequest(`${baseProjectPath}/knowledge/extract`, {
        method: "POST",
        token,
        body: JSON.stringify({ source_id: sourceId }),
      }),
    onSuccess: () => {
      onError(null);
      onNotice("Extracted knowledge facts and verified evidence spans.");
      qc.invalidateQueries({ queryKey: ["facts", baseProjectPath] });
      qc.invalidateQueries({ queryKey: ["documents", baseProjectPath] });
      qc.invalidateQueries({ queryKey: ["overview", baseProjectPath] });
    },
    onError: (err) => onError(err.message),
  });

  const reviewFactMut = useMutation({
    mutationFn: ({
      factId,
      action,
    }: {
      factId: string;
      action: "confirm_human_reviewed" | "mark_contradicted" | "mark_unresolved";
    }) =>
      apiRequest(`${baseProjectPath}/knowledge/facts/${factId}/review`, {
        method: "POST",
        token,
        body: JSON.stringify({ action, notes: `Updated via workspace (${action}).` }),
      }),
    onSuccess: () => {
      onError(null);
      onNotice("Knowledge fact review status updated.");
      qc.invalidateQueries({ queryKey: ["facts", baseProjectPath] });
      if (selectedFactId) {
        qc.invalidateQueries({ queryKey: ["fact-detail", baseProjectPath, selectedFactId] });
      }
    },
    onError: (err) => onError(err.message),
  });

  const submitCorrectionMut = useMutation({
    mutationFn: () =>
      apiRequest(`${baseProjectPath}/knowledge/facts/${selectedFactId}/corrections`, {
        method: "POST",
        token,
        body: JSON.stringify({
          reason: correctionReason.trim() || "Member requested evidence correction.",
          suggested_correction: correctionSuggested.trim(),
        }),
      }),
    onSuccess: () => {
      onError(null);
      onNotice("Correction request submitted.");
      setCorrectionReason("");
      setCorrectionSuggested("");
      qc.invalidateQueries({ queryKey: ["corrections", baseProjectPath] });
      qc.invalidateQueries({ queryKey: ["fact-detail", baseProjectPath, selectedFactId] });
    },
    onError: (err) => onError(err.message),
  });

  const resolveCorrectionMut = useMutation({
    mutationFn: ({
      correctionId,
      action,
    }: {
      correctionId: string;
      action: "accept" | "reject" | "mark_unresolved";
    }) =>
      apiRequest(`${baseProjectPath}/knowledge/corrections/${correctionId}/resolve`, {
        method: "POST",
        token,
        body: JSON.stringify({ action, resolution_notes: `Resolved via workspace (${action}).` }),
      }),
    onSuccess: () => {
      onError(null);
      onNotice("Correction request resolved.");
      qc.invalidateQueries({ queryKey: ["corrections", baseProjectPath] });
      qc.invalidateQueries({ queryKey: ["facts", baseProjectPath] });
      if (selectedFactId) {
        qc.invalidateQueries({ queryKey: ["fact-detail", baseProjectPath, selectedFactId] });
      }
    },
    onError: (err) => onError(err.message),
  });

  const facts = factsQuery.data ?? [];
  const sources = sourcesQuery.data ?? [];
  const pendingCorrections = (correctionsQuery.data ?? []).filter((c) => c.status === "pending");
  const contradictedCount = facts.filter((f) => f.validation_status === "contradicted").length;

  return (
    <section className="space-y-6">
      {/* Search + Filters */}
      <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 bg-white p-3">
        <div className="flex min-w-56 flex-1 items-center gap-2">
          <Search className="h-4 w-4 text-slate-400" />
          <input
            placeholder="Search verified sources, tasks, decisions..."
            value={queryText}
            onChange={(e) => setQueryText(e.target.value)}
            className="w-full text-sm focus:outline-none"
          />
        </div>
        <select
          aria-label="Filter by validation status"
          value={validationFilter}
          onChange={(e) => setValidationFilter(e.target.value)}
          className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
        >
          <option value="">All validation statuses</option>
          <option value="verified_against_source">verified_against_source</option>
          <option value="contradicted">contradicted</option>
          <option value="unresolved">unresolved</option>
          <option value="superseded">superseded</option>
          <option value="rejected">rejected</option>
          <option value="source_verified">source_verified</option>
          <option value="model_derived_not_source_verified">model_derived_not_source_verified</option>
        </select>
        <select
          aria-label="Filter by claim type"
          value={claimTypeFilter}
          onChange={(e) => setClaimTypeFilter(e.target.value)}
          className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
        >
          <option value="">All claim types</option>
          <option value="project_fact">project_fact</option>
          <option value="technical_decision">technical_decision</option>
          <option value="parameter_change">parameter_change</option>
          <option value="risk">risk</option>
          <option value="open_question">open_question</option>
          <option value="responsibility">responsibility</option>
          <option value="implementation_detail">implementation_detail</option>
          <option value="dependency">dependency</option>
          <option value="contradiction">contradiction</option>
          <option value="architecture">architecture</option>
          <option value="system_behavior">system_behavior</option>
        </select>
      </div>

      {contradictedCount > 0 && (
        <div
          role="status"
          className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs text-rose-900"
        >
          <strong>{contradictedCount} contradicted knowledge record(s)</strong> preserve conflicting
          statements for explicit human resolution. Inspect linked sources before treating either side as settled.
        </div>
      )}

      {searchQuery.isError && (
        <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800">
          Search failed.{" "}
          <button type="button" onClick={() => searchQuery.refetch()} className="font-semibold underline">
            Retry search
          </button>
        </div>
      )}

      {searchQuery.data && (
        <div className="space-y-2 rounded-xl border border-slate-200 bg-white p-4">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
            Search Results ({searchQuery.data.length})
          </h3>
          {searchQuery.data.length === 0 && (
            <p className="text-xs text-slate-500">No permitted project evidence matched &quot;{queryText.trim()}&quot;.</p>
          )}
          {searchQuery.data.map((hit) => (
            <div
              key={`${hit.record_type}-${hit.record_id}-${hit.location_label ?? ""}`}
              className="rounded border border-slate-100 bg-slate-50 p-2.5 text-xs"
            >
              <div className="flex flex-wrap items-center justify-between gap-1.5">
                <div className="font-semibold text-slate-900">
                  [{hit.record_type}] {hit.title}
                </div>
                <div className="flex flex-wrap items-center gap-1">
                  {hit.location_label && (
                    <span className="rounded border border-slate-200 bg-white px-1.5 py-0.5 text-[10px] text-slate-600">
                      {hit.location_label}
                    </span>
                  )}
                  {hit.origin && <StatusBadge value={hit.origin} kind="origin" />}
                  {hit.validation_status && <StatusBadge value={hit.validation_status} kind="validation" />}
                </div>
              </div>
              <div className="mt-1 text-slate-600">{hit.snippet}</div>
            </div>
          ))}
        </div>
      )}

      {/* Facts & Evidence Detail Split */}
      <div className="grid gap-4 lg:grid-cols-5">
        <div className="space-y-3 lg:col-span-3">
          <h3 className="text-sm font-semibold text-slate-900">
            Knowledge Facts &amp; Claims ({facts.length})
          </h3>
          {factsQuery.isLoading && (
            <p className="text-xs text-slate-500">Loading knowledge records...</p>
          )}
          {facts.map((f) => (
            <div
              key={f.id}
              className={`rounded-xl border p-4 ${
                selectedFactId === f.id
                  ? "border-slate-900 bg-slate-50"
                  : f.validation_status === "contradicted"
                  ? "border-rose-200 bg-white"
                  : "border-slate-200 bg-white"
              }`}
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-1.5">
                  <StatusBadge value={f.origin} kind="origin" />
                  <StatusBadge value={f.validation_status} kind="validation" />
                  <StatusBadge value={f.review_status} />
                  <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] text-slate-600">
                    {f.claim_type}
                  </span>
                  {f.location_label && (
                    <span className="rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 text-[11px] text-slate-600">
                      {f.location_label}
                    </span>
                  )}
                </div>
                <button
                  type="button"
                  onClick={() => setSelectedFactId(f.id)}
                  className="rounded border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100"
                >
                  Inspect Evidence
                </button>
              </div>
              <p className="mt-2 text-sm text-slate-900">{f.claim_text}</p>
              {f.supporting_text && (
                <blockquote className="mt-2 border-l-2 border-slate-300 pl-3 text-xs italic text-slate-600">
                  &ldquo;{f.supporting_text}&rdquo;
                </blockquote>
              )}
              <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px] text-slate-500">
                {f.origin === "ai_generated_interpretation" || f.record_kind === "derived" ? (
                  <span className="text-indigo-700">
                    AI interpretation (not a verified direct source fact)
                  </span>
                ) : !f.semantic_support_assessed ? (
                  <span>Verbatim span matched in source; human review recommended</span>
                ) : (
                  <span className="text-emerald-700">Human-reviewed against source</span>
                )}
                {f.superseded_by_id && (
                  <button
                    type="button"
                    onClick={() => setSelectedFactId(f.superseded_by_id!)}
                    className="font-medium text-sky-700 underline"
                  >
                    View superseding record
                  </button>
                )}
                {(f.contradicts_fact_ids?.length ?? 0) > 0 && (
                  <span className="font-medium text-rose-700">
                    Conflicts with {f.contradicts_fact_ids!.length} record(s)
                  </span>
                )}
              </div>
            </div>
          ))}
          {!factsQuery.isLoading && facts.length === 0 && (
            <p className="text-sm text-slate-500">No facts match the selected filters.</p>
          )}
        </div>

        {/* Evidence Detail + Human Review + Corrections */}
        <div className="space-y-4 lg:col-span-2">
          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <h3 className="text-sm font-semibold text-slate-900">Evidence &amp; Provenance Detail</h3>
            {factDetailQuery.isLoading && selectedFactId && (
              <p className="mt-2 text-xs text-slate-500">Loading source evidence...</p>
            )}
            {factDetailQuery.data ? (
              <div className="mt-3 space-y-3 text-xs">
                <div className="flex flex-wrap gap-1.5">
                  <StatusBadge value={factDetailQuery.data.origin} kind="origin" />
                  <StatusBadge value={factDetailQuery.data.validation_status} kind="validation" />
                  {factDetailQuery.data.location_label && (
                    <span className="rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 text-[11px] text-slate-700">
                      {factDetailQuery.data.location_label}
                    </span>
                  )}
                </div>
                <p className="font-medium text-slate-900">{factDetailQuery.data.claim_text}</p>

                {factDetailQuery.data.derivation_description && (
                  <p className="rounded border border-indigo-100 bg-indigo-50 p-2 text-[11px] text-indigo-900">
                    Derivation: {factDetailQuery.data.derivation_description}
                  </p>
                )}

                {factDetailQuery.data.cited_chunk && (
                  <div className="rounded border border-sky-200 bg-sky-50/50 p-2.5">
                    <div className="font-semibold text-sky-900">
                      Cited Chunk #{factDetailQuery.data.cited_chunk.chunk_index + 1} (chars{" "}
                      {factDetailQuery.data.cited_chunk.start_char}-
                      {factDetailQuery.data.cited_chunk.end_char})
                    </div>
                    <p className="mt-1 whitespace-pre-wrap text-slate-700">
                      {renderHighlightedExcerpt(
                        factDetailQuery.data.cited_chunk.content,
                        factDetailQuery.data.supporting_text
                      )}
                    </p>
                  </div>
                )}

                <div className="space-y-1.5">
                  <div className="font-semibold text-slate-700">
                    Linked Source Records ({factDetailQuery.data.sources.length})
                  </div>
                  {factDetailQuery.data.sources.map((src) => {
                    const matchIdx =
                      factDetailQuery.data!.supporting_text.trim().length >= 4
                        ? src.content.indexOf(factDetailQuery.data!.supporting_text.trim())
                        : -1;
                    return (
                      <div key={src.id} className="rounded border border-slate-200 bg-slate-50 p-2.5">
                        <div className="flex flex-wrap items-center justify-between gap-1">
                          <span className="font-semibold text-slate-800">
                            [{src.source_type}] {src.title} (v{src.version})
                          </span>
                          {matchIdx !== -1 && (
                            <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-medium text-amber-900">
                              Exact span match at char {matchIdx}
                            </span>
                          )}
                        </div>
                        <p className="mt-1 whitespace-pre-wrap text-slate-600">{src.content}</p>
                        {matchIdx !== -1 && (
                          <div className="mt-1.5 text-[11px] text-slate-700">
                            Matched quote:{" "}
                            <mark className="rounded bg-amber-200 px-1 py-0.5 text-slate-900">
                              {factDetailQuery.data!.supporting_text.trim()}
                            </mark>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>

                {factDetailQuery.data.validation_status !== "superseded" &&
                  factDetailQuery.data.validation_status !== "rejected" && (
                    <div className="flex flex-wrap gap-1.5 border-t border-slate-100 pt-2">
                      <button
                        type="button"
                        onClick={() =>
                          reviewFactMut.mutate({
                            factId: factDetailQuery.data!.id,
                            action: "confirm_human_reviewed",
                          })
                        }
                        className="rounded bg-emerald-700 px-2.5 py-1 text-[11px] font-medium text-white"
                      >
                        Confirm Human Review
                      </button>
                      <button
                        type="button"
                        onClick={() =>
                          reviewFactMut.mutate({
                            factId: factDetailQuery.data!.id,
                            action: "mark_contradicted",
                          })
                        }
                        className="rounded border border-rose-200 bg-rose-50 px-2.5 py-1 text-[11px] font-medium text-rose-800"
                      >
                        Flag Contradicted
                      </button>
                      <button
                        type="button"
                        onClick={() =>
                          reviewFactMut.mutate({
                            factId: factDetailQuery.data!.id,
                            action: "mark_unresolved",
                          })
                        }
                        className="rounded border border-slate-300 bg-white px-2.5 py-1 text-[11px] text-slate-700"
                      >
                        Mark Unresolved
                      </button>
                    </div>
                  )}

                <form
                  onSubmit={(e: FormEvent) => {
                    e.preventDefault();
                    if (correctionSuggested.trim()) submitCorrectionMut.mutate();
                  }}
                  className="space-y-2 border-t border-slate-100 pt-3"
                >
                  <div className="font-semibold text-slate-700">Request Correction (Preserves History)</div>
                  <input
                    placeholder="Reason for correction"
                    value={correctionReason}
                    onChange={(e) => setCorrectionReason(e.target.value)}
                    className="w-full rounded border border-slate-300 px-2.5 py-1 text-xs"
                  />
                  <textarea
                    placeholder="Suggested accurate statement..."
                    value={correctionSuggested}
                    onChange={(e) => setCorrectionSuggested(e.target.value)}
                    rows={2}
                    className="w-full rounded border border-slate-300 px-2.5 py-1 text-xs"
                  />
                  <button
                    type="submit"
                    className="rounded bg-slate-900 px-3 py-1 text-xs font-medium text-white"
                  >
                    Submit Correction Request
                  </button>
                </form>
              </div>
            ) : (
              <p className="mt-2 text-xs text-slate-500">
                Select &quot;Inspect Evidence&quot; on any fact to review linked sources and request corrections.
              </p>
            )}
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <h3 className="text-sm font-semibold text-slate-900">
              Pending Correction Reviews ({pendingCorrections.length})
            </h3>
            <div className="mt-2 space-y-2 text-xs">
              {pendingCorrections.map((c) => (
                <div key={c.id} className="rounded border border-amber-200 bg-amber-50 p-2.5">
                  <div className="font-semibold text-slate-900">Suggested: {c.suggested_correction}</div>
                  <div className="mt-0.5 text-slate-600">Reason: {c.reason}</div>
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    <button
                      type="button"
                      onClick={() =>
                        resolveCorrectionMut.mutate({ correctionId: c.id, action: "accept" })
                      }
                      className="rounded bg-emerald-700 px-2 py-1 text-[11px] font-medium text-white"
                    >
                      Accept
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        resolveCorrectionMut.mutate({ correctionId: c.id, action: "reject" })
                      }
                      className="rounded bg-rose-700 px-2 py-1 text-[11px] font-medium text-white"
                    >
                      Reject
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        resolveCorrectionMut.mutate({
                          correctionId: c.id,
                          action: "mark_unresolved",
                        })
                      }
                      className="rounded border border-slate-300 bg-white px-2 py-1 text-[11px] text-slate-700"
                    >
                      Mark Unresolved
                    </button>
                  </div>
                </div>
              ))}
              {pendingCorrections.length === 0 && (
                <p className="text-slate-500">No pending correction requests.</p>
              )}
            </div>
          </div>
        </div>
      </div>

      {/* Sources Extraction Trigger */}
      <div className="space-y-2 rounded-xl border border-slate-200 bg-white p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-semibold text-slate-900">Source Registry ({sources.length})</h3>
          <span className="text-[11px] text-amber-800">
            AI extraction may send source text to your environment&apos;s configured AI provider when external inference is enabled.
          </span>
        </div>
        {sources.map((s) => (
          <div
            key={s.id}
            className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-100 bg-slate-50 p-3 text-xs"
          >
            <div>
              <div className="font-semibold text-slate-900">{s.title}</div>
              <div className="text-slate-500">
                {s.source_type} v{s.version} | {s.origin} | {s.processing_status}
                {s.parser_name ? ` | ${s.parser_name}` : ""}
              </div>
            </div>
            <button
              type="button"
              onClick={() => extractMut.mutate(s.id)}
              className="rounded border border-slate-300 bg-white px-3 py-1 font-medium text-slate-700 hover:bg-slate-100"
            >
              Extract Claims
            </button>
          </div>
        ))}
      </div>
    </section>
  );
}
