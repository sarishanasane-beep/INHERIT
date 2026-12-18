export interface User {
  id: string;
  email: string;
  display_name: string;
}

export interface Organization {
  id: string;
  name: string;
  slug: string;
  owner_user_id: string;
  ai_daily_token_limit: number;
  role: string | null;
}

export interface OrgMemberItem {
  id: string;
  organization_id: string;
  user_id: string;
  email: string;
  display_name: string;
  role: string;
}

export interface Project {
  id: string;
  organization_id: string;
  name: string;
  slug: string;
  description: string;
  goals: string;
  tech_stack: string;
  status: string;
  repository_url: string | null;
  role: string | null;
}

export interface ProjectMemberItem {
  id: string;
  organization_id: string;
  project_id: string;
  user_id: string;
  email: string;
  display_name: string;
  role: string;
}

export interface TaskItem {
  id: string;
  organization_id: string;
  project_id: string;
  title: string;
  description: string;
  status: "backlog" | "to_do" | "in_progress" | "in_review" | "blocked" | "completed" | "cancelled";
  priority: "low" | "medium" | "high" | "urgent";
  assignee_user_id: string | null;
  creator_user_id: string;
  due_date?: string | null;
  created_at: string;
  updated_at: string;
}

export interface TaskDependencyItem {
  id: string;
  task_id: string;
  depends_on_task_id: string;
  depends_on_title: string;
  depends_on_status: string;
}

export interface TaskHistoryItem {
  id: string;
  task_id: string;
  actor_user_id: string;
  field_name: string;
  old_value: string | null;
  new_value: string | null;
  created_at: string;
}

export interface DocumentItem {
  id: string;
  organization_id: string;
  project_id: string;
  title: string;
  description: string;
  document_type: string;
  current_version: number;
  mime_type: string;
  file_size: number;
  checksum: string;
  processing_status: string;
  parse_status?: string;
  extraction_status?: string;
  parser_name?: string | null;
  parser_version?: string | null;
  chunk_count?: number;
  ingestion_error?: string | null;
  scan_status?: string;
  scan_engine?: string | null;
  latest_job_id?: string | null;
  created_at: string;
}

export interface DocumentVersionItem {
  id: string;
  version_number: number;
  checksum: string;
  file_size: number;
  parse_status?: string;
  extraction_status?: string;
  parser_name?: string | null;
  parser_version?: string | null;
  chunker_version?: string | null;
  page_count?: number | null;
  chunk_count?: number;
  ingestion_error?: string | null;
  scan_status?: string;
  scan_engine?: string | null;
  created_at: string;
}

export interface SourceChunkItem {
  id: string;
  source_id: string;
  document_id?: string | null;
  document_version_id?: string | null;
  chunk_index: number;
  content: string;
  content_checksum: string;
  page_number?: number | null;
  section_title?: string | null;
  row_range?: string | null;
  start_char: number;
  end_char: number;
  token_estimate: number;
  parser_version: string;
  chunker_version: string;
  created_at: string;
}

export interface BackgroundJobItem {
  id: string;
  organization_id: string;
  project_id?: string | null;
  job_type: string;
  status: string;
  attempt_count: number;
  max_attempts: number;
  idempotency_key?: string | null;
  error_category?: string | null;
  safe_error_message?: string | null;
  started_at?: string | null;
  completed_at?: string | null;
  created_at: string;
}

export interface DecisionItem {
  id: string;
  title: string;
  context: string;
  problem: string;
  alternatives: string[];
  chosen_solution: string;
  rationale: string;
  consequences: string;
  status: string;
  supporting_source_ids: string[];
  created_at: string;
}

export interface OpenQuestionItem {
  id: string;
  question: string;
  description: string;
  status: "open" | "in_progress" | "resolved" | "closed";
  priority: string;
  assigned_user_id?: string | null;
  resolution_summary: string | null;
  created_at: string;
}

export interface KnowledgeFactItem {
  id: string;
  record_kind: string;
  claim_type: string;
  claim_text: string;
  origin: string;
  validation_status: string;
  review_status: string;
  source_ids: string[];
  supporting_fact_ids?: string[];
  supporting_text: string;
  derivation_description?: string;
  semantic_support_assessed: boolean;
  superseded_by_id: string | null;
  chunk_id?: string | null;
  location_label?: string | null;
  contradicts_fact_ids?: string[];
  model_id?: string | null;
  prompt_version?: string | null;
}

