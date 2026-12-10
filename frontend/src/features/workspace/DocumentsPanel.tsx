import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { StatusBadge } from "../../components/StatusBadge";
import { apiRequest, downloadAuthorizedBlob, refreshQuery } from "../../lib/api";
import type {
  BackgroundJobItem,
  DocumentItem,
  DocumentVersionItem,
  SourceChunkItem,
} from "../../types/api";

interface Props {
  token: string | null;
  baseProjectPath: string;
  onError: (msg: string | null) => void;
  onNotice: (msg: string | null) => void;
}

export function DocumentsPanel({ token, baseProjectPath, onError, onNotice }: Props) {
  const qc = useQueryClient();
  const [title, setTitle] = useState("");
  const [docType, setDocType] = useState("technical_doc");
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [existingDocId, setExistingDocId] = useState("");
  const [autoExtract, setAutoExtract] = useState(true);
  const [runAsync, setRunAsync] = useState(false);
  const [inspectDocId, setInspectDocId] = useState("");
  const [inspectChunksDocId, setInspectChunksDocId] = useState("");
  const [confirmDeleteId, setConfirmDeleteId] = useState("");

  const jobsQuery = useQuery({
    queryKey: ["project-jobs", baseProjectPath],
    enabled: Boolean(baseProjectPath),
    queryFn: () => apiRequest<BackgroundJobItem[]>(`${baseProjectPath}/jobs`, { token }),
    refetchInterval: (query) => {
      const items = query.state.data ?? [];
      return items.some((j) => j.status === "queued" || j.status === "running") ? 1200 : false;
    },
  });

  const docsQuery = useQuery({
    queryKey: ["documents", baseProjectPath],
    enabled: Boolean(baseProjectPath),
    queryFn: () => apiRequest<DocumentItem[]>(`${baseProjectPath}/documents`, { token }),
    refetchInterval: (query) => {
      const items = query.state.data ?? [];
      return items.some(
        (d) => d.processing_status === "queued_for_ingestion" || d.extraction_status === "queued"
      )
        ? 1200
        : false;
    },
  });

  const versionsQuery = useQuery({
    queryKey: ["doc-versions", baseProjectPath, inspectDocId],
    enabled: Boolean(baseProjectPath && inspectDocId),
    queryFn: () =>
      apiRequest<DocumentVersionItem[]>(`${baseProjectPath}/documents/${inspectDocId}/versions`, {
        token,
      }),
  });

  const chunksQuery = useQuery({
    queryKey: ["doc-chunks", baseProjectPath, inspectChunksDocId],
    enabled: Boolean(baseProjectPath && inspectChunksDocId),
    queryFn: () =>
      apiRequest<SourceChunkItem[]>(`${baseProjectPath}/documents/${inspectChunksDocId}/chunks`, {
        token,
      }),
  });

  const refreshAllDocState = async () => {
    await refreshQuery(qc, ["documents", baseProjectPath]);
    await refreshQuery(qc, ["project-jobs", baseProjectPath]);
    await refreshQuery(qc, ["sources", baseProjectPath]);
    await refreshQuery(qc, ["facts", baseProjectPath]);
    await refreshQuery(qc, ["overview", baseProjectPath]);
  };

  const uploadMut = useMutation({
    mutationFn: () => {
      if (!selectedFile) throw new Error("Choose a file first.");
      const form = new FormData();
      form.append("file", selectedFile);
      if (title.trim()) form.append("title", title.trim());
      form.append("document_type", docType);
      if (existingDocId) form.append("existing_document_id", existingDocId);
      form.append("auto_extract", String(autoExtract));
      form.append("run_async", String(runAsync));
      return apiRequest<DocumentItem>(`${baseProjectPath}/documents`, {
        method: "POST",
        token,
        body: form,
      });
    },
    onSuccess: async (doc) => {
      onError(null);
      const parseNote =
        doc.parse_status === "parsed"
          ? `parsed (${doc.chunk_count ?? 0} chunks)`
          : doc.parse_status || doc.processing_status;
      onNotice(`Uploaded ${doc.title} (v${doc.current_version}) — ${parseNote}.`);
      setTitle("");
      setSelectedFile(null);
      setExistingDocId("");
      await refreshAllDocState();
    },
    onError: (err) => onError(err.message),
  });

  const reprocessMut = useMutation({
    mutationFn: ({ docId, force }: { docId: string; force: boolean }) =>
      apiRequest<DocumentItem>(`${baseProjectPath}/documents/${docId}/reprocess`, {
        method: "POST",
        token,
        body: JSON.stringify({ auto_extract: true, force, run_async: false }),
      }),
    onSuccess: async (doc) => {
      onError(null);
      onNotice(
        `Processed ${doc.title}: parse=${doc.parse_status ?? "parsed"}, extraction=${doc.extraction_status ?? "completed"}.`
      );
      await refreshAllDocState();
      if (inspectChunksDocId === doc.id) {
        await refreshQuery(qc, ["doc-chunks", baseProjectPath, doc.id]);
      }
    },
    onError: (err) => onError(err.message),
  });

  const retryJobMut = useMutation({
    mutationFn: (jobId: string) =>
      apiRequest<BackgroundJobItem>(`${baseProjectPath}/jobs/${jobId}/retry?run_immediately=true`, {
        method: "POST",
        token,
      }),
    onSuccess: async () => {
      onError(null);
      onNotice("Scheduled background job retry.");
      await refreshAllDocState();
    },
    onError: (err) => onError(err.message),
  });

  const cancelJobMut = useMutation({
    mutationFn: (jobId: string) =>
      apiRequest<BackgroundJobItem>(`${baseProjectPath}/jobs/${jobId}/cancel`, {
        method: "POST",
        token,
      }),
    onSuccess: async () => {
      onError(null);
      onNotice("Cancelled background job.");
      await refreshQuery(qc, ["project-jobs", baseProjectPath]);
    },
    onError: (err) => onError(err.message),
  });

  const deleteMut = useMutation({
    mutationFn: (documentId: string) =>
      apiRequest(`${baseProjectPath}/documents/${documentId}`, {
        method: "DELETE",
        token,
      }),
    onSuccess: async () => {
      onError(null);
      onNotice("Document deleted from storage and project index.");
      const deletedId = confirmDeleteId;
      setConfirmDeleteId("");
      if (inspectDocId === deletedId) setInspectDocId("");
      if (inspectChunksDocId === deletedId) setInspectChunksDocId("");
      await refreshAllDocState();
    },
    onError: (err) => onError(err.message),
  });

  const docs = docsQuery.data ?? [];
  const jobs = jobsQuery.data ?? [];

  return (
    <section className="space-y-4">
      <form
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          uploadMut.mutate();
        }}
        className="space-y-3 rounded-xl border border-slate-200 bg-white p-4"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-semibold text-slate-900">Upload Project Document or New Version</h3>
          <span className="text-[11px] text-slate-500">
            Supported: PDF, DOCX, TXT, Markdown (.md), CSV, JSON, YAML
          </span>
        </div>
        <div className="flex flex-wrap gap-2">
          <input
            placeholder="Document title (optional)"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            className="min-w-44 flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
          />
          <select
            aria-label="Document type"
            value={docType}
            onChange={(e) => setDocType(e.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
          >
            <option value="technical_doc">technical_doc</option>
            <option value="overview">overview</option>
            <option value="meeting_notes">meeting_notes</option>
          </select>
          <select
            aria-label="Update existing document"
            value={existingDocId}
            onChange={(e) => setExistingDocId(e.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
          >
            <option value="">New logical document</option>
            {docs.map((d) => (
              <option key={d.id} value={d.id}>
                New version of: {d.title} (v{d.current_version})
              </option>
            ))}
          </select>
          <input
            type="file"
            aria-label="Document file"
            accept=".pdf,.docx,.txt,.md,.csv,.json,.yaml,.yml"
            onChange={(e) => setSelectedFile(e.target.files?.[0] ?? null)}
            className="text-xs"
          />
          <button
            type="submit"
            disabled={!selectedFile || uploadMut.isPending}
            className="rounded-lg bg-slate-900 px-4 py-1.5 text-xs font-medium text-white disabled:opacity-50"
          >
            {uploadMut.isPending ? "Uploading..." : "Upload Document"}
          </button>
        </div>
        <div className="flex flex-wrap items-center gap-4 text-xs text-slate-600">
          <label className="inline-flex items-center gap-1.5">
            <input
              type="checkbox"
              checked={autoExtract}
              onChange={(e) => setAutoExtract(e.target.checked)}
            />
            Extract candidate claims after parsing
          </label>
          <label className="inline-flex items-center gap-1.5">
            <input
              type="checkbox"
              checked={runAsync}
              onChange={(e) => setRunAsync(e.target.checked)}
            />
            Run ingestion asynchronously in background worker
          </label>
        </div>
      </form>

      {docsQuery.isError && (
        <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800">
          Failed to load project documents.{" "}
          <button
            type="button"
            onClick={() => docsQuery.refetch()}
            className="font-semibold underline"
          >
            Retry
          </button>
        </div>
      )}

      <div className="grid gap-4 lg:grid-cols-3">
        <div className="space-y-2 lg:col-span-2">
          {docsQuery.isLoading && (
            <p className="text-xs text-slate-500">Loading project documents...</p>
          )}
          {docs.map((d) => (
            <div
              key={d.id}
              className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white p-4"
            >
              <div className="space-y-1">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-sm font-semibold text-slate-900">{d.title}</span>
                  <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-medium text-slate-700">
                    v{d.current_version}
                  </span>
                  <StatusBadge value={d.processing_status} />
                  {d.parse_status && <StatusBadge value={d.parse_status} />}
                  {d.extraction_status && <StatusBadge value={d.extraction_status} />}
                  {d.scan_status && <StatusBadge value={d.scan_status} />}
                </div>
                <div className="text-xs text-slate-500">
                  {d.document_type} | {d.mime_type} | {d.file_size} bytes
                  {typeof d.chunk_count === "number" ? ` | ${d.chunk_count} chunk(s)` : ""}
                  {d.parser_name ? ` | parser: ${d.parser_name} (${d.parser_version ?? "1.0"})` : ""}
                </div>
                {d.ingestion_error && (
                  <div className="rounded border border-amber-200 bg-amber-50 px-2 py-1 text-[11px] text-amber-900">
                    {d.ingestion_error}
                  </div>
                )}
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => setInspectChunksDocId(d.id)}
                  className="rounded border border-slate-300 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  Inspect Chunks
                </button>
                <button
                  type="button"
                  disabled={reprocessMut.isPending}
                  onClick={() =>
                    reprocessMut.mutate({
                      docId: d.id,
                      force: d.parse_status === "failed",
                    })
                  }
                  className="rounded border border-slate-300 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  {d.parse_status === "failed" ? "Retry Ingestion" : "Extract / Reprocess"}
                </button>
                <button
                  type="button"
                  onClick={() =>
                    downloadAuthorizedBlob(
                      `${baseProjectPath}/documents/${d.id}/download`,
                      token,
                      `${d.title}-v${d.current_version}`
                    ).catch((err) => onError(err.message))
                  }
                  className="rounded border border-slate-300 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  Download
                </button>
                <button
                  type="button"
                  onClick={() => setInspectDocId(d.id)}
                  className="rounded border border-slate-300 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  Versions
                </button>
                {confirmDeleteId === d.id ? (
                  <div className="flex items-center gap-1">
                    <button
                      type="button"
                      onClick={() => deleteMut.mutate(d.id)}
                      className="rounded bg-rose-700 px-2.5 py-1 text-xs font-medium text-white"
                    >
                      Confirm Delete
                    </button>
                    <button
                      type="button"
                      onClick={() => setConfirmDeleteId("")}
                      className="rounded border border-slate-300 px-2 py-1 text-xs text-slate-600"
                    >
                      Cancel
                    </button>
                  </div>
                ) : (
                  <button
                    type="button"
                    onClick={() => setConfirmDeleteId(d.id)}
                    className="rounded border border-rose-200 px-2.5 py-1 text-xs font-medium text-rose-700 hover:bg-rose-50"
                  >
                    Delete
                  </button>
                )}
              </div>
            </div>
          ))}
          {!docsQuery.isLoading && docs.length === 0 && (
            <p className="text-sm text-slate-500">No documents uploaded in this project yet.</p>
          )}
        </div>

        <div className="space-y-4">
          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <h3 className="text-sm font-semibold text-slate-900">Parsed Source Chunks</h3>
            {chunksQuery.isLoading && inspectChunksDocId && (
              <p className="mt-2 text-xs text-slate-500">Loading document chunks...</p>
            )}
            {inspectChunksDocId && chunksQuery.data ? (
              chunksQuery.data.length > 0 ? (
                <ul className="mt-3 max-h-80 space-y-2 overflow-y-auto text-xs">
                  {chunksQuery.data.map((ch) => (
                    <li key={ch.id} className="rounded border border-slate-200 bg-slate-50 p-2.5">
                      <div className="flex flex-wrap items-center justify-between gap-1 font-semibold text-slate-800">
                        <span>Chunk #{ch.chunk_index + 1}</span>
                        <span className="rounded bg-white px-1.5 py-0.5 text-[10px] text-slate-600">
                          {ch.page_number != null
                            ? `Page ${ch.page_number}`
                            : ch.section_title
                            ? ch.section_title
                            : ch.row_range || "Full text"}
                        </span>
                      </div>
                      <p className="mt-1 whitespace-pre-wrap text-slate-700">{ch.content}</p>
                      <div className="mt-1 font-mono text-[10px] text-slate-400">
                        chars {ch.start_char}-{ch.end_char} | ~{ch.token_estimate} tok
                      </div>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="mt-2 text-xs text-slate-500">
                  No parsed chunks available for this document version yet.
                </p>
              )
            ) : (
              <p className="mt-2 text-xs text-slate-500">
                Click &quot;Inspect Chunks&quot; on a document to verify page, section, or row provenance.
              </p>
            )}
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <h3 className="text-sm font-semibold text-slate-900">Document Version History</h3>
            {inspectDocId && versionsQuery.data ? (
              <ul className="mt-3 space-y-2 text-xs">
                {versionsQuery.data.map((v) => (
                  <li key={v.id} className="rounded border border-slate-100 bg-slate-50 p-2.5">
                    <div className="flex flex-wrap items-center justify-between gap-1">
                      <span className="font-semibold text-slate-800">Version v{v.version_number}</span>
                      {v.parse_status && <StatusBadge value={v.parse_status} />}
                    </div>
                    <div className="text-slate-500">
                      {v.file_size} bytes
                      {v.page_count != null ? ` | ${v.page_count} page(s)` : ""}
                      {typeof v.chunk_count === "number" ? ` | ${v.chunk_count} chunk(s)` : ""}
                    </div>
                    <div className="truncate font-mono text-[10px] text-slate-400">
                      sha256: {v.checksum}
                    </div>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mt-2 text-xs text-slate-500">
                Click &quot;Versions&quot; on a document to inspect immutable version snapshots.
              </p>
            )}
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <h3 className="text-sm font-semibold text-slate-900">Ingestion &amp; Background Jobs</h3>
            {jobs.length > 0 ? (
              <ul className="mt-2 max-h-60 space-y-2 overflow-y-auto text-xs">
                {jobs.slice(0, 8).map((j) => (
                  <li key={j.id} className="rounded border border-slate-100 bg-slate-50 p-2">
                    <div className="flex flex-wrap items-center justify-between gap-1">
                      <span className="font-medium text-slate-800">{j.job_type}</span>
                      <StatusBadge value={j.status} />
                    </div>
                    <div className="text-[11px] text-slate-500">
                      attempt {j.attempt_count}/{j.max_attempts}
                    </div>
                    {j.safe_error_message && (
                      <div className="mt-1 text-[11px] text-rose-700">{j.safe_error_message}</div>
                    )}
                    <div className="mt-1 flex gap-1.5">
                      {(j.status === "failed" || j.status === "cancelled") && (
                        <button
                          type="button"
                          onClick={() => retryJobMut.mutate(j.id)}
                          className="rounded border border-slate-300 bg-white px-2 py-0.5 text-[11px] text-slate-700"
                        >
                          Retry Job
                        </button>
                      )}
                      {(j.status === "queued" || j.status === "retry_scheduled") && (
                        <button
                          type="button"
                          onClick={() => cancelJobMut.mutate(j.id)}
                          className="rounded border border-slate-300 bg-white px-2 py-0.5 text-[11px] text-slate-700"
                        >
                          Cancel Job
                        </button>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="mt-2 text-xs text-slate-500">No background ingestion jobs recorded yet.</p>
            )}
          </div>
        </div>
      </div>
    </section>
  );
}
