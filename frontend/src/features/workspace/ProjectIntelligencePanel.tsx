import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  AlertTriangle,
  Bell,
  GitFork,
  Lightbulb,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";
import { StatusBadge } from "../../components/StatusBadge";
import { apiRequest } from "../../lib/api";
import type {
  ProactiveAlertListResponse,
  ProjectDependenciesResponse,
  ProjectHealthResponse,
  ProjectRecommendationListResponse,
  ProjectRiskListResponse,
} from "../../types/api";

export type IntelligenceSection =
  | "overview"
  | "risks"
  | "dependencies"
  | "recommendations"
  | "alerts";

interface ProjectIntelligencePanelProps {
  token: string | null;
  baseProjectPath: string;
  viewerRole?: string | null;
  initialSection?: IntelligenceSection;
  onNavigateTab?: (tabId: string) => void;
  onError: (msg: string | null) => void;
  onNotice: (msg: string | null) => void;
}

const HEALTH_COLORS: Record<string, string> = {
  healthy: "border-emerald-200 bg-emerald-50 text-emerald-800",
  attention_required: "border-amber-200 bg-amber-50 text-amber-800",
  at_risk: "border-rose-200 bg-rose-50 text-rose-800",
  insufficient_data: "border-slate-200 bg-slate-100 text-slate-700",
};

const ENTITY_TO_TAB: Record<string, string> = {
  task: "tasks",
  decision: "decisions",
  open_question: "questions",
  document: "documents",
  knowledge_fact: "knowledge",
  correction_request: "knowledge",
  code_component: "code-map",
  commit: "github",
  repository: "github",
  handover: "handovers",
};

