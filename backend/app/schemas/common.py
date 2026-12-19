"""Pydantic request and response schemas for Phase 1 API."""

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field

OrgRole = Literal["owner", "admin", "lead_investigator", "analyst", "reviewer", "viewer"]
CaseRole = Literal["lead_investigator", "analyst", "reviewer", "viewer"]
CaseStatus = Literal["open", "in_review", "closed", "archived"]


class HealthComponent(BaseModel):
    status: str
    detail: str


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    service: str
    environment: str
    auth_mode: str
    storage_backend: str
    external_ai_enabled: bool
    database: HealthComponent
    supabase: HealthComponent
    timestamp: datetime


class OrganizationSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    slug: str
    description: Optional[str] = None
    ai_data_processing_approved: bool
    ai_dpa_reference: Optional[str] = None
    ai_approved_at: Optional[datetime] = None
    created_at: datetime


class MembershipSummary(BaseModel):
    organization_id: str
    organization_name: str
    organization_slug: str
    role: OrgRole
    ai_data_processing_approved: bool


class UserProfile(BaseModel):
    id: str
    email: EmailStr
    full_name: str
    is_active: bool
    must_change_password: bool = False
    password_changed_at: Optional[datetime] = None
    created_at: datetime
    memberships: List[MembershipSummary] = Field(default_factory=list)


class RegisterRequest(BaseModel):
    organization_name: str = Field(min_length=2, max_length=200)
    organization_description: Optional[str] = Field(default=None, max_length=1000)
    full_name: str = Field(min_length=2, max_length=200)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class ChangePasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=12, max_length=128)
    confirm_password: str = Field(min_length=12, max_length=128)


class AuthResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    user: UserProfile
    active_organization: OrganizationSummary


class AddOrgMemberRequest(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=200)
    password: str = Field(min_length=8, max_length=128)
    role: OrgRole = "analyst"


class UpdateOrgMemberRoleRequest(BaseModel):
    role: OrgRole


class OrgMemberResponse(BaseModel):
    membership_id: str
    user_id: str
    email: EmailStr
    full_name: str
    role: OrgRole
    is_active: bool
    must_change_password: bool = False
    created_at: datetime


class RemoveMemberResponse(BaseModel):
    status: Literal["removed"] = "removed"
    membership_id: str
    user_id: str
    email: EmailStr
    full_name: str
    removed_role: OrgRole
    case_memberships_revoked: int
    sessions_invalidated: bool


class UpdateOrgAIGovernanceRequest(BaseModel):
    ai_data_processing_approved: bool
    ai_dpa_reference: Optional[str] = Field(default=None, max_length=200)


class CreateCaseRequest(BaseModel):
    organization_id: Optional[str] = None
    case_number: str = Field(min_length=2, max_length=64)
    title: str = Field(min_length=3, max_length=300)
    description: Optional[str] = Field(default=None, max_length=4000)
    classification: Literal["internal", "confidential", "restricted", "privileged"] = "confidential"
    allow_external_ai: bool = False


class UpdateCaseRequest(BaseModel):
    title: Optional[str] = Field(default=None, min_length=3, max_length=300)
    description: Optional[str] = Field(default=None, max_length=4000)
    status: Optional[CaseStatus] = None
    classification: Optional[Literal["internal", "confidential", "restricted", "privileged"]] = None
    allow_external_ai: Optional[bool] = None


class CaseMemberResponse(BaseModel):
    membership_id: str
    user_id: str
    email: EmailStr
    full_name: str
    role: CaseRole
    created_at: datetime


class AddCaseMemberRequest(BaseModel):
    user_id: str
    role: CaseRole = "analyst"


class CaseResponse(BaseModel):
    id: str
    organization_id: str
    case_number: str
    title: str
    description: Optional[str] = None
    status: CaseStatus
    classification: str
    allow_external_ai: bool
    effective_role: str
    created_by: str
    document_count: int = 0
    member_count: int = 0
    created_at: datetime
    updated_at: datetime


