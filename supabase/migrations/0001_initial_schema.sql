-- ============================================================================
-- EvidenceIQ — Initial PostgreSQL + pgvector Schema & RLS Migration
-- File: supabase/migrations/0001_initial_schema.sql
--
-- Features:
--   - Multi-tenant organization & case isolation via Row Level Security (RLS)
--   - pgvector embeddings for cited RAG retrieval
--   - Immutable evidence metadata & SHA-256 verification constraints
--   - Append-only audit_events and reviews (mutation/deletion blocked via trigger)
--   - Non-destructive versioning for findings (supersedes_finding_id)
-- ============================================================================

CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS vector;

-- ----------------------------------------------------------------------------
-- Enums
-- ----------------------------------------------------------------------------
DO $$ BEGIN
    CREATE TYPE org_role AS ENUM (
        'owner', 'admin', 'lead_investigator', 'analyst', 'reviewer', 'viewer'
    );
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    CREATE TYPE case_role AS ENUM (
        'lead_investigator', 'analyst', 'reviewer', 'viewer'
    );
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    CREATE TYPE case_status AS ENUM (
        'open', 'in_review', 'closed', 'archived'
    );
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    CREATE TYPE document_status AS ENUM (
        'uploaded', 'queued', 'processing', 'extracted', 'analyzed', 'failed'
    );
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    CREATE TYPE finding_classification AS ENUM (
        'genuine_contradiction',
        'different_person',
        'different_event',
        'different_time',
        'different_location',
        'uncertainty_or_hedging',
        'contextual_difference',
        'insufficient_evidence',
        'corroborating'
    );
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    CREATE TYPE review_decision AS ENUM (
        'confirmed', 'dismissed', 'escalated', 'needs_more_info', 'resolved'
    );
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    CREATE TYPE job_status AS ENUM (
        'queued', 'running', 'succeeded', 'failed', 'dead_letter'
    );
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

-- ----------------------------------------------------------------------------
-- 1. Organizations & Users
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS organizations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL CHECK (length(trim(name)) >= 2),
    slug TEXT NOT NULL UNIQUE,
    description TEXT,
    ai_data_processing_approved BOOLEAN NOT NULL DEFAULT FALSE,
    ai_dpa_reference TEXT,
    ai_approved_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    supabase_auth_id UUID UNIQUE,
    email TEXT NOT NULL UNIQUE,
    full_name TEXT NOT NULL,
    password_hash TEXT, -- NULL when managed exclusively by Supabase Auth
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS organization_memberships (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role org_role NOT NULL DEFAULT 'viewer',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (organization_id, user_id)
);

