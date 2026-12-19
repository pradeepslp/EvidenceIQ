-- ============================================================================
-- EvidenceIQ — Migration 0003: Expanded Forensic Finding Classifications
-- File: supabase/migrations/0003_finding_classifications.sql
--
-- Adds precise event-aware classifications without modifying existing rows.
-- ============================================================================

ALTER TYPE finding_classification ADD VALUE IF NOT EXISTS 'potential_contradiction';
ALTER TYPE finding_classification ADD VALUE IF NOT EXISTS 'minor_timing_variation';
ALTER TYPE finding_classification ADD VALUE IF NOT EXISTS 'unverified_observation';
ALTER TYPE finding_classification ADD VALUE IF NOT EXISTS 'missing_evidence';