export interface SourceItem {
  id: string;
  source_type: string;
  title: string;
  version: string;
  origin: string;
  processing_status: string;
  parser_name?: string | null;
  parser_version?: string | null;
  chunker_version?: string | null;
  content: string;
  created_at?: string;
}

export interface CorrectionRequestItem {
  id: string;
  fact_id: string;
  status: string;
  reason: string;
  original_claim_snapshot?: string;
  suggested_correction: string;
  resolution_notes?: string | null;
  created_at: string;
}

export interface KnowledgeFactDetailItem extends KnowledgeFactItem {
  cited_chunk?: {
    id: string;
    source_id: string;
    chunk_index: number;
    content: string;
    page_number?: number | null;
    section_title?: string | null;
    row_range?: string | null;
    start_char: number;
    end_char: number;
  } | null;
  sources: SourceItem[];
  corrections: CorrectionRequestItem[];
}

export interface ConversationItem {
  id: string;
  organization_id: string;
  project_id: string;
  title: string;
  visibility: string;
  mode?: "general" | "project_intelligence";
  owner_user_id: string;
  created_at: string;
  updated_at?: string;
}

export interface AssistantCitation {
  evidence_id?: string | null;
  record_id: string;
  record_type: string;
  title: string;
  origin?: string | null;
  validation_status?: string | null;
  review_status?: string | null;
  superseded?: boolean;
  source_id?: string | null;
  chunk_id?: string | null;
  document_id?: string | null;
  document_version?: string | null;
  location_label?: string | null;
  excerpt?: string | null;
  checksum_or_version?: string | null;
}

export interface AssistantClaimItem {
  claim_text: string;
  support_classification: string;
  evidence_ids: string[];
  citation_record_ids: string[];
  semantic_support_assessed: boolean;
}

export interface AssistantCitationDetail extends AssistantCitation {
  source_title?: string | null;
  source_content?: string | null;
  chunk_content?: string | null;
  page_number?: number | null;
  section_title?: string | null;
  row_range?: string | null;
  start_char?: number | null;
  end_char?: number | null;
}

export interface MessageItem {
  id: string;
  conversation_id: string;
  author_user_id: string | null;
  role: string;
  content: string;
  citations: AssistantCitation[];
  uncertainty_note?: string | null;
  shared_to_project: boolean;
  uncertainty_classification?: string | null;
  uncertainty_label?: string | null;
  abstained?: boolean;
  abstention_reason?: string | null;
  claims?: AssistantClaimItem[];
  follow_up_questions?: string[];
  provider?: string | null;
  model?: string | null;
  prompt_version?: string | null;
  created_at: string;
}

export interface CodeComponentItem {
  id: string;
  name: string;
  component_type: string;
  repo_path: string;
  description: string;
  owner_user_id: string | null;
  source_ref: string | null;
  project_repository_id?: string | null;
  evidence_source_id?: string | null;
  verification_status?: string;
  last_synced_at?: string | null;
  metadata?: {
    categories?: string[];
    static_imports?: string[];
    commit_touches?: number;
    has_doc_or_decision_link?: boolean;
    [key: string]: unknown;
  };
}

export interface CodeRelationshipItem {
  id: string;
  source_component_id: string;
  target_component_id: string;
  relationship_type: string;
  evidence_source_id: string | null;
  project_repository_id?: string | null;
  confidence?: number;
  verification_status?: string;
  evidence_detail?: string | null;
}

export interface KnowledgeRiskSignal {
  signal_type: string;
  severity: string;
  label: string;
  title: string;
  description: string;
  subject_type: string;
  subject_ref: string;
  evidence_ids: string[];
}

export interface CodeMapData {
  components: CodeComponentItem[];
  relationships: CodeRelationshipItem[];
  knowledge_risks?: KnowledgeRiskSignal[];
  limitations: string[];
}

export interface RepositorySyncRunItem {
  id: string;
  status: string;
  commits_fetched: number;
  pulls_fetched: number;
  files_processed: number;
  api_requests_made: number;
  bytes_fetched: number;
  error_category: string | null;
  error_message: string | null;
  started_at: string | null;
  completed_at: string | null;
}

export interface ProjectRepositoryItem {
  id: string;
  owner: string;
  repo_name: string;
  full_name: string;
  repo_url: string;
  default_branch: string;
  visibility: string;
  description: string;
  connection_status: string;
  sync_cursor_sha: string | null;
  last_synced_at: string | null;
  last_error: string | null;
  metadata: Record<string, unknown>;
  latest_sync_run: RepositorySyncRunItem | null;
}