class AuditEventResponse(BaseModel):
    id: str
    organization_id: Optional[str] = None
    case_id: Optional[str] = None
    actor_id: Optional[str] = None
    action: str
    resource_type: str
    resource_id: Optional[str] = None
    outcome: str
    metadata_json: Dict[str, Any] = Field(default_factory=dict)
    ip_address: Optional[str] = None
    created_at: datetime


# ----------------------------------------------------------------------------
# Phase 2 — Evidence Management & Async Processing Schemas
# ----------------------------------------------------------------------------
class ProcessingJobResponse(BaseModel):
    id: str
    organization_id: str
    case_id: Optional[str] = None
    document_id: Optional[str] = None
    job_type: str
    status: Literal["queued", "running", "succeeded", "failed", "dead_letter"]
    attempts: int
    max_attempts: int
    last_error: Optional[str] = None
    payload_json: Dict[str, Any] = Field(default_factory=dict)
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


class DocumentResponse(BaseModel):
    id: str
    organization_id: str
    case_id: str
    original_filename: str
    mime_type: str
    size_bytes: int
    sha256_hash: str
    storage_backend: str
    page_count: Optional[int] = None
    chunk_count: int = 0
    total_chars: int = 0
    status: Literal["uploaded", "queued", "processing", "extracted", "analyzed", "failed"]
    error_message: Optional[str] = None
    uploaded_by: str
    latest_job: Optional[ProcessingJobResponse] = None
    created_at: datetime
    updated_at: datetime


class DocumentPageResponse(BaseModel):
    id: str
    document_id: str
    page_number: int
    text_content: str
    char_count: int
    page_hash: str
    created_at: datetime


class IntegrityCheckResponse(BaseModel):
    document_id: str
    original_filename: str
    expected_sha256: str
    actual_sha256: str
    verified: bool
    size_bytes: int
    checked_at: datetime


# ----------------------------------------------------------------------------
# Phase 3 — Hybrid AI Intelligence Schemas
# ----------------------------------------------------------------------------
FindingClassification = Literal[
    "genuine_contradiction",
    "potential_contradiction",
    "minor_timing_variation",
    "different_person",
    "different_event",
    "different_time",
    "different_location",
    "uncertainty_or_hedging",
    "contextual_difference",
    "unverified_observation",
    "missing_evidence",
    "insufficient_evidence",
    "corroborating",
]


class SourceExcerptView(BaseModel):
    id: str
    document_id: str
    document_filename: str
    page_number: int
    start_char: Optional[int] = None
    end_char: Optional[int] = None
    quoted_text: str
    excerpt_hash: str
    verified_in_source: bool


class FactResponse(BaseModel):
    id: str
    case_id: str
    document_id: str
    document_filename: str
    subject: str
    predicate: str
    object_value: str
    statement: str
    actor_names: List[str] = Field(default_factory=list)
    event_time_text: Optional[str] = None
    location_text: Optional[str] = None
    uncertainty_level: str
    confidence: Optional[float] = None
    is_potential_finding: bool
    status: str
    model_run_id: Optional[str] = None
    source_excerpt: Optional[SourceExcerptView] = None
    created_at: datetime


class FindingResponse(BaseModel):
    id: str
    case_id: str
    model_run_id: Optional[str] = None
    classification: FindingClassification
    title: str
    summary: str
    rationale: str
    distinction_notes: Optional[str] = None
    uncertainty_and_limitations: str
    confidence: Optional[float] = None
    is_potential_finding: bool
    status: str
    supersedes_finding_id: Optional[str] = None
    supporting_document_ids: List[str] = Field(default_factory=list)
    page_references: List[str] = Field(default_factory=list)
    fact_a: Optional[FactResponse] = None
    fact_b: Optional[FactResponse] = None
    excerpt_a: Optional[SourceExcerptView] = None
    excerpt_b: Optional[SourceExcerptView] = None
    created_at: datetime
    updated_at: datetime


