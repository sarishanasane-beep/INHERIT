import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { StatusBadge } from "../../components/StatusBadge";
import { apiRequest, downloadAuthorizedBlob, refreshQuery } from "../../lib/api";
import type { DocumentItem, DocumentVersionItem } from "../../types/api";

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
  const [inspectDocId, setInspectDocId] = useState("");
  const [confirmDeleteId, setConfirmDeleteId] = useState("");

  const docsQuery = useQuery({
    queryKey: ["documents", baseProjectPath],
    enabled: Boolean(baseProjectPath),
    queryFn: () => apiRequest<DocumentItem[]>(`${baseProjectPath}/documents`, { token }),
  });

  const versionsQuery = useQuery({
    queryKey: ["doc-versions", baseProjectPath, inspectDocId],
    enabled: Boolean(baseProjectPath && inspectDocId),
    queryFn: () =>
      apiRequest<DocumentVersionItem[]>(`${baseProjectPath}/documents/${inspectDocId}/versions`, {
        token,
      }),
  });

  const uploadMut = useMutation({
    mutationFn: () => {
      if (!selectedFile) throw new Error("Choose a file first.");
      const form = new FormData();
      form.append("file", selectedFile);
      if (title.trim()) form.append("title", title.trim());
      form.append("document_type", docType);
      if (existingDocId) form.append("existing_document_id", existingDocId);
      return apiRequest<DocumentItem>(`${baseProjectPath}/documents`, {
        method: "POST",
        token,
        body: form,
      });
    },
    onSuccess: async (doc) => {
      onError(null);
      onNotice(`Uploaded ${doc.title} (v${doc.current_version}).`);
      setTitle("");
      setSelectedFile(null);
      setExistingDocId("");
      await refreshQuery(qc, ["documents", baseProjectPath]);
      await refreshQuery(qc, ["sources", baseProjectPath]);
      await refreshQuery(qc, ["overview", baseProjectPath]);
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
      setConfirmDeleteId("");
      if (inspectDocId === confirmDeleteId) setInspectDocId("");
      await refreshQuery(qc, ["documents", baseProjectPath]);
      await refreshQuery(qc, ["overview", baseProjectPath]);
    },
    onError: (err) => onError(err.message),
  });

  const docs = docsQuery.data ?? [];

  return (
    <section className="space-y-4">
      <form
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          uploadMut.mutate();
        }}
        className="space-y-3 rounded-xl border border-slate-200 bg-white p-4"
      >
        <h3 className="text-sm font-semibold text-slate-900">Upload Project Document or New Version</h3>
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
            onChange={(e) => setSelectedFile(e.target.files?.[0] ?? null)}
            className="text-xs"
          />
          <button
            type="submit"
            disabled={!selectedFile}
            className="rounded-lg bg-slate-900 px-4 py-1.5 text-xs font-medium text-white disabled:opacity-50"
          >
            Upload Document
          </button>
        </div>
      </form>

      <div className="grid gap-4 lg:grid-cols-3">
        <div className="space-y-2 lg:col-span-2">
          {docs.map((d) => (
            <div
              key={d.id}
              className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white p-4"
            >
              <div>
                <div className="flex items-center gap-2">
                  <span className="text-sm font-semibold text-slate-900">{d.title}</span>
                  <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-medium text-slate-700">
                    v{d.current_version}
                  </span>
                  <StatusBadge value={d.processing_status} />
                </div>
                <div className="mt-1 text-xs text-slate-500">
                  {d.document_type} | {d.mime_type} | {d.file_size} bytes
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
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
          {docs.length === 0 && (
            <p className="text-sm text-slate-500">No documents uploaded in this project yet.</p>
          )}
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <h3 className="text-sm font-semibold text-slate-900">Document Version History</h3>
          {inspectDocId && versionsQuery.data ? (
            <ul className="mt-3 space-y-2 text-xs">
              {versionsQuery.data.map((v) => (
                <li key={v.id} className="rounded border border-slate-100 bg-slate-50 p-2.5">
                  <div className="font-semibold text-slate-800">Version v{v.version_number}</div>
                  <div className="text-slate-500">{v.file_size} bytes</div>
                  <div className="truncate font-mono text-[10px] text-slate-400">
                    sha256: {v.checksum}
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-2 text-xs text-slate-500">
              Click "Versions" on a document to inspect immutable version snapshots.
            </p>
          )}
        </div>
      </div>
    </section>
  );
}