export interface ContributionLinkItem {
  id: string;
  project_repository_id: string;
  contribution_type: string;
  contribution_id: string;
  target_type: string;
  target_id: string;
  target_label: string;
  link_status: string;
  origin: string;
  confidence: number;
  rationale: string;
  evidence_source_ids: string[];
  reviewed_by_user_id: string | null;
  reviewed_at: string | null;
  review_notes: string | null;
  created_at: string;
}

export interface RepositoryChangedFileItem {
  id: string;
  file_path: string;
  previous_path: string | null;
  directory_path: string;
  change_status: string;
  additions: number;
  deletions: number;
  diff_excerpt: string;
  diff_truncated: boolean;
  categories: string[];
  static_imports: string[];
  source_record_id: string | null;
}

export interface RepositoryCommitItem {
  id: string;
  project_repository_id: string;
  sha: string;
  branch: string;
  title: string;
  message: string;
  author_name: string;
  author_login: string | null;
  committed_at: string | null;
  html_url: string;
  additions: number;
  deletions: number;
  changed_files_count: number;
  classification_tags: string[];
  source_record_id: string | null;
  links: ContributionLinkItem[];
  files?: RepositoryChangedFileItem[];
}

export interface RepositoryPullRequestItem {
  id: string;
  project_repository_id: string;
  pr_number: number;
  title: string;
  description: string;
  state: string;
  is_merged: boolean;
  author_login: string | null;
  base_branch: string;
  head_branch: string;
  html_url: string;
  opened_at: string | null;
  merged_at: string | null;
  classification_tags: string[];
  commit_shas: string[];
  source_record_id: string | null;
  links: ContributionLinkItem[];
  files?: RepositoryChangedFileItem[];
}

export interface HandoverSummary {
  id: string;
  title: string;
  departing_user_id: string;
  created_by_user_id?: string;
  handover_reason?: string;
  expected_transition_date?: string | null;
  incoming_user_id?: string | null;
  reviewer_user_id?: string | null;
  relevant_responsibilities?: string[];
  initiator_notes?: string;
  status: string;
  current_version_number: number;
  created_at: string;
}

export interface HandoverVersionItem {
  id: string;
  version_number: number;
  status: string;
  is_immutable: boolean;
  change_summary: string;
  review_notes?: string;
  reviewed_by_user_id?: string | null;
  submitted_for_review_at?: string | null;
  approved_without_departing_member?: boolean;
  content?: Record<string, unknown>;
  sources?: string[];
  onboarding_plan?: Record<string, unknown>;
  items: Array<{
    id: string;
    task_id: string;
    task_status_snapshot: string;
    disposition: string;
    rationale?: string;
    proposed_owner_user_id?: string | null;
    ownership_confirmed?: boolean;
    ownership_transferred_at?: string | null;
    required_next_action?: string;
    supporting_source_ids?: string[];
  }>;
  approvals: Array<{
    id: string;
    approval_type: string;
    approver_user_id?: string;
    reason: string;
    created_at?: string;
  }>;
}

export interface HandoverGrantItem {
  id: string;
  handover_version_id: string;
  grantee_user_id: string;
  grantee_email: string;
  grantee_display_name: string;
  expires_at: string;
  revoked_at: string | null;
  scope?: Record<string, boolean>;
  created_at: string;
}

