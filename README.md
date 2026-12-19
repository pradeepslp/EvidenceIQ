# EvidenceIQ — Organizational Forensic Evidence Intelligence

> **Status: Controlled Organizational Pilot MVP (`v0.5.0-pilot`)**  
> **NOT yet production-certified.** Before processing regulated production matters or scaling beyond a controlled pilot (5–50 users), complete an independent security penetration test, live Supabase/PostgreSQL backup-and-restore drill, multi-worker load test, and legal DPA verification.

EvidenceIQ is a modular monolith built with **Next.js 15 (TypeScript, Tailwind CSS)**, **FastAPI**, **Supabase PostgreSQL + pgvector**, **PyMuPDF**, **python-docx**, immutable private storage, and a **3-lock governed hybrid AI engine** (deterministic forensic NLP + optional Gemini API).

---

## Implemented Modules

| Module | Capabilities | Key Files |
|---|---|---|
| **Auth, Org & RBAC** | Org registration, salted PBKDF2-HMAC-SHA256 login, HS256 JWT (local/hybrid/Supabase modes), 6 org roles + 4 case roles enforced server-side on every route | [auth.py](backend/app/api/auth.py), [deps.py](backend/app/api/deps.py), [organizations.py](backend/app/api/organizations.py) |
| **Cases & Team Management** | Create/edit cases, classifications, AI policy toggle, assign/remove org & case members, cross-org isolation (`404`), unassigned case blocking (`403`) | [cases.py](backend/app/api/cases.py), [workspace-shell.tsx](frontend/src/components/workspace-shell.tsx) |
| **Immutable Evidence Management** | PDF/DOCX/TXT upload with XHR byte-level progress, extension/MIME/magic-byte validation, SHA-256 hashing, write-once private storage (local `O_CREAT\|O_EXCL` / Supabase `x-upsert: false`), page-preserving extraction, tamper-detection verify endpoint, byte-identical downloads | [validation.py](backend/app/services/validation.py), [storage.py](backend/app/services/storage.py), [extraction.py](backend/app/services/extraction.py), [documents.py](backend/app/api/documents.py) |
| **Async Job Queue & Recovery** | Persistent SQL job queue (`queued → running → succeeded / failed / dead_letter`), idempotency keys, retry endpoints, stale-job crash recovery (`POST /ops/recover-stale-jobs`), live header notifications | [job_worker.py](backend/app/workers/job_worker.py), [ops.py](backend/app/api/ops.py) |
| **Hybrid AI Intelligence Engine** | NER (optional `spaCy` + deterministic regex), event typing, ISO date & quantity normalization, entity resolution with ambiguity flagging, exact cross-document comparison, 3-lock gated Gemini contextual refinement, verbatim source-excerpt verification, non-destructive finding versioning | [nlp_engine.py](backend/app/services/nlp_engine.py), [intelligence.py](backend/app/services/intelligence.py), [gemini_client.py](backend/app/services/gemini_client.py) |
| **Cited RAG AI Assistant** | Case-scoped hybrid BM25 + vector cosine retrieval, exact doc-ref boost, numeric comma preservation, strict abstention when evidence is insufficient, `<untrusted_evidence>` prompt-injection delimiters, private session isolation, clickable Evidence Viewer | [retrieval.py](backend/app/services/retrieval.py), [rag_chat.py](backend/app/services/rag_chat.py), [chat.py](backend/app/api/chat.py), [ai-assistant.tsx](frontend/src/components/ai-assistant.tsx) |
| **Reviews, Notes & Timeline** | Append-only finding review decisions & rationales (preserving history), document/page-linked immutable investigator notes, unified chronological case timeline | [workspace.py](backend/app/api/workspace.py), [contradiction-review.tsx](frontend/src/components/contradiction-review.tsx), [case-timeline.tsx](frontend/src/components/case-timeline.tsx) |
| **Report Export** | Paginated **PDF** (PyMuPDF Story), **Markdown**, and **JSON** investigation reports containing SHA-256 custody manifest, cited potential findings, review history, notes, model runs, audit trail, and prominent disclaimer | [reports.py](backend/app/services/reports.py), [api/reports.py](backend/app/api/reports.py), [reports-panel.tsx](frontend/src/components/reports-panel.tsx) |
| **Observability & Hardening** | Structured JSON access/error logs (no secrets/content logged), `X-Request-ID`, CSP, `Permissions-Policy`, `nosniff`, `DENY`, pilot ops metrics endpoint (`GET /ops/metrics`, admin only) | [logging_config.py](backend/app/core/logging_config.py), [main.py](backend/app/main.py), [next.config.ts](frontend/next.config.ts) |

