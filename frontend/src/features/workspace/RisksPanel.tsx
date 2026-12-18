import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, RefreshCw, ShieldCheck } from "lucide-react";
import { StatusBadge } from "../../components/StatusBadge";
import { apiRequest } from "../../lib/api";
import type { ProjectRiskEvaluateResponse, ProjectRiskListResponse } from "../../types/api";

interface RisksPanelProps {
  token: string | null;
  baseProjectPath: string;
  viewerRole?: string | null;
  onError: (msg: string | null) => void;
  onNotice: (msg: string | null) => void;
}

const CATEGORY_LABELS: Record<string, string> = {
  documentation: "Documentation",
  ownership: "Ownership",
  knowledge_coverage: "Knowledge Coverage",
  freshness: "Freshness",
  consistency: "Consistency",
};

export function RisksPanel({
  token,
  baseProjectPath,
  viewerRole = "member",
  onError,
  onNotice,
}: RisksPanelProps) {
  const qc = useQueryClient();
  const [categoryFilter, setCategoryFilter] = useState<string>("");
  const [severityFilter, setSeverityFilter] = useState<string>("");
  const [statusFilter, setStatusFilter] = useState<string>("open");

  const canEvaluate = viewerRole !== "viewer" && viewerRole !== "incoming_member";

  const queryParams = new URLSearchParams();
  if (categoryFilter) queryParams.set("category", categoryFilter);
  if (severityFilter) queryParams.set("severity", severityFilter);
  if (statusFilter) queryParams.set("status", statusFilter);
  queryParams.set("limit", "100");
  const queryString = queryParams.toString();

  const risksQuery = useQuery({
    queryKey: ["project-risks", baseProjectPath, queryString],
    queryFn: () =>
      apiRequest<ProjectRiskListResponse>(
        `${baseProjectPath}/risks?${queryString}`,
        { token }
      ),
    enabled: Boolean(token && baseProjectPath),
  });

  const evaluateMutation = useMutation({
    mutationFn: () =>
      apiRequest<ProjectRiskEvaluateResponse>(
        `${baseProjectPath}/risks/evaluate`,
        { method: "POST", body: JSON.stringify({}), token }
      ),
    onSuccess: (res) => {
      onError(null);
      onNotice(
        `Risk evaluation complete: ${res.open_count} open (${res.created_count} new, ${res.resolved_count} resolved).`
      );
      qc.invalidateQueries({ queryKey: ["project-risks", baseProjectPath] });
    },
    onError: (err: Error) => {
      onError(err.message || "Failed to run risk evaluation.");
    },
  });

  const items = risksQuery.data?.items ?? [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div>
          <h2 className="flex items-center gap-2 text-lg font-semibold text-slate-900">
            <AlertTriangle className="h-5 w-5 text-amber-600" />
            Project Knowledge Risks
          </h2>
          <p className="mt-1 text-sm text-slate-600">
            Deterministic continuity risks across documentation, ownership, knowledge coverage, freshness, and consistency.
          </p>
        </div>

        {canEvaluate && (
          <button
            type="button"
            onClick={() => evaluateMutation.mutate()}
            disabled={evaluateMutation.isPending}
            className="inline-flex items-center gap-2 rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
          >
            <RefreshCw className={`h-4 w-4 ${evaluateMutation.isPending ? "animate-spin" : ""}`} />
            {evaluateMutation.isPending ? "Evaluating..." : "Run Risk Evaluation"}
          </button>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <label className="flex items-center gap-2 text-xs font-medium text-slate-600">
          Category
          <select
            aria-label="Filter by category"
            value={categoryFilter}
            onChange={(e) => setCategoryFilter(e.target.value)}
            className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm text-slate-800"
          >
            <option value="">All categories</option>
            <option value="documentation">Documentation</option>
            <option value="ownership">Ownership</option>
            <option value="knowledge_coverage">Knowledge Coverage</option>
            <option value="freshness">Freshness</option>
            <option value="consistency">Consistency</option>
          </select>
        </label>

        <label className="flex items-center gap-2 text-xs font-medium text-slate-600">
          Severity
          <select
            aria-label="Filter by severity"
            value={severityFilter}
            onChange={(e) => setSeverityFilter(e.target.value)}
            className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm text-slate-800"
          >
            <option value="">All severities</option>
            <option value="critical">Critical</option>
            <option value="high">High</option>
            <option value="medium">Medium</option>
            <option value="low">Low</option>
          </select>
        </label>

        <label className="flex items-center gap-2 text-xs font-medium text-slate-600">
          Status
          <select
            aria-label="Filter by status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm text-slate-800"
          >
            <option value="open">Open</option>
            <option value="resolved">Resolved</option>
            <option value="">All statuses</option>
          </select>
        </label>

        <span className="ml-auto text-xs text-slate-500">
          Showing {items.length} of {risksQuery.data?.total ?? 0} risks
        </span>
      </div>

      {risksQuery.isLoading && (
        <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
          Loading project risks...
        </div>
      )}

      {risksQuery.isError && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700">
          {(risksQuery.error as Error)?.message || "Failed to load project risks."}
        </div>
      )}

      {!risksQuery.isLoading && !risksQuery.isError && items.length === 0 && (
        <div className="rounded-xl border border-slate-200 bg-white p-8 text-center">
          <ShieldCheck className="mx-auto h-8 w-8 text-emerald-600" />
          <p className="mt-2 text-sm font-medium text-slate-900">
            No matching project risks found.
          </p>
          <p className="mt-1 text-xs text-slate-500">
            Run a risk evaluation to scan current project artifacts, ownership, and freshness.
          </p>
        </div>
      )}

      {!risksQuery.isLoading && !risksQuery.isError && items.length > 0 && (
        <div className="space-y-3">
          {items.map((risk) => (
            <div
              key={risk.id}
              className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm"
            >
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <StatusBadge value={risk.severity} />
                    <span className="inline-flex items-center rounded border border-slate-200 bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-700">
                      {CATEGORY_LABELS[risk.category] ?? risk.category}
                    </span>
                    <StatusBadge value={risk.evidence_classification} />
                    {risk.status === "resolved" && (
                      <StatusBadge value="resolved" />
                    )}
                  </div>
                  <h3 className="text-sm font-semibold text-slate-900">{risk.title}</h3>
                </div>
                <span className="text-xs font-mono text-slate-400">{risk.risk_type}</span>
              </div>

              <p className="mt-2 text-sm text-slate-700">{risk.description}</p>

              {risk.recommended_action && (
                <p className="mt-2 rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-700">
                  <span className="font-semibold">Recommended action:</span> {risk.recommended_action}
                </p>
              )}

              {risk.evidence_refs.length > 0 && (
                <div className="mt-3 flex flex-wrap items-center gap-1.5">
                  <span className="text-xs font-medium text-slate-500">Evidence:</span>
                  {risk.evidence_refs.map((ref, idx) => (
                    <span
                      key={`${ref.type}-${ref.id}-${idx}`}
                      className="rounded bg-slate-100 px-2 py-0.5 text-xs text-slate-700"
                    >
                      {ref.type}: {ref.label || ref.id}
                    </span>
                  ))}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
