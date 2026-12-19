#!/usr/bin/env bash
# EvidenceIQ PostgreSQL / Supabase backup script with SHA-256 manifest.
# Usage: DATABASE_URL="postgresql://..." ./scripts/backup_db.sh [backup_dir]
set -euo pipefail

BACKUP_DIR="${1:-./backups}"
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_FILE="${BACKUP_DIR}/evidenceiq_${TIMESTAMP}.dump"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-30}"

if [[ -z "${DATABASE_URL:-}" ]]; then
  echo "ERROR: DATABASE_URL must be set." >&2
  exit 1
fi

mkdir -p "${BACKUP_DIR}"
echo "[backup] Starting pg_dump -> ${OUT_FILE}"
pg_dump --format=custom --no-owner --no-privileges --file="${OUT_FILE}" "${DATABASE_URL}"

sha256sum "${OUT_FILE}" > "${OUT_FILE}.sha256"
chmod 600 "${OUT_FILE}" "${OUT_FILE}.sha256"

# Prune backups older than retention window
find "${BACKUP_DIR}" -name "evidenceiq_*.dump*" -type f -mtime +"${RETENTION_DAYS}" -delete
echo "[backup] Completed successfully. Checksum saved to ${OUT_FILE}.sha256"
