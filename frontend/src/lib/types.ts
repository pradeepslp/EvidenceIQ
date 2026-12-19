export type OrgRole =
  | "owner"
  | "admin"
  | "lead_investigator"
  | "analyst"
  | "reviewer"
  | "viewer";

export type CaseRole = "lead_investigator" | "analyst" | "reviewer" | "viewer";
export type CaseStatus = "open" | "in_review" | "closed" | "archived";
export type CaseClassification = "internal" | "confidential" | "restricted" | "privileged";

export interface HealthComponent {
  status: string;
  detail: string;
}

export interface HealthResponse {
  status: "ok" | "degraded";
  service: string;
  environment: string;
  auth_mode: string;
  storage_backend: string;
  external_ai_enabled: boolean;
  database: HealthComponent;
  supabase: HealthComponent;
  timestamp: string;
}

export interface OrganizationSummary {
  id: string;
  name: string;
  slug: string;
  description: string | null;
  ai_data_processing_approved: boolean;
  ai_dpa_reference: string | null;
  ai_approved_at: string | null;
  created_at: string;
}

export interface MembershipSummary {
  organization_id: string;
  organization_name: string;
  organization_slug: string;
  role: OrgRole;
  ai_data_processing_approved: boolean;
}

export interface UserProfile {
  id: string;
  email: string;
  full_name: string;
  is_active: boolean;
  must_change_password: boolean;
  password_changed_at: string | null;
  created_at: string;
  memberships: MembershipSummary[];
}

export interface AuthResponse {
  access_token: string;
  token_type: "bearer";
  user: UserProfile;
  active_organization: OrganizationSummary;
}

export interface OrgMember {
  membership_id: string;
  user_id: string;
  email: string;
  full_name: string;
  role: OrgRole;
  is_active: boolean;
  must_change_password: boolean;
  created_at: string;
}

export interface RemoveMemberResult {
  status: "removed";
  membership_id: string;
  user_id: string;
  email: string;
  full_name: string;
  removed_role: OrgRole;
  case_memberships_revoked: number;
  sessions_invalidated: boolean;
}

export interface CaseItem {
  id: string;
  organization_id: string;
  case_number: string;
  title: string;
  description: string | null;
  status: CaseStatus;
  classification: CaseClassification;
  allow_external_ai: boolean;
  effective_role: string;
  created_by: string;
  document_count: number;
  member_count: number;
  created_at: string;
  updated_at: string;
}

export interface AuditEvent {
  id: string;
  organization_id: string | null;
  case_id: string | null;
  actor_id: string | null;
  action: string;
  resource_type: string;
  resource_id: string | null;
  outcome: string;
  metadata_json: Record<string, unknown>;
  ip_address: string | null;
  created_at: string;
}

export interface CaseMember {
  membership_id: string;
  user_id: string;
  email: string;
  full_name: string;
  role: CaseRole;
  created_at: string;
}

export type DocumentStatus =
  | "uploaded"
  | "queued"
  | "processing"
  | "extracted"
  | "analyzed"
  | "failed";

export type JobStatus = "queued" | "running" | "succeeded" | "failed" | "dead_letter";