-- ----------------------------------------------------------------------------
-- 2. Cases & Case Memberships
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS cases (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    case_number TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT,
    status case_status NOT NULL DEFAULT 'open',
    classification TEXT NOT NULL DEFAULT 'confidential',
    allow_external_ai BOOLEAN NOT NULL DEFAULT FALSE,
    created_by UUID NOT NULL REFERENCES users(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (organization_id, case_number)
);

CREATE TABLE IF NOT EXISTS case_memberships (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    case_id UUID NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role case_role NOT NULL DEFAULT 'viewer',
    added_by UUID REFERENCES users(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (case_id, user_id)
);

-- ----------------------------------------------------------------------------
-- 3. Documents (Immutable originals), Pages, Chunks (pgvector), Source Excerpts
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS documents (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    case_id UUID NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    original_filename TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    size_bytes BIGINT NOT NULL CHECK (size_bytes >= 0),
    sha256_hash TEXT NOT NULL CHECK (length(sha256_hash) = 64),
    storage_backend TEXT NOT NULL,
    storage_key TEXT NOT NULL UNIQUE,
    page_count INTEGER,
    status document_status NOT NULL DEFAULT 'uploaded',
    error_message TEXT,
    uploaded_by UUID NOT NULL REFERENCES users(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS document_pages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page_number INTEGER NOT NULL CHECK (page_number >= 1),
    text_content TEXT NOT NULL,
    char_count INTEGER NOT NULL DEFAULT 0,
    page_hash TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (document_id, page_number)
);

CREATE TABLE IF NOT EXISTS document_chunks (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    case_id UUID NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page_number INTEGER NOT NULL CHECK (page_number >= 1),
    chunk_index INTEGER NOT NULL,
    text_content TEXT NOT NULL,
    start_char INTEGER NOT NULL DEFAULT 0,
    end_char INTEGER NOT NULL DEFAULT 0,
    embedding vector(768),
    embedding_model TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (document_id, chunk_index)
);

CREATE TABLE IF NOT EXISTS source_excerpts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    case_id UUID NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page_number INTEGER NOT NULL CHECK (page_number >= 1),
    start_char INTEGER,
    end_char INTEGER,
    quoted_text TEXT NOT NULL,
    excerpt_hash TEXT NOT NULL,
    verified_in_source BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ----------------------------------------------------------------------------
-- 4. Model Runs (AI Governance & Provenance)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS model_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    case_id UUID REFERENCES cases(id) ON DELETE SET NULL,
    triggered_by UUID REFERENCES users(id),
    purpose TEXT NOT NULL,
    provider TEXT NOT NULL,
    model_name TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    data_processing_approved BOOLEAN NOT NULL DEFAULT FALSE,
    dpa_reference TEXT,
    input_tokens INTEGER,
    output_tokens INTEGER,
    latency_ms INTEGER,
    output_schema_valid BOOLEAN NOT NULL DEFAULT FALSE,
    status TEXT NOT NULL DEFAULT 'running',
    error_message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ----------------------------------------------------------------------------
-- 5. Facts, Findings (Potential — Not Proven Facts), & Reviews (Append-Only)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS facts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    case_id UUID NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    source_excerpt_id UUID REFERENCES source_excerpts(id),
    model_run_id UUID REFERENCES model_runs(id),
    subject TEXT NOT NULL,
    predicate TEXT NOT NULL,
    object_value TEXT NOT NULL,
    statement TEXT NOT NULL,
    actor_names JSONB NOT NULL DEFAULT '[]'::jsonb,
    event_time_text TEXT,
    location_text TEXT,
    uncertainty_level TEXT NOT NULL DEFAULT 'stated',
    confidence NUMERIC(4,3) CHECK (confidence >= 0 AND confidence <= 1),
    is_potential_finding BOOLEAN NOT NULL DEFAULT TRUE,
    status TEXT NOT NULL DEFAULT 'unreviewed',
    supersedes_fact_id UUID REFERENCES facts(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS findings (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    case_id UUID NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    model_run_id UUID REFERENCES model_runs(id),
    classification finding_classification NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    rationale TEXT NOT NULL,
    distinction_notes TEXT,
    confidence NUMERIC(4,3) CHECK (confidence >= 0 AND confidence <= 1),
    is_potential_finding BOOLEAN NOT NULL DEFAULT TRUE,
    status TEXT NOT NULL DEFAULT 'pending_review',
    fact_a_id UUID REFERENCES facts(id),
    fact_b_id UUID REFERENCES facts(id),
    excerpt_a_id UUID REFERENCES source_excerpts(id),
    excerpt_b_id UUID REFERENCES source_excerpts(id),
    supersedes_finding_id UUID REFERENCES findings(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS reviews (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    case_id UUID NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    target_type TEXT NOT NULL CHECK (target_type IN ('finding', 'fact')),
    target_id UUID NOT NULL,
    reviewer_id UUID NOT NULL REFERENCES users(id),
    decision review_decision NOT NULL,
    rationale TEXT NOT NULL,
    previous_status TEXT NOT NULL,
    new_status TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ----------------------------------------------------------------------------
-- 6. Chat Sessions & Messages (Cited RAG)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS chat_sessions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    case_id UUID NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES users(id),
    title TEXT NOT NULL DEFAULT 'New Investigation Session',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS chat_messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id UUID NOT NULL REFERENCES chat_sessions(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant', 'system')),
    content TEXT NOT NULL,
    citations_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    abstained BOOLEAN NOT NULL DEFAULT FALSE,
    abstention_reason TEXT,
    model_run_id UUID REFERENCES model_runs(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ----------------------------------------------------------------------------
-- 7. Asynchronous Processing Jobs
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS processing_jobs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    case_id UUID REFERENCES cases(id) ON DELETE CASCADE,
    document_id UUID REFERENCES documents(id) ON DELETE CASCADE,
    job_type TEXT NOT NULL,
    status job_status NOT NULL DEFAULT 'queued',
    idempotency_key TEXT UNIQUE,
    payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    last_error TEXT,
    created_by UUID REFERENCES users(id),
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ----------------------------------------------------------------------------
-- 8. Append-Only Audit Events
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS audit_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID REFERENCES organizations(id) ON DELETE SET NULL,
    case_id UUID REFERENCES cases(id) ON DELETE SET NULL,
    actor_id UUID REFERENCES users(id) ON DELETE SET NULL,
    action TEXT NOT NULL,
    resource_type TEXT NOT NULL,
    resource_id TEXT,
    outcome TEXT NOT NULL DEFAULT 'success',
    metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    ip_address TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ----------------------------------------------------------------------------
-- Indexes
-- ----------------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS idx_org_memberships_user ON organization_memberships(user_id);
CREATE INDEX IF NOT EXISTS idx_cases_org ON cases(organization_id);
CREATE INDEX IF NOT EXISTS idx_case_memberships_user ON case_memberships(user_id);
CREATE INDEX IF NOT EXISTS idx_documents_case ON documents(case_id);
CREATE INDEX IF NOT EXISTS idx_documents_sha256 ON documents(sha256_hash);
CREATE INDEX IF NOT EXISTS idx_document_pages_doc ON document_pages(document_id);
CREATE INDEX IF NOT EXISTS idx_document_chunks_case ON document_chunks(case_id);
CREATE INDEX IF NOT EXISTS idx_source_excerpts_doc_page ON source_excerpts(document_id, page_number);
CREATE INDEX IF NOT EXISTS idx_facts_case ON facts(case_id);
CREATE INDEX IF NOT EXISTS idx_findings_case_status ON findings(case_id, status);
CREATE INDEX IF NOT EXISTS idx_reviews_target ON reviews(target_type, target_id);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON processing_jobs(status, created_at);
CREATE INDEX IF NOT EXISTS idx_audit_org_created ON audit_events(organization_id, created_at DESC);

-- Vector similarity index (HNSW for pgvector >= 0.5)
CREATE INDEX IF NOT EXISTS idx_document_chunks_embedding
    ON document_chunks USING hnsw (embedding vector_cosine_ops);

-- ----------------------------------------------------------------------------
-- Immutability & Append-Only Enforcement Triggers
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION prevent_mutation()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'Table % is append-only; % is not permitted.', TG_TABLE_NAME, TG_OP;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_audit_events_immutable ON audit_events;
CREATE TRIGGER trg_audit_events_immutable
    BEFORE UPDATE OR DELETE ON audit_events
    FOR EACH ROW EXECUTE FUNCTION prevent_mutation();

DROP TRIGGER IF EXISTS trg_reviews_immutable ON reviews;
CREATE TRIGGER trg_reviews_immutable
    BEFORE UPDATE OR DELETE ON reviews
    FOR EACH ROW EXECUTE FUNCTION prevent_mutation();

CREATE OR REPLACE FUNCTION prevent_document_identity_change()
RETURNS TRIGGER AS $$
BEGIN
    IF NEW.sha256_hash <> OLD.sha256_hash
       OR NEW.storage_key <> OLD.storage_key
       OR NEW.size_bytes <> OLD.size_bytes
       OR NEW.original_filename <> OLD.original_filename THEN
        RAISE EXCEPTION 'Original evidence file identity and SHA-256 hash are immutable.';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_documents_immutable ON documents;
CREATE TRIGGER trg_documents_immutable
    BEFORE UPDATE ON documents
    FOR EACH ROW EXECUTE FUNCTION prevent_document_identity_change();

-- ----------------------------------------------------------------------------
-- Row Level Security (RLS) — defense in depth alongside FastAPI auth checks
-- ----------------------------------------------------------------------------
ALTER TABLE organizations ENABLE ROW LEVEL SECURITY;
ALTER TABLE users ENABLE ROW LEVEL SECURITY;
ALTER TABLE organization_memberships ENABLE ROW LEVEL SECURITY;
ALTER TABLE cases ENABLE ROW LEVEL SECURITY;
ALTER TABLE case_memberships ENABLE ROW LEVEL SECURITY;
ALTER TABLE documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE document_pages ENABLE ROW LEVEL SECURITY;
ALTER TABLE document_chunks ENABLE ROW LEVEL SECURITY;
ALTER TABLE source_excerpts ENABLE ROW LEVEL SECURITY;
ALTER TABLE facts ENABLE ROW LEVEL SECURITY;
ALTER TABLE findings ENABLE ROW LEVEL SECURITY;
ALTER TABLE reviews ENABLE ROW LEVEL SECURITY;
ALTER TABLE chat_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE chat_messages ENABLE ROW LEVEL SECURITY;
ALTER TABLE processing_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE audit_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE model_runs ENABLE ROW LEVEL SECURITY;

-- Helper returning current app user ID mapped from Supabase Auth uid()
CREATE OR REPLACE FUNCTION current_app_user_id()
RETURNS UUID AS $$
    SELECT id FROM users WHERE supabase_auth_id = auth.uid() LIMIT 1;
$$ LANGUAGE sql STABLE SECURITY DEFINER;

CREATE POLICY org_select_member ON organizations
    FOR SELECT USING (
        id IN (SELECT organization_id FROM organization_memberships WHERE user_id = current_app_user_id())
    );

CREATE POLICY cases_select_member ON cases
    FOR SELECT USING (
        organization_id IN (
            SELECT organization_id FROM organization_memberships
            WHERE user_id = current_app_user_id() AND role IN ('owner', 'admin')
        )
        OR id IN (SELECT case_id FROM case_memberships WHERE user_id = current_app_user_id())
    );

CREATE POLICY documents_select_case_member ON documents
    FOR SELECT USING (
        organization_id IN (
            SELECT organization_id FROM organization_memberships
            WHERE user_id = current_app_user_id() AND role IN ('owner', 'admin')
        )
        OR case_id IN (SELECT case_id FROM case_memberships WHERE user_id = current_app_user_id())
    );

CREATE POLICY findings_select_case_member ON findings
    FOR SELECT USING (
        organization_id IN (
            SELECT organization_id FROM organization_memberships
            WHERE user_id = current_app_user_id() AND role IN ('owner', 'admin')
        )
        OR case_id IN (SELECT case_id FROM case_memberships WHERE user_id = current_app_user_id())
    );

CREATE POLICY audit_select_admin ON audit_events
    FOR SELECT USING (
        organization_id IN (
            SELECT organization_id FROM organization_memberships
            WHERE user_id = current_app_user_id() AND role IN ('owner', 'admin')
        )
    );

-- NOTE: Configure Supabase Storage private bucket 'evidence-immutable' with:
--   public = false, file_size_limit = 52428800,
--   allowed_mime_types = ['application/pdf', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', 'text/plain', 'text/markdown']
-- Deny direct anonymous/client UPDATE and DELETE on storage.objects in that bucket.