export interface OnboardingData {
  handover_id: string;
  title: string;
  version_id: string;
  version_number: number;
  content: Record<string, unknown>;
  task_dispositions: Array<{
    task_id: string;
    task_status_snapshot: string;
    disposition: string;
    rationale: string;
    proposed_owner_user_id?: string | null;
    ownership_confirmed?: boolean;
    required_next_action?: string;
  }>;
  starter_plan: Array<{
    day: string;
    focus: string;
  }>;
  day_1_plan?: {
    personalized_for_role?: string;
    project_overview?: Record<string, unknown>;
    key_responsibilities?: unknown[];
    important_documentation?: Array<{ document_id: string; title: string; why_it_matters: string; source_ids: string[] }>;
    important_decisions?: Array<{ id: string; title: string; status: string; why_it_matters: string; source_ids: string[] }>;
    relevant_repositories?: Array<{ id: string; full_name: string; default_branch: string }>;
    critical_code_areas?: Array<{ id: string; name: string; repo_path?: string; component_type?: string }>;
    active_tasks?: Array<{ task_id?: string; title?: string; status?: string }>;
    immediate_blockers?: Array<{ task_id: string; title: string; status: string; unresolved_dependency_ids?: string[] }>;
    coordination_contacts?: Array<{ user_id: string; display_name: string; role: string }>;
    important_unanswered_questions?: Array<{ id: string; question: string; status: string }>;
    adjusted_focus?: string[];
  };
  week_1_plan?: {
    tasks_to_understand?: Array<Record<string, unknown>>;
    tasks_to_continue?: Array<Record<string, unknown>>;
    dependencies_to_resolve?: Array<Record<string, unknown>>;
    architecture_areas_to_inspect?: Array<Record<string, unknown>>;
    decisions_to_review?: Array<Record<string, unknown>>;
    open_questions_to_investigate?: Array<Record<string, unknown>>;
    knowledge_gaps_to_clarify?: Array<Record<string, unknown>>;
    suggested_checkpoints?: string[];
    adjusted_focus?: string[];
    adjustment_notes?: string;
    deadline_policy?: string;
  };
  onboarding_adjustments?: {
    day_1_focus?: string[];
    week_1_focus?: string[];
    checkpoints?: string[];
    notes?: string;
  };
  access_grant?: {
    grant_id: string | null;
    expires_at: string | null;
    scope: Record<string, boolean>;
    is_temporary: boolean;
  };
  approved_without_departing_member?: boolean;
  approval_disclosure?: string | null;
  acknowledged: boolean;
}

export interface HandoverAskResponse {
  handover_id: string;
  conversation_id: string;
  visibility: string;
  message_id: string;
  answer: string;
  uncertainty_note?: string | null;
  uncertainty_classification: string;
  uncertainty_label: string;
  abstained: boolean;
  abstention_reason?: string | null;
  claims: AssistantClaimItem[];
  follow_up_questions: string[];
  citations: AssistantCitation[];
  evidence_count: number;
  speaker_disclosure: string;
  escalation_question_suggestion?: string | null;
}

export interface MemberKnowledgeCard {
  id: string;
  user_id: string;
  display_name?: string;
  project_role?: string;
  responsibilities: string[];
  owned_components: string[];
  owned_component_details?: Array<{
    id: string;
    name: string;
    component_type: string;
    repo_path: string;
    verification_status: string;
  }>;
  open_work: Array<{
    task_id: string;
    title: string;
    status: string;
    priority?: string;
    due_date?: string | null;
    is_overdue?: boolean;
  }>;
  completed_work?: Array<{ task_id: string; title: string; status: string }>;
  created_tasks?: Array<{ task_id: string; title: string; status: string }>;
  dependencies?: Array<{
    task_id: string;
    task_title: string;
    depends_on_task_id: string;
    depends_on_title: string;
    depends_on_status: string;
  }>;
  decisions?: Array<{
    id: string;
    title: string;
    status: string;
    rationale_present: boolean;
    supporting_source_ids: string[];
  }>;
  open_questions?: Array<{ id: string; question: string; status: string; priority: string }>;
  documents?: Array<{ id: string; title: string; document_type: string }>;
  shared_conversations?: Array<{ id: string; title: string; visibility: string }>;
  github_contributions?: {
    commits: Array<{ id: string; sha: string; title: string; author_login?: string | null; ownership_note?: string }>;
    pull_requests: Array<{ id: string; pr_number: number; title: string; state: string }>;
    code_relationships: Array<{ relationship_type: string; source_name: string; target_name: string; verification_status: string }>;
  };
  approved_handovers?: Array<{ id: string; title: string; status: string; version: number }>;
  substantive_claims?: Array<{
    statement: string;
    claim_classification: string;
    origin: string;
    validation_status?: string;
    source_ids: string[];
    subject_id?: string;
  }>;
  knowledge_coverage?: {
    strong_evidence_areas?: string[];
    limited_evidence_areas?: string[];
    responsibilities_without_backup?: string[];
    unresolved_work_count?: number;
    blocked_work_count?: number;
    overdue_work_count?: number;
    decisions_lacking_rationale?: Array<{ id: string; title: string; status: string; reason: string }>;
    knowledge_requiring_transfer?: string[];
    methodology?: string;
  };
  supporting_source_ids: string[];
  privacy_guarantee?: string;
  dispute_notes: string | null;
  last_refreshed_at?: string | null;
  note: string;
}

export interface NotificationItem {
  id: string;
  event_type: string;
  message: string;
  is_read: boolean;
  created_at: string;
}