class ResolvedEntityResponse(BaseModel):
    canonical_name: str
    entity_type: str
    aliases: List[str] = Field(default_factory=list)
    mention_count: int
    document_ids: List[str] = Field(default_factory=list)
    page_refs: List[str] = Field(default_factory=list)
    ambiguous: bool
    ambiguity_note: Optional[str] = None


class ModelRunResponse(BaseModel):
    id: str
    case_id: Optional[str] = None
    purpose: str
    provider: str
    model_name: str
    prompt_version: str
    data_processing_approved: bool
    dpa_reference: Optional[str] = None
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    latency_ms: Optional[int] = None
    output_schema_valid: bool
    status: str
    error_message: Optional[str] = None
    created_at: datetime


class AnalyzeCaseResponse(BaseModel):
    model_run_id: str
    provider: str
    external_ai_used: bool
    governance_reason: str
    documents_analyzed: int
    facts_extracted: int
    findings_created: int
    entities_resolved: int
    ambiguous_entities: List[str] = Field(default_factory=list)
    latency_ms: int


# ----------------------------------------------------------------------------
# Phase 4 — Cited RAG Chat, Finding Reviews, Notes & Activity Timeline
# ----------------------------------------------------------------------------
ReviewDecision = Literal["confirmed", "dismissed", "escalated", "needs_more_info", "resolved"]


class ChatCitation(BaseModel):
    label: str
    chunk_id: str
    document_id: str
    document_filename: str
    page_number: int
    start_char: int
    end_char: int
    quoted_text: str
    score: float
    verified_in_source: bool


class CreateChatSessionRequest(BaseModel):
    title: str = Field(default="New Investigation Session", min_length=2, max_length=200)


class ChatSessionResponse(BaseModel):
    id: str
    case_id: str
    user_id: str
    title: str
    created_at: datetime
    updated_at: datetime


class AskQuestionRequest(BaseModel):
    question: str = Field(min_length=2, max_length=2000)
    document_id: Optional[str] = None


class ChatMessageResponse(BaseModel):
    id: str
    session_id: str
    role: Literal["user", "assistant", "system"]
    content: str
    citations: List[ChatCitation] = Field(default_factory=list)
    abstained: bool
    abstention_reason: Optional[str] = None
    model_run_id: Optional[str] = None
    created_at: datetime


class RetrievalQueryRequest(BaseModel):
    query: str = Field(min_length=2, max_length=1000)
    top_k: int = Field(default=6, ge=1, le=20)
    document_id: Optional[str] = None


class RetrievedChunkResponse(BaseModel):
    chunk_id: str
    document_id: str
    document_filename: str
    page_number: int
    start_char: int
    end_char: int
    quoted_text: str
    score: float
    lexical_score: float
    vector_score: float
    exact_ref_match: bool
    verified_in_source: bool


class CreateReviewRequest(BaseModel):
    decision: ReviewDecision
    rationale: str = Field(min_length=5, max_length=2000)


class ReviewResponse(BaseModel):
    id: str
    case_id: str
    target_type: str
    target_id: str
    reviewer_id: str
    reviewer_name: str
    decision: ReviewDecision
    rationale: str
    previous_status: str
    new_status: str
    created_at: datetime


class CreateNoteRequest(BaseModel):
    content: str = Field(min_length=3, max_length=4000)
    linked_document_id: Optional[str] = None
    page_number: Optional[int] = Field(default=None, ge=1)


class NoteResponse(BaseModel):
    id: str
    case_id: str
    author_id: Optional[str] = None
    author_name: str
    content: str
    linked_document_id: Optional[str] = None
    linked_document_filename: Optional[str] = None
    page_number: Optional[int] = None
    created_at: datetime


class TimelineEntryResponse(BaseModel):
    id: str
    entry_type: str
    title: str
    detail: Optional[str] = None
    actor_name: Optional[str] = None
    outcome: str
    metadata_json: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime



