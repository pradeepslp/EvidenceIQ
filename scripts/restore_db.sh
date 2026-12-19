#!/usr/bin/env bash
# EvidenceIQ PostgreSQL restore verification script.
# Usage: DATABASE_URL="postgresql://..." ./scripts/restore_db.sh ./backups/evidenceiq_TIMESTAMP.dump
set -euo pipefail

DUMP_FILE="${1:-}"
if [[ -z "${DUMP_FILE}" || ! -f "${DUMP_FILE}" ]]; then
  echo "ERROR: Provide path to an existing .dump backup file." >&2
  exit 1
fi

if [[ -z "${DATABASE_URL:-}" ]]; then
  echo "ERROR: DATABASE_URL must be set." >&2
  exit 1
fi

if [[ -f "${DUMP_FILE}.sha256" ]]; then
  echo "[restore] Verifying backup SHA-256 checksum..."
  sha256sum -c "${DUMP_FILE}.sha256"
fi

echo "[restore] Restoring ${DUMP_FILE} into target database..."
pg_restore --clean --if-exists --no-owner --no-privileges --dbname="${DATABASE_URL}" "${DUMP_FILE}"
echo "[restore] Restore complete. Run GET /health and verify document SHA-256 manifest."
