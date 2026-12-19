"""Persistent asynchronous job queue processor for document extraction.

Processes queued jobs atomically with retry/backoff semantics and records
immutable audit events on completion or failure. Never modifies original evidence.
"""

from datetime import datetime, timedelta, timezone
import logging
import threading
import time
from typing import Optional

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.models.entities import Document, DocumentChunk, DocumentPage, ProcessingJob
from app.services.audit import record_audit_event
from app.services.extraction import (
    DocumentExtractionError,
    chunk_extracted_pages,
    extract_document_pages,
)
from app.services.storage import get_storage_backend, verify_sha256_integrity

logger = logging.getLogger("evidenceiq.worker")

JOB_TYPE_EXTRACT_DOCUMENT = "extract_document"


def enqueue_extraction_job(
    db: Session,
    *,
    document: Document,
    actor_id: Optional[str],
    idempotency_key: str,
) -> ProcessingJob:
    """Create a persistent queued extraction job (idempotent on key)."""
    existing = db.execute(
        select(ProcessingJob).where(ProcessingJob.idempotency_key == idempotency_key)
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    settings = get_settings()
    job = ProcessingJob(
        organization_id=document.organization_id,
        case_id=document.case_id,
        document_id=document.id,
        job_type=JOB_TYPE_EXTRACT_DOCUMENT,
        status="queued",
        idempotency_key=idempotency_key,
        payload_json={"document_id": document.id, "sha256_hash": document.sha256_hash},
        attempts=0,
        max_attempts=settings.job_max_attempts,
        created_by=actor_id,
    )
    db.add(job)
    document.status = "queued"
    document.error_message = None
    db.flush()
    return job


def process_single_job(db: Session, job_id: str) -> ProcessingJob:
    """Execute one extraction job by ID with integrity check and retry tracking."""
    job = db.execute(select(ProcessingJob).where(ProcessingJob.id == job_id)).scalar_one()
    if job.status in ("succeeded", "running"):
        return job

    now = datetime.now(timezone.utc)
    job.status = "running"
    job.attempts += 1
    job.started_at = now
    job.last_error = None
    db.commit()

    document = db.execute(select(Document).where(Document.id == job.document_id)).scalar_one_or_none()
    if document is None:
        job.status = "dead_letter"
        job.last_error = "Target document record not found."
        job.completed_at = datetime.now(timezone.utc)
        db.commit()
        return job

    document.status = "processing"
    document.error_message = None
    db.commit()

    try:
        storage = get_storage_backend()
        raw_bytes = storage.get_bytes(document.storage_key)

        # Verify original evidence integrity before extracting text
        integrity_ok, actual_hash = verify_sha256_integrity(raw_bytes, document.sha256_hash)
        if not integrity_ok:
            raise DocumentExtractionError(
                f"SHA-256 integrity mismatch before extraction (expected {document.sha256_hash[:12]}..., got {actual_hash[:12]}...)."
            )

        pages = extract_document_pages(raw_bytes, document.mime_type)
        chunks = chunk_extracted_pages(pages)

        # Replace derived extraction rows atomically on re-run (original file is NEVER touched)
        db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == document.id))
        db.execute(delete(DocumentPage).where(DocumentPage.document_id == document.id))

        for p in pages:
            db.add(
                DocumentPage(
                    document_id=document.id,
                    page_number=p.page_number,
                    text_content=p.text_content,
                    char_count=p.char_count,
                    page_hash=p.page_hash,
                )
            )
        for c in chunks:
            db.add(
                DocumentChunk(
                    organization_id=document.organization_id,
                    case_id=document.case_id,
                    document_id=document.id,
                    page_number=c.page_number,
                    chunk_index=c.chunk_index,
                    text_content=c.text_content,
                    start_char=c.start_char,
                    end_char=c.end_char,
                )
            )

        document.page_count = len(pages)
        document.status = "extracted"
        document.error_message = None

        job.status = "succeeded"
        job.completed_at = datetime.now(timezone.utc)
        job.payload_json = {
            **(job.payload_json or {}),
            "page_count": len(pages),
            "chunk_count": len(chunks),
            "total_chars": sum(p.char_count for p in pages),
        }

        record_audit_event(
            db,
            action="document.extracted",
            resource_type="document",
            resource_id=document.id,
            organization_id=document.organization_id,
            case_id=document.case_id,
            actor_id=job.created_by,
            metadata={
                "job_id": job.id,
                "page_count": len(pages),
                "chunk_count": len(chunks),
                "sha256_verified": True,
            },
        )
        db.commit()
        db.refresh(job)
        return job

    except Exception as exc:
        db.rollback()
        # Reload entities after rollback to record persistent failure state cleanly
        job = db.execute(select(ProcessingJob).where(ProcessingJob.id == job_id)).scalar_one()
        document = db.execute(select(Document).where(Document.id == job.document_id)).scalar_one_or_none()
        error_msg = str(exc)[:1000]
        job.last_error = error_msg
        if job.attempts >= job.max_attempts:
            job.status = "dead_letter"
        else:
            job.status = "failed"
        job.completed_at = datetime.now(timezone.utc)
        if document is not None:
            document.status = "failed"
            document.error_message = error_msg
            record_audit_event(
                db,
                action="document.extraction_failed",
                resource_type="document",
                resource_id=document.id,
                organization_id=document.organization_id,
                case_id=document.case_id,
                actor_id=job.created_by,
                outcome="error",
                metadata={"job_id": job.id, "attempts": job.attempts, "error": error_msg},
            )
        db.commit()
        db.refresh(job)
        return job