export interface ProcessingJob {
  id: string;
  organization_id: string;
  case_id: string | null;
  document_id: string | null;
  job_type: string;
  status: JobStatus;
  attempts: number;
  max_attempts: number;
  last_error: string | null;
  payload_json: Record<string, unknown>;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface EvidenceDocument {
  id: string;
  organization_id: string;
  case_id: string;
  original_filename: string;
  mime_type: string;
  size_bytes: number;
  sha256_hash: string;
  storage_backend: string;
  page_count: number | null;
  chunk_count: number;
  total_chars: number;
  status: DocumentStatus;
  error_message: string | null;
  uploaded_by: string;
  latest_job: ProcessingJob | null;
  created_at: string;
  updated_at: string;
}

export interface DocumentPage {
  id: string;
  document_id: string;
  page_number: number;
  text_content: string;
  char_count: number;
  page_hash: string;
  created_at: string;
}

export interface IntegrityCheckResult {
  document_id: string;
  original_filename: string;
  expected_sha256: string;
  actual_sha256: string;
  verified: boolean;
  size_bytes: number;
  checked_at: string;
}

export type FindingClassification =
  | "genuine_contradiction"
  | "potential_contradiction"
  | "minor_timing_variation"
  | "different_person"
  | "different_event"
  | "different_time"
  | "different_location"
  | "uncertainty_or_hedging"
  | "contextual_difference"
  | "unverified_observation"
  | "missing_evidence"
  | "insufficient_evidence"
  | "corroborating";

export interface SourceExcerptView {
  id: string;
  document_id: string;
  document_filename: string;
  page_number: number;
  start_char: number | null;
  end_char: number | null;
  quoted_text: string;
  excerpt_hash: string;
  verified_in_source: boolean;
}

export interface FactItem {
  id: string;
  case_id: string;
  document_id: string;
  document_filename: string;
  subject: string;
  predicate: string;
  object_value: string;
  statement: string;
  actor_names: string[];
  event_time_text: string | null;
  location_text: string | null;
  uncertainty_level: string;
  confidence: number | null;
  is_potential_finding: boolean;
  status: string;
  model_run_id: string | null;
  source_excerpt: SourceExcerptView | null;
  created_at: string;
}

export interface FindingItem {
  id: string;
  case_id: string;
  model_run_id: string | null;
  classification: FindingClassification;
  title: string;
  summary: string;
  rationale: string;
  distinction_notes: string | null;
  uncertainty_and_limitations: string;
  confidence: number | null;
  is_potential_finding: boolean;
  status: string;
  supersedes_finding_id: string | null;
  supporting_document_ids: string[];
  page_references: string[];
  fact_a: FactItem | null;
  fact_b: FactItem | null;
  excerpt_a: SourceExcerptView | null;
  excerpt_b: SourceExcerptView | null;
  created_at: string;
  updated_at: string;
}

export interface ResolvedEntity {
  canonical_name: string;
  entity_type: string;
  aliases: string[];
  mention_count: number;
  document_ids: string[];
  page_refs: string[];
  ambiguous: boolean;
  ambiguity_note: string | null;
}

export interface ModelRun {
  id: string;
  case_id: string | null;
  purpose: string;
  provider: string;
  model_name: string;
  prompt_version: string;
  data_processing_approved: boolean;
  dpa_reference: string | null;
  input_tokens: number | null;
  output_tokens: number | null;
  latency_ms: number | null;
  output_schema_valid: boolean;
  status: string;
  error_message: string | null;
  created_at: string;
}

export interface AnalyzeCaseSummary {
  model_run_id: string;
  provider: string;
  external_ai_used: boolean;
  governance_reason: string;
  documents_analyzed: number;
  facts_extracted: number;
  findings_created: number;
  entities_resolved: number;
  ambiguous_entities: string[];
  latency_ms: number;
}

export type ReviewDecision =
  | "confirmed"
  | "dismissed"
  | "escalated"
  | "needs_more_info"
  | "resolved";

export interface ChatCitation {
  label: string;
  chunk_id: string;
  document_id: string;
  document_filename: string;
  page_number: number;
  start_char: number;
  end_char: number;
  quoted_text: string;
  score: number;
  verified_in_source: boolean;
}

export interface ChatSession {
  id: string;
  case_id: string;
  user_id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface ChatMessage {
  id: string;
  session_id: string;
  role: "user" | "assistant" | "system";
  content: string;
  citations: ChatCitation[];
  abstained: boolean;
  abstention_reason: string | null;
  model_run_id: string | null;
  created_at: string;
}

export interface ReviewItem {
  id: string;
  case_id: string;
  target_type: string;
  target_id: string;
  reviewer_id: string;
  reviewer_name: string;
  decision: ReviewDecision;
  rationale: string;
  previous_status: string;
  new_status: string;
  created_at: string;
}

export interface InvestigatorNote {
  id: string;
  case_id: string;
  author_id: string | null;
  author_name: string;
  content: string;
  linked_document_id: string | null;
  linked_document_filename: string | null;
  page_number: number | null;
  created_at: string;
}

export interface TimelineEntry {
  id: string;
  entry_type: string;
  title: string;
  detail: string | null;
  actor_name: string | null;
  outcome: string;
  metadata_json: Record<string, unknown>;
  created_at: string;
}