---

## Quick Start (Local Development)

1. Copy `.env.example` to `.env` and set a strong `JWT_SECRET_KEY`:
   ```powershell
   Copy-Item .env.example .env
   backend\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
   ```
2. **Backend (FastAPI)**:
   ```powershell
   cd backend
   .\.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000
   ```
3. **Frontend (Next.js)**:
   ```powershell
   cd frontend
   pnpm dev
   ```
4. Open `http://localhost:3000` (API docs: `http://localhost:8000/docs`, health: `http://localhost:8000/health`).

---

## Docker Deployment (Development & Controlled Pilot)

```bash
# Development (with live reload and Postgres + pgvector)
cp .env.example .env
docker compose up --build

# Controlled Pilot Overlay (no exposed DB port, no source bind mounts, non-root prod builds, resource limits)
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build

# Run on-demand PostgreSQL backup with SHA-256 manifest
docker compose -f docker-compose.yml -f docker-compose.prod.yml --profile backup run --rm db-backup
```

Place a TLS-terminating reverse proxy (Nginx, Caddy, Cloudflare, or cloud ALB) in front of `frontend:3000` and `backend:8000`, and restrict `CORS_ORIGINS` to your exact HTTPS pilot domain.

### Supabase Setup
1. Apply `supabase/migrations/0001_initial_schema.sql` in the Supabase SQL Editor (enables `pgvector`, RLS policies, append-only triggers on `audit_events` & `reviews`, and immutability trigger on `documents`).
2. Create a **private** Storage bucket named `evidence-immutable` (disable public access; deny client UPDATE/DELETE).
3. Populate `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY`, `SUPABASE_JWT_SECRET`, `AUTH_MODE=hybrid`, and `STORAGE_BACKEND=supabase`.
4. Keep `EXTERNAL_AI_ENABLED=false` unless you have an executed DPA with Google and enable BOTH org-level DPA approval AND case-level `allow_external_ai`.

---

## Backup & Recovery

- **PostgreSQL / Supabase**: `scripts/backup_db.sh` creates compressed `pg_dump` archives with `.sha256` checksums and 30-day pruning. Restore and verify with `scripts/restore_db.sh <dump_file>`.
- **Local SQLite pilot fallback**: `scripts/backup_db.ps1` uses SQLite's online backup API (safe under WAL mode) and writes a `.sha256` checksum file.
- **Evidence files**: Mirror private storage bucket / `backend_storage` volume using versioned, write-once object replication. After any restore, call `POST /api/v1/cases/{case_id}/documents/{doc_id}/verify` to confirm SHA-256 custody integrity.

---

## Automated Verification

```powershell
# All backend unit, RBAC, extraction, intelligence, RAG, recovery & E2E report tests
backend\.venv\Scripts\python.exe -m pytest backend\tests -v

# Frontend typecheck & production build
cd frontend
pnpm typecheck
pnpm build
```

---

## Known Limitations & Untested Scalability Assumptions (5–50 Concurrent Users)

1. **Docker & Live Supabase Not Executed Locally**: `docker` is not installed in the build environment and Supabase credentials are blank in local `.env`. PostgreSQL RLS policies, `pgvector` HNSW indexes, and immutability triggers in `0001_initial_schema.sql` must be tested in your staging Postgres/Supabase instance before pilot launch.
2. **In-Process Job Worker & Metrics**: The pilot runs a background thread inside FastAPI and in-memory request counters. Under multi-worker/multi-container deployment (`--workers > 1`), move extraction/analysis jobs to a dedicated worker process (using `SELECT ... FOR UPDATE SKIP LOCKED` on Postgres or Redis/Celery) and export metrics to Prometheus/OpenTelemetry.
3. **External AI & spaCy**: Live Gemini API calls (`EXTERNAL_AI_ENABLED=true`) and `spaCy` model weights (`en_core_web_sm`) were not exercised in this offline environment; the deterministic NLP/comparison/RAG paths are fully tested.
4. **No Rate Limiting or MFA Yet**: Add reverse-proxy rate limiting (especially on `/auth/login` and `/documents`), MFA via Supabase Auth, automated secret rotation, and scheduled penetration testing prior to production.
5. **SQLite Dev Fallback Limitations**: SQLite lacks Postgres row-level security and immutability triggers; do **not** run multi-tenant pilots on SQLite.
6. **Load Testing Pending**: Concurrent upload/extraction latency (e.g., 5–50 simultaneous users uploading 50 MB PDFs) has **not** been benchmarked.