export interface RiskEvidenceRef {
  type: string;
  id: string;
  label: string;
}

export interface ProjectRiskItem {
  id: string;
  organization_id: string;
  project_id: string;
  risk_key: string;
  category: "documentation" | "ownership" | "knowledge_coverage" | "freshness" | "consistency";
  risk_type: string;
  severity: "critical" | "high" | "medium" | "low";
  status: "open" | "resolved";
  title: string;
  description: string;
  subject_type: string;
  subject_id: string;
  evidence_classification: "explicit" | "inferred" | "insufficient";
  evidence_refs: RiskEvidenceRef[];
  recommended_action: string;
  first_detected_at: string;
  last_detected_at: string;
  resolved_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ProjectRiskListResponse {
  total: number;
  limit: number;
  offset: number;
  items: ProjectRiskItem[];
}

export interface ProjectRiskEvaluateResponse {
  evaluated_at: string;
  created_count: number;
  updated_count: number;
  resolved_count: number;
  open_count: number;
  items: ProjectRiskItem[];
}

export interface ProjectDependencyItem {
  id: string;
  source_type: string;
  source_id: string;
  source_label: string;
  target_type: string;
  target_id: string;
  target_label: string;
  relationship_type: string;
  classification: "explicit" | "inferred" | "unknown";
  confidence: number;
  evidence_strength: "explicit" | "inferred" | "insufficient";
  supporting_evidence: RiskEvidenceRef[];
  last_observed_at: string | null;
  risk_refs: Array<{ id: string; risk_key: string; severity: string; title: string }>;
}

export interface KnowledgeConcentrationItem {
  concentration_type: string;
  area_type: string;
  area_id: string;
  area_label: string;
  member_user_id: string;
  member_label: string;
  classification: "explicit" | "inferred";
  basis: string;
  caveat: string;
}

export interface ProjectDependenciesResponse {
  total: number;
  limit: number;
  offset: number;
  summary: {
    explicit_count: number;
    inferred_count: number;
    unknown_count: number;
    concentration_count: number;
  };
  items: ProjectDependencyItem[];
  concentrations: KnowledgeConcentrationItem[];
}

export interface HealthDimensionItem {
  dimension: string;
  label: string;
  status: "healthy" | "attention_required" | "at_risk" | "insufficient_data";
  summary: string;
  indicators: Array<{ name: string; value: number }>;
  supporting_risk_ids: string[];
  data_coverage_note: string;
}

export interface ProjectHealthResponse {
  overall_status: "healthy" | "attention_required" | "at_risk" | "insufficient_data";
  state_criteria: Record<string, string>;
  dimensions: HealthDimensionItem[];
  measured_indicators: Array<{ key: string; label: string; value: number }>;
  supporting_risk_refs: Array<{
    id: string;
    risk_key: string;
    severity: string;
    category: string;
    title: string;
  }>;
  evidence_refs: RiskEvidenceRef[];
  last_evaluated_at: string;
  data_coverage_limitations: string[];
  recommended_next_action: string;
}

export interface ProjectRecommendationItem {
  id: string;
  organization_id: string;
  project_id: string;
  recommendation_key: string;
  category: string;
  priority: "critical" | "high" | "medium" | "low";
  title: string;
  explanation: string;
  suggested_action: string;
  supporting_risk_ids: string[];
  evidence_refs: RiskEvidenceRef[];
  affected_entities: RiskEvidenceRef[];
  evidence_strength: "explicit" | "inferred" | "insufficient";
  status: "open" | "accepted" | "dismissed" | "completed" | "expired" | "superseded";
  generation_mode: string;
  invalidation_condition: string;
  acted_by_user_id: string | null;
  acted_at: string | null;
  expires_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ProjectRecommendationListResponse {
  total: number;
  limit: number;
  offset: number;
  items: ProjectRecommendationItem[];
}

export interface ProactiveAlertItem {
  id: string;
  organization_id: string;
  project_id: string;
  recipient_user_id: string;
  risk_id: string | null;
  trigger_type: string;
  severity: "critical" | "high" | "medium" | "low";
  status: "new" | "acknowledged" | "dismissed" | "resolved" | "expired";
  title: string;
  message: string;
  evidence_refs: RiskEvidenceRef[];
  idempotency_key: string;
  resolution_reason: string | null;
  acknowledged_at: string | null;
  resolved_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ProactiveAlertListResponse {
  total: number;
  limit: number;
  offset: number;
  unread_count: number;
  items: ProactiveAlertItem[];
}
