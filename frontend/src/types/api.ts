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
  created_at: string;
  updated_at: string;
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
  supporting_text: string;
  semantic_support_assessed: boolean;
  superseded_by_id: string | null;
}

export interface SourceItem {
  id: string;
  source_type: string;
  title: string;
  version: string;
  origin: string;
  processing_status: string;
  content: string;
}

export interface HandoverSummary {
  id: string;
  title: string;
  departing_user_id: string;
  status: string;
  current_version_number: number;
  created_at: string;
}

export interface NotificationItem {
  id: string;
  event_type: string;
  message: string;
  is_read: boolean;
  created_at: string;
}
