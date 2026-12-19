-- ============================================================================
-- EvidenceIQ — Migration 0002: Mandatory Password Change & Session Revocation
-- File: supabase/migrations/0002_user_password_and_session_security.sql
--
-- Non-destructive additive migration preserving all existing users,
-- organizations, cases, evidence, findings, reviews, and audit history.
-- ============================================================================

ALTER TABLE users
    ADD COLUMN IF NOT EXISTS must_change_password BOOLEAN NOT NULL DEFAULT FALSE;

ALTER TABLE users
    ADD COLUMN IF NOT EXISTS password_changed_at TIMESTAMPTZ;

ALTER TABLE users
    ADD COLUMN IF NOT EXISTS token_version INTEGER NOT NULL DEFAULT 1;

-- Ensure existing provisioned users default safely to token_version = 1
UPDATE users SET token_version = 1 WHERE token_version IS NULL;