export function ProjectIntelligencePanel({
  token,
  baseProjectPath,
  viewerRole = "member",
  initialSection = "overview",
  onNavigateTab,
  onError,
  onNotice,
}: ProjectIntelligencePanelProps) {
  const qc = useQueryClient();
  const [section, setSection] = useState<IntelligenceSection>(initialSection);

  // Filters
  const [riskCategory, setRiskCategory] = useState("");
  const [riskSeverity, setRiskSeverity] = useState("");
  const [riskStatus, setRiskStatus] = useState("open");
  const [depClassification, setDepClassification] = useState("");
  const [recStatus, setRecStatus] = useState("open");
  const [alertStatus, setAlertStatus] = useState("");

  const canEvaluate = viewerRole !== "viewer" && viewerRole !== "incoming_member";

  const healthQuery = useQuery({
    queryKey: ["intel-health", baseProjectPath],
    queryFn: () => apiRequest<ProjectHealthResponse>(`${baseProjectPath}/health`, { token }),
    enabled: Boolean(token && baseProjectPath),
  });

  const riskParams = new URLSearchParams();
  if (riskCategory) riskParams.set("category", riskCategory);
  if (riskSeverity) riskParams.set("severity", riskSeverity);
  if (riskStatus) riskParams.set("status", riskStatus);
  riskParams.set("limit", "100");
  const risksQuery = useQuery({
    queryKey: ["intel-risks", baseProjectPath, riskParams.toString()],
    queryFn: () =>
      apiRequest<ProjectRiskListResponse>(
        `${baseProjectPath}/risks?${riskParams.toString()}`,
        { token }
      ),
    enabled: Boolean(token && baseProjectPath),
  });

  const depParams = new URLSearchParams();
  if (depClassification) depParams.set("classification", depClassification);
  depParams.set("limit", "100");
  const depsQuery = useQuery({
    queryKey: ["intel-deps", baseProjectPath, depParams.toString()],
    queryFn: () =>
      apiRequest<ProjectDependenciesResponse>(
        `${baseProjectPath}/dependencies?${depParams.toString()}`,
        { token }
      ),
    enabled: Boolean(token && baseProjectPath),
  });

  const recParams = new URLSearchParams();
  if (recStatus) recParams.set("status", recStatus);
  recParams.set("limit", "100");
  const recsQuery = useQuery({
    queryKey: ["intel-recs", baseProjectPath, recParams.toString()],
    queryFn: () =>
      apiRequest<ProjectRecommendationListResponse>(
        `${baseProjectPath}/recommendations?${recParams.toString()}`,
        { token }
      ),
    enabled: Boolean(token && baseProjectPath),
  });

  const alertParams = new URLSearchParams();
  if (alertStatus) alertParams.set("status", alertStatus);
  alertParams.set("limit", "100");
  const alertsQuery = useQuery({
    queryKey: ["intel-alerts", baseProjectPath, alertParams.toString()],
    queryFn: () =>
      apiRequest<ProactiveAlertListResponse>(
        `${baseProjectPath}/alerts?${alertParams.toString()}`,
        { token }
      ),
    enabled: Boolean(token && baseProjectPath),
  });

  const invalidateAll = () => {
    qc.invalidateQueries({ queryKey: ["intel-health", baseProjectPath] });
    qc.invalidateQueries({ queryKey: ["intel-risks", baseProjectPath] });
    qc.invalidateQueries({ queryKey: ["intel-deps", baseProjectPath] });
    qc.invalidateQueries({ queryKey: ["intel-recs", baseProjectPath] });
    qc.invalidateQueries({ queryKey: ["intel-alerts", baseProjectPath] });
  };

  const evaluateAllMut = useMutation({
    mutationFn: () =>
      apiRequest<{
        risks: { open_count: number };
        recommendations: { created_count: number };
        alerts: { created_count: number };
        health: { overall_status: string };
      }>(`${baseProjectPath}/intelligence/evaluate`, {
        method: "POST",
        token,
        body: JSON.stringify({}),
      }),
    onSuccess: (res) => {
      onError(null);
      onNotice(
        `Intelligence evaluation complete: health=${res.health.overall_status.replaceAll("_", " ")}, ${res.risks.open_count} open risk(s), ${res.recommendations.created_count} new recommendation(s), ${res.alerts.created_count} new alert(s).`
      );
      invalidateAll();
    },
    onError: (err: Error) => onError(err.message || "Intelligence evaluation failed."),
  });

  const recActionMut = useMutation({
    mutationFn: ({ id, action }: { id: string; action: "accept" | "dismiss" | "complete" | "reopen" }) =>
      apiRequest(`${baseProjectPath}/recommendations/${id}/action`, {
        method: "POST",
        token,
        body: JSON.stringify({ action }),
      }),
    onSuccess: () => {
      onError(null);
      onNotice("Recommendation updated.");
      qc.invalidateQueries({ queryKey: ["intel-recs", baseProjectPath] });
    },
    onError: (err: Error) => onError(err.message || "Failed to update recommendation."),
  });

  const alertActionMut = useMutation({
    mutationFn: ({ id, action }: { id: string; action: "acknowledge" | "dismiss" | "resolve" }) =>
      apiRequest(`${baseProjectPath}/alerts/${id}/action`, {
        method: "POST",
        token,
        body: JSON.stringify({ action }),
      }),
    onSuccess: () => {
      onError(null);
      onNotice("Alert updated.");
      qc.invalidateQueries({ queryKey: ["intel-alerts", baseProjectPath] });
    },
    onError: (err: Error) => onError(err.message || "Failed to update alert."),
  });

  const health = healthQuery.data;
  const risks = risksQuery.data?.items ?? [];
  const deps = depsQuery.data;
  const recs = recsQuery.data?.items ?? [];
  const alerts = alertsQuery.data;

  const unreadAlerts = alerts?.unread_count ?? 0;

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div>
          <h2 className="flex items-center gap-2 text-lg font-semibold text-slate-900">
            <Activity className="h-5 w-5 text-indigo-600" />
            Proactive Project Intelligence
          </h2>
          <p className="mt-1 text-sm text-slate-600">
            Explainable project health, deterministic continuity risks, knowledge dependencies, evidence-backed recommendations, and proactive alerts.
          </p>
        </div>

        {canEvaluate && (
          <button
            type="button"
            onClick={() => evaluateAllMut.mutate()}
            disabled={evaluateAllMut.isPending}
            className="inline-flex items-center gap-2 rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
          >
            <RefreshCw className={`h-4 w-4 ${evaluateAllMut.isPending ? "animate-spin" : ""}`} />
            {evaluateAllMut.isPending ? "Evaluating..." : "Run Intelligence Evaluation"}
          </button>
        )}
      </div>

      {/* Sub-navigation */}
      <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-3" role="tablist" aria-label="Intelligence sections">
        {[
          { id: "overview" as const, label: "Health & Overview", icon: ShieldCheck },
          { id: "risks" as const, label: `Risks (${risks.length})`, icon: AlertTriangle },
          { id: "dependencies" as const, label: `Dependencies (${deps?.total ?? 0})`, icon: GitFork },
          { id: "recommendations" as const, label: `Recommendations (${recs.length})`, icon: Lightbulb },
          { id: "alerts" as const, label: `Alerts${unreadAlerts > 0 ? ` (${unreadAlerts} new)` : ""}`, icon: Bell },
        ].map((item) => {
          const Icon = item.icon;
          const active = section === item.id;
          return (
            <button
              key={item.id}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => setSection(item.id)}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-medium transition ${
                active
                  ? "bg-slate-900 text-white"
                  : "bg-white text-slate-600 border border-slate-200 hover:bg-slate-50"
              }`}
            >
              <Icon className="h-4 w-4" />
              {item.label}
            </button>
          );
        })}
      </div>

      {/* 1. Overview & Health */}
      {section === "overview" && (
        <div className="space-y-6">
          {healthQuery.isLoading && (
            <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
              Evaluating project health...
            </div>
          )}
          {healthQuery.isError && (
            <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700">
              {(healthQuery.error as Error)?.message || "Failed to load project health."}
            </div>
          )}
          {health && (
            <>
              <div className={`rounded-xl border p-5 ${HEALTH_COLORS[health.overall_status] ?? HEALTH_COLORS.insufficient_data}`}>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <div className="text-xs font-semibold uppercase tracking-wider">Overall Project Health</div>
                    <div className="mt-1 text-xl font-bold capitalize">
                      {health.overall_status.replaceAll("_", " ")}
                    </div>
                  </div>
                  <div className="text-xs">
                    Last evaluated: {new Date(health.last_evaluated_at).toLocaleString()}
                  </div>
                </div>
                <p className="mt-2 text-sm">
                  <span className="font-semibold">Recommended next action:</span> {health.recommended_next_action}
                </p>
                {health.data_coverage_limitations.length > 0 && (
                  <div className="mt-3 rounded-lg bg-white/70 p-3 text-xs text-slate-700">
                    <span className="font-semibold">Data coverage notes:</span>{" "}
                    {health.data_coverage_limitations.join(" ")}
                  </div>
                )}
              </div>

              {health.measured_indicators.length > 0 && (
                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                  {health.measured_indicators.map((ind) => (
                    <div key={ind.key} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
                      <div className="text-xs text-slate-500">{ind.label}</div>
                      <div className="mt-1 text-2xl font-bold text-slate-900">{ind.value}</div>
                    </div>
                  ))}
                </div>
              )}

              <div className="grid gap-4 md:grid-cols-2">
                {health.dimensions.map((dim) => (
                  <div key={dim.dimension} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
                    <div className="flex items-center justify-between gap-2">
                      <h3 className="text-sm font-semibold text-slate-900">{dim.label}</h3>
                      <span className={`rounded border px-2 py-0.5 text-xs font-medium capitalize ${HEALTH_COLORS[dim.status] ?? ""}`}>
                        {dim.status.replaceAll("_", " ")}
                      </span>
                    </div>
                    <p className="mt-2 text-sm text-slate-700">{dim.summary}</p>
                    <p className="mt-1 text-xs text-slate-500">{dim.data_coverage_note}</p>
                  </div>
                ))}
              </div>
            </>
          )}
        </div>
      )}

      {/* 2. Risk Center */}
      {section === "risks" && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <label className="flex items-center gap-2 text-xs font-medium text-slate-600">
              Category
              <select
                aria-label="Filter risks by category"
                value={riskCategory}
                onChange={(e) => setRiskCategory(e.target.value)}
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
                aria-label="Filter risks by severity"
                value={riskSeverity}
                onChange={(e) => setRiskSeverity(e.target.value)}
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
                aria-label="Filter risks by status"
                value={riskStatus}
                onChange={(e) => setRiskStatus(e.target.value)}
                className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm text-slate-800"
              >
                <option value="open">Open</option>
                <option value="resolved">Resolved</option>
                <option value="">All statuses</option>
              </select>
            </label>
          </div>

          {risks.length === 0 ? (
            <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-600">
              No matching project risks found.
            </div>
          ) : (
            <div className="space-y-3">
              {risks.map((risk) => {
                const targetTab = ENTITY_TO_TAB[risk.subject_type];
                return (
                  <div key={risk.id} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <StatusBadge value={risk.severity} />
                          <span className="rounded border border-slate-200 bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-700">
                            {risk.category.replaceAll("_", " ")}
                          </span>
                          <StatusBadge value={risk.evidence_classification} />
                          {risk.status === "resolved" && <StatusBadge value="resolved" />}
                        </div>
                        <h3 className="text-sm font-semibold text-slate-900">{risk.title}</h3>
                      </div>
                      {targetTab && onNavigateTab && (
                        <button
                          type="button"
                          onClick={() => onNavigateTab(targetTab)}
                          className="rounded-md border border-slate-300 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
                        >
                          Inspect {risk.subject_type.replaceAll("_", " ")}
                        </button>
                      )}
                    </div>
                    <p className="mt-2 text-sm text-slate-700">{risk.description}</p>
                    {risk.evidence_refs.length > 0 && (
                      <div className="mt-2 flex flex-wrap gap-1.5">
                        {risk.evidence_refs.map((ref, idx) => (
                          <span key={`${ref.type}-${ref.id}-${idx}`} className="rounded bg-slate-100 px-2 py-0.5 text-xs text-slate-700">
                            {ref.type}: {ref.label || ref.id}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* 3. Dependencies & Concentration */}
      {section === "dependencies" && (
        <div className="space-y-6">
          <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <label className="flex items-center gap-2 text-xs font-medium text-slate-600">
              Classification
              <select
                aria-label="Filter dependencies by classification"
                value={depClassification}
                onChange={(e) => setDepClassification(e.target.value)}
                className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm text-slate-800"
              >
                <option value="">All classifications</option>
                <option value="explicit">Explicit</option>
                <option value="inferred">Inferred</option>
                <option value="unknown">Unknown</option>
              </select>
            </label>
            {deps && (
              <span className="ml-auto text-xs text-slate-500">
                Explicit: {deps.summary.explicit_count} · Inferred: {deps.summary.inferred_count} · Unknown: {deps.summary.unknown_count}
              </span>
            )}
          </div>

          {deps && deps.concentrations.length > 0 && (
            <div className="space-y-2">
              <h3 className="text-sm font-semibold text-slate-900">Knowledge Concentration Signals</h3>
              <div className="grid gap-3 md:grid-cols-2">
                {deps.concentrations.map((c, idx) => (
                  <div key={`${c.concentration_type}-${c.area_id}-${idx}`} className="rounded-xl border border-amber-200 bg-amber-50/50 p-4">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-sm font-semibold text-slate-900">{c.area_label}</span>
                      <StatusBadge value={c.classification} />
                    </div>
                    <p className="mt-1 text-xs text-slate-700">{c.basis}</p>
                    <p className="mt-1 text-[11px] text-slate-500">{c.caveat}</p>
                  </div>
                ))}
              </div>
            </div>
          )}

          {deps && deps.items.length === 0 ? (
            <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-600">
              No dependencies found for the selected filter.
            </div>
          ) : (
            <div className="space-y-2">
              {(deps?.items ?? []).map((d) => (
                <div key={d.id} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="text-sm font-medium text-slate-900">
                      <span className="font-semibold">{d.source_label}</span>
                      <span className="mx-2 text-slate-400">→ ({d.relationship_type.replaceAll("_", " ")}) →</span>
                      <span className="font-semibold">{d.target_label}</span>
                    </div>
                    <div className="flex items-center gap-2">
                      <StatusBadge value={d.classification} />
                      <span className="text-xs text-slate-500">conf: {Math.round(d.confidence * 100)}%</span>
                    </div>
                  </div>
                  {d.supporting_evidence.length > 0 && (
                    <div className="mt-2 flex flex-wrap gap-1.5">
                      {d.supporting_evidence.map((ev, idx) => (
                        <span key={`${ev.type}-${ev.id}-${idx}`} className="rounded bg-slate-100 px-2 py-0.5 text-xs text-slate-700">
                          {ev.label}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* 4. Recommendations */}
      {section === "recommendations" && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <label className="flex items-center gap-2 text-xs font-medium text-slate-600">
              Status
              <select
                aria-label="Filter recommendations by status"
                value={recStatus}
                onChange={(e) => setRecStatus(e.target.value)}
                className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm text-slate-800"
              >
                <option value="open">Open</option>
                <option value="accepted">Accepted</option>
                <option value="completed">Completed</option>
                <option value="dismissed">Dismissed</option>
                <option value="expired">Expired</option>
                <option value="">All statuses</option>
              </select>
            </label>
          </div>

          {recs.length === 0 ? (
            <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-600">
              No recommendations match the selected filter.
            </div>
          ) : (
            <div className="space-y-3">
              {recs.map((rec) => (
                <div key={rec.id} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <StatusBadge value={rec.priority} />
                        <StatusBadge value={rec.status} />
                        <StatusBadge value={rec.evidence_strength} />
                      </div>
                      <h3 className="text-sm font-semibold text-slate-900">{rec.title}</h3>
                    </div>
                    {canEvaluate && rec.status === "open" && (
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => recActionMut.mutate({ id: rec.id, action: "accept" })}
                          className="rounded-md bg-slate-900 px-2.5 py-1 text-xs font-medium text-white hover:bg-slate-800"
                        >
                          Accept
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            if (window.confirm("Dismiss this recommendation?")) {
                              recActionMut.mutate({ id: rec.id, action: "dismiss" });
                            }
                          }}
                          className="rounded-md border border-slate-300 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
                        >
                          Dismiss
                        </button>
                      </div>
                    )}
                    {canEvaluate && rec.status === "accepted" && (
                      <button
                        type="button"
                        onClick={() => recActionMut.mutate({ id: rec.id, action: "complete" })}
                        className="rounded-md bg-emerald-700 px-2.5 py-1 text-xs font-medium text-white hover:bg-emerald-800"
                      >
                        Mark Complete
                      </button>
                    )}
                  </div>
                  <p className="mt-2 text-sm text-slate-700">{rec.explanation}</p>
                  <p className="mt-2 rounded bg-slate-50 px-3 py-2 text-xs text-slate-700">
                    <span className="font-semibold">Suggested action:</span> {rec.suggested_action}
                  </p>
                  {rec.evidence_refs.length > 0 && (
                    <div className="mt-2 flex flex-wrap gap-1.5">
                      {rec.evidence_refs.map((ref, idx) => (
                        <span key={`${ref.type}-${ref.id}-${idx}`} className="rounded bg-slate-100 px-2 py-0.5 text-xs text-slate-700">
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
      )}

      {/* 5. Proactive Alerts */}
      {section === "alerts" && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <label className="flex items-center gap-2 text-xs font-medium text-slate-600">
              Status
              <select
                aria-label="Filter alerts by status"
                value={alertStatus}
                onChange={(e) => setAlertStatus(e.target.value)}
                className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm text-slate-800"
              >
                <option value="">All statuses</option>
                <option value="new">New</option>
                <option value="acknowledged">Acknowledged</option>
                <option value="resolved">Resolved</option>
                <option value="dismissed">Dismissed</option>
              </select>
            </label>
            <span className="ml-auto text-xs text-slate-500">
              Unread: {unreadAlerts}
            </span>
          </div>

          {(alerts?.items ?? []).length === 0 ? (
            <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-600">
              No proactive alerts found.
            </div>
          ) : (
            <div className="space-y-3">
              {(alerts?.items ?? []).map((al) => (
                <div key={al.id} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <StatusBadge value={al.severity} />
                        <StatusBadge value={al.status} />
                        <span className="text-xs font-mono text-slate-500">{al.trigger_type}</span>
                      </div>
                      <h3 className="text-sm font-semibold text-slate-900">{al.title}</h3>
                    </div>
                    <div className="flex items-center gap-2">
                      {al.status === "new" && (
                        <button
                          type="button"
                          onClick={() => alertActionMut.mutate({ id: al.id, action: "acknowledge" })}
                          className="rounded-md bg-slate-900 px-2.5 py-1 text-xs font-medium text-white hover:bg-slate-800"
                        >
                          Acknowledge
                        </button>
                      )}
                      {(al.status === "new" || al.status === "acknowledged") && (
                        <button
                          type="button"
                          onClick={() => alertActionMut.mutate({ id: al.id, action: "resolve" })}
                          className="rounded-md border border-slate-300 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
                        >
                          Resolve
                        </button>
                      )}
                    </div>
                  </div>
                  <p className="mt-2 text-sm text-slate-700">{al.message}</p>
                  {al.resolution_reason && (
                    <p className="mt-1 text-xs text-slate-500">Resolution: {al.resolution_reason}</p>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