def recover_stale_jobs(db: Session, stale_after_seconds: int = 300) -> int:
    """Reset jobs stuck in 'running' beyond timeout back to 'queued' (crash recovery)."""
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=stale_after_seconds)
    stale_jobs = list(
        db.execute(
            select(ProcessingJob).where(
                ProcessingJob.status == "running",
                ProcessingJob.started_at.is_not(None),
                ProcessingJob.started_at < cutoff,
            )
        )
        .scalars()
        .all()
    )
    recovered = 0
    for job in stale_jobs:
        if job.attempts >= job.max_attempts:
            job.status = "dead_letter"
            job.last_error = "Exceeded max attempts after stale running state."
            job.completed_at = datetime.now(timezone.utc)
        else:
            job.status = "queued"
            job.last_error = "Recovered from stale running state after worker interruption."
            recovered += 1
    if stale_jobs:
        db.commit()
    return recovered


def process_next_queued_job() -> Optional[ProcessingJob]:
    """Claim and process the oldest queued extraction job if one exists."""
    with SessionLocal() as db:
        job = (
            db.execute(
                select(ProcessingJob)
                .where(
                    ProcessingJob.job_type == JOB_TYPE_EXTRACT_DOCUMENT,
                    ProcessingJob.status == "queued",
                )
                .order_by(ProcessingJob.created_at.asc())
                .limit(1)
            )
            .scalars()
            .first()
        )
        if job is None:
            return None
        return process_single_job(db, job.id)


class BackgroundJobRunner:
    """Lightweight in-process daemon thread polling persistent queued jobs."""

    def __init__(self, poll_interval_seconds: float = 1.5) -> None:
        self.poll_interval = poll_interval_seconds
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        try:
            with SessionLocal() as db:
                recovered = recover_stale_jobs(db)
                if recovered:
                    logger.warning("Recovered %d stale running job(s) back to queue", recovered)
        except Exception:
            logger.exception("Failed running stale job recovery on startup")
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="evidenceiq-job-worker", daemon=True)
        self._thread.start()
        logger.info("Background job worker started (poll=%.1fs)", self.poll_interval)

    def wake(self) -> None:
        """Signal worker immediately after a new job is enqueued."""
        self._wake_event.set()

    def stop(self) -> None:
        self._stop_event.set()
        self._wake_event.set()
        if self._thread is not None:
            self._thread.join(timeout=5.0)
            self._thread = None
        logger.info("Background job worker stopped")

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            processed_any = False
            try:
                result = process_next_queued_job()
                processed_any = result is not None
            except Exception:
                logger.exception("Unexpected error in background job worker loop")
            if not processed_any:
                self._wake_event.wait(timeout=self.poll_interval)
                self._wake_event.clear()


_runner: Optional[BackgroundJobRunner] = None


def get_job_runner() -> BackgroundJobRunner:
    global _runner
    if _runner is None:
        _runner = BackgroundJobRunner(poll_interval_seconds=get_settings().job_poll_interval_seconds)
    return _runner
