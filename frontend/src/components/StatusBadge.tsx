interface StatusBadgeProps {
  value: string;
  kind?: "validation" | "origin" | "task" | "disposition";
}

const STYLE_MAP: Record<string, string> = {
  verified_against_source: "bg-emerald-50 text-emerald-800 border-emerald-200",
  source_verified: "bg-emerald-50 text-emerald-800 border-emerald-200",
  verified_by_member: "bg-emerald-50 text-emerald-800 border-emerald-200",
  human_reviewed: "bg-emerald-50 text-emerald-800 border-emerald-200",
  parsed: "bg-emerald-50 text-emerald-800 border-emerald-200",
  clean: "bg-emerald-50 text-emerald-800 border-emerald-200",
  processed: "bg-emerald-50 text-emerald-800 border-emerald-200",
  succeeded: "bg-emerald-50 text-emerald-800 border-emerald-200",
  approved: "bg-emerald-50 text-emerald-800 border-emerald-200",
  accepted: "bg-emerald-50 text-emerald-800 border-emerald-200",
  published: "bg-emerald-50 text-emerald-800 border-emerald-200",
  resolved: "bg-emerald-50 text-emerald-800 border-emerald-200",
  completed: "bg-emerald-50 text-emerald-800 border-emerald-200",
  active: "bg-emerald-50 text-emerald-800 border-emerald-200",
  directly_supported: "bg-emerald-50 text-emerald-800 border-emerald-200",
  partially_supported: "bg-amber-50 text-amber-800 border-amber-200",
  conflicting_evidence: "bg-rose-50 text-rose-800 border-rose-200",
  insufficient_evidence: "bg-slate-100 text-slate-700 border-slate-300",
  unresolved: "bg-amber-50 text-amber-800 border-amber-200",
  pending: "bg-amber-50 text-amber-800 border-amber-200",
  queued: "bg-sky-50 text-sky-800 border-sky-200",
  queued_for_ingestion: "bg-sky-50 text-sky-800 border-sky-200",
  running: "bg-sky-50 text-sky-800 border-sky-200",
  retry_scheduled: "bg-amber-50 text-amber-800 border-amber-200",
  no_meaningful_text: "bg-amber-50 text-amber-900 border-amber-300",
  no_claims: "bg-slate-100 text-slate-700 border-slate-200",
  skipped: "bg-slate-100 text-slate-600 border-slate-200",
  failed: "bg-rose-50 text-rose-800 border-rose-200",
  parse_failed: "bg-rose-50 text-rose-800 border-rose-200",
  cancelled: "bg-slate-100 text-slate-500 border-slate-200",
  open: "bg-amber-50 text-amber-800 border-amber-200",
  model_derived_not_source_verified: "bg-indigo-50 text-indigo-800 border-indigo-200",
  ai_derived: "bg-indigo-50 text-indigo-800 border-indigo-200",
  ai_extracted: "bg-indigo-50 text-indigo-800 border-indigo-200",
  draft: "bg-slate-100 text-slate-700 border-slate-200",
  in_progress: "bg-sky-50 text-sky-800 border-sky-200",
  continue_as_is: "bg-sky-50 text-sky-800 border-sky-200",
  needs_rework: "bg-amber-50 text-amber-800 border-amber-200",
  blocked: "bg-rose-50 text-rose-800 border-rose-200",
  contradicted: "bg-rose-50 text-rose-800 border-rose-200",
  flagged: "bg-rose-50 text-rose-800 border-rose-200",
  rejected: "bg-rose-50 text-rose-800 border-rose-200",
  drop: "bg-rose-50 text-rose-800 border-rose-200",
  superseded: "bg-slate-100 text-slate-500 border-slate-200 line-through",
  ai_generated_interpretation: "bg-indigo-50 text-indigo-800 border-indigo-200",
  observed_in_record: "bg-slate-100 text-slate-700 border-slate-200",
  verified_source_fact: "bg-emerald-50 text-emerald-800 border-emerald-200",
  inferred_responsibility: "bg-amber-50 text-amber-800 border-amber-200",
  unknown: "bg-slate-100 text-slate-600 border-slate-300",
  generated: "bg-sky-50 text-sky-800 border-sky-200",
  under_review: "bg-amber-50 text-amber-800 border-amber-200",
  changes_requested: "bg-rose-50 text-rose-800 border-rose-200",
  approved_without_departing_member: "bg-amber-50 text-amber-900 border-amber-300",
  synced: "bg-emerald-50 text-emerald-800 border-emerald-200",
  confirmed: "bg-emerald-50 text-emerald-800 border-emerald-200",
  verified: "bg-emerald-50 text-emerald-800 border-emerald-200",
  merged: "bg-indigo-50 text-indigo-800 border-indigo-200",
  partial: "bg-amber-50 text-amber-800 border-amber-200",
  suggested: "bg-amber-50 text-amber-800 border-amber-200",
  syncing: "bg-sky-50 text-sky-800 border-sky-200",
  configured: "bg-slate-100 text-slate-700 border-slate-200",
  manual: "bg-slate-100 text-slate-700 border-slate-200",
  error: "bg-rose-50 text-rose-800 border-rose-200",
  unavailable: "bg-rose-50 text-rose-800 border-rose-200",
  disconnected: "bg-slate-100 text-slate-500 border-slate-200",
  security_sensitive: "bg-rose-50 text-rose-800 border-rose-200",
  db_migration: "bg-amber-50 text-amber-800 border-amber-200",
  documentation: "bg-emerald-50 text-emerald-800 border-emerald-200",
};

export function StatusBadge({ value, kind }: StatusBadgeProps) {
  const classes =
    STYLE_MAP[value] ?? "bg-slate-100 text-slate-700 border-slate-200";
  const prefix = kind === "origin" ? "origin: " : kind === "disposition" ? "disposition: " : "";
  return (
    <span
      className={`inline-flex items-center whitespace-nowrap rounded-full border px-2 py-0.5 text-[11px] font-medium tracking-tight ${classes}`}
    >
      {prefix}
      {value.replaceAll("_", " ")}
    </span>
  );
}
