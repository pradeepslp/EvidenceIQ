"""Evidence management API: immutable uploads, SHA-256 verification, page extraction, and job retries."""

from datetime import datetime, timezone
from typing import List
import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_client_ip, get_current_user, require_case_access
from app.core.config import get_settings
from app.core.security import compute_sha256_bytes
from app.db.session import get_db
from app.models.entities import Document, DocumentChunk, DocumentPage, ProcessingJob, User
from app.schemas.common import (
    DocumentPageResponse,
    DocumentResponse,
    IntegrityCheckResponse,
    ProcessingJobResponse,
)
from app.services.audit import record_audit_event
from app.services.storage import (
    StorageConflictError,
    StorageObjectMissingError,
    build_storage_key,
    get_storage_backend,
    verify_sha256_integrity,
)
from app.services.validation import EvidenceValidationError, validate_evidence_upload
from app.workers.job_worker import enqueue_extraction_job, get_job_runner

router = APIRouter(prefix="/cases/{case_id}/documents", tags=["documents"])

UPLOAD_ALLOWED_ROLES = {"owner", "admin", "lead_investigator", "analyst"}


def _serialize_job(job: ProcessingJob) -> ProcessingJobResponse:
    return ProcessingJobResponse(
        id=job.id,
        organization_id=job.organization_id,
        case_id=job.case_id,
        document_id=job.document_id,
        job_type=job.job_type,
        status=job.status,  # type: ignore[arg-type]
        attempts=job.attempts,
        max_attempts=job.max_attempts,
        last_error=job.last_error,
        payload_json=job.payload_json or {},
        started_at=job.started_at,
        completed_at=job.completed_at,
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


def _serialize_document(db: Session, doc: Document) -> DocumentResponse:
    chunk_count = db.execute(
        select(func.count(DocumentChunk.id)).where(DocumentChunk.document_id == doc.id)
    ).scalar_one()
    total_chars = db.execute(
        select(func.coalesce(func.sum(DocumentPage.char_count), 0)).where(
            DocumentPage.document_id == doc.id
        )
    ).scalar_one()
    latest_job = (
        db.execute(
            select(ProcessingJob)
            .where(ProcessingJob.document_id == doc.id)
            .order_by(ProcessingJob.created_at.desc())
            .limit(1)
        )
        .scalars()
        .first()
    )
    return DocumentResponse(
        id=doc.id,
        organization_id=doc.organization_id,
        case_id=doc.case_id,
        original_filename=doc.original_filename,
        mime_type=doc.mime_type,
        size_bytes=doc.size_bytes,
        sha256_hash=doc.sha256_hash,
        storage_backend=doc.storage_backend,
        page_count=doc.page_count,
        chunk_count=int(chunk_count),
        total_chars=int(total_chars),
        status=doc.status,  # type: ignore[arg-type]
        error_message=doc.error_message,
        uploaded_by=doc.uploaded_by,
        latest_job=_serialize_job(latest_job) if latest_job else None,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
    )


def _get_case_document(db: Session, case_id: str, document_id: str) -> Document:
    doc = db.execute(
        select(Document).where(Document.id == document_id, Document.case_id == case_id)
    ).scalar_one_or_none()
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")
    return doc


@router.get("", response_model=List[DocumentResponse])
def list_documents(
    case_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[DocumentResponse]:
    require_case_access(db, current_user, case_id, ip_address=get_client_ip(request))
    docs = (
        db.execute(
            select(Document)
            .where(Document.case_id == case_id)
            .order_by(Document.created_at.desc())
        )
        .scalars()
        .all()
    )
    return [_serialize_document(db, d) for d in docs]


@router.post("", response_model=DocumentResponse, status_code=status.HTTP_201_CREATED)
async def upload_document(
    case_id: str,
    request: Request,
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DocumentResponse:
    """Validate, hash (SHA-256), store immutably, and queue text extraction for an evidence file."""
    ip_addr = get_client_ip(request)
    ctx = require_case_access(
        db,
        current_user,
        case_id,
        allowed_roles=UPLOAD_ALLOWED_ROLES,
        ip_address=ip_addr,
    )
    settings = get_settings()

    # Enforce hard read cap (+1 byte) so oversized uploads fail without exhausting memory
    raw_bytes = await file.read(settings.max_upload_size_bytes + 1)
    try:
        validated = validate_evidence_upload(
            filename=file.filename or "",
            declared_content_type=file.content_type,
            data=raw_bytes,
            max_size_bytes=settings.max_upload_size_bytes,
        )
    except EvidenceValidationError as exc:
        record_audit_event(
            db,
            action="document.upload_rejected",
            resource_type="document",
            organization_id=ctx.case.organization_id,
            case_id=ctx.case.id,
            actor_id=current_user.id,
            outcome="denied",
            metadata={"filename": (file.filename or "")[:120], "reason": str(exc)},
            ip_address=ip_addr,
        )
        db.commit()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    sha256_hash = compute_sha256_bytes(raw_bytes)
    doc_id = str(uuid.uuid4())
    storage_key = build_storage_key(
        ctx.case.organization_id,
        ctx.case.id,
        doc_id,
        sha256_hash,
        validated.extension,
    )

    storage = get_storage_backend()
    try:
        storage.put_once(storage_key, raw_bytes, validated.canonical_mime_type)
    except StorageConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Private evidence storage failed: {type(exc).__name__}",
        ) from exc

    doc = Document(
        id=doc_id,
        organization_id=ctx.case.organization_id,
        case_id=ctx.case.id,
        original_filename=validated.sanitized_filename,
        mime_type=validated.canonical_mime_type,
        size_bytes=validated.size_bytes,
        sha256_hash=sha256_hash,
        storage_backend=storage.name,
        storage_key=storage_key,
        status="uploaded",
        uploaded_by=current_user.id,
    )
    db.add(doc)
    db.flush()

    job = enqueue_extraction_job(
        db,
        document=doc,
        actor_id=current_user.id,
        idempotency_key=f"extract:{doc.id}:v1",
    )

    record_audit_event(
        db,
        action="document.uploaded",
        resource_type="document",
        resource_id=doc.id,
        organization_id=ctx.case.organization_id,
        case_id=ctx.case.id,
        actor_id=current_user.id,
        metadata={
            "filename": doc.original_filename,
            "mime_type": doc.mime_type,
            "size_bytes": doc.size_bytes,
            "sha256_hash": doc.sha256_hash,
            "storage_backend": doc.storage_backend,
            "job_id": job.id,
        },
        ip_address=ip_addr,
    )
    db.commit()
    db.refresh(doc)

    # Wake background worker immediately when enabled
    if settings.job_worker_enabled:
        get_job_runner().wake()

    return _serialize_document(db, doc)


@router.get("/{document_id}", response_model=DocumentResponse)
def get_document(
    case_id: str,
    document_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DocumentResponse:
    require_case_access(db, current_user, case_id, ip_address=get_client_ip(request))
    doc = _get_case_document(db, case_id, document_id)
    return _serialize_document(db, doc)


@router.get("/{document_id}/pages", response_model=List[DocumentPageResponse])
def list_document_pages(
    case_id: str,
    document_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[DocumentPageResponse]:
    require_case_access(db, current_user, case_id, ip_address=get_client_ip(request))
    _get_case_document(db, case_id, document_id)
    pages = (
        db.execute(
            select(DocumentPage)
            .where(DocumentPage.document_id == document_id)
            .order_by(DocumentPage.page_number.asc())
        )
        .scalars()
        .all()
    )
    return [
        DocumentPageResponse(
            id=p.id,
            document_id=p.document_id,
            page_number=p.page_number,
            text_content=p.text_content,
            char_count=p.char_count,
            page_hash=p.page_hash,
            created_at=p.created_at,
        )
        for p in pages
    ]


@router.get("/{document_id}/download")
def download_original_document(
    case_id: str,
    document_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """Download exact unmodified original evidence bytes with strict authorization and audit trail."""
    ip_addr = get_client_ip(request)
    ctx = require_case_access(db, current_user, case_id, ip_address=ip_addr)
    doc = _get_case_document(db, case_id, document_id)

    storage = get_storage_backend()
    try:
        raw_bytes = storage.get_bytes(doc.storage_key)
    except StorageObjectMissingError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Original evidence object is missing from private storage.",
        )

    record_audit_event(
        db,
        action="document.downloaded",
        resource_type="document",
        resource_id=doc.id,
        organization_id=ctx.case.organization_id,
        case_id=ctx.case.id,
        actor_id=current_user.id,
        metadata={"filename": doc.original_filename, "sha256_hash": doc.sha256_hash},
        ip_address=ip_addr,
    )
    db.commit()

    safe_ascii_name = doc.original_filename.replace('"', "")
    return Response(
        content=raw_bytes,
        media_type=doc.mime_type,
        headers={
            "Content-Disposition": f'attachment; filename="{safe_ascii_name}"',
            "X-Content-Type-Options": "nosniff",
            "X-Evidence-SHA256": doc.sha256_hash,
        },
    )


@router.post("/{document_id}/verify", response_model=IntegrityCheckResponse)
def verify_document_integrity(
    case_id: str,
    document_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> IntegrityCheckResponse:
    """Recompute SHA-256 on stored original evidence bytes and verify chain-of-custody integrity."""
    ip_addr = get_client_ip(request)
    ctx = require_case_access(db, current_user, case_id, ip_address=ip_addr)
    doc = _get_case_document(db, case_id, document_id)

    storage = get_storage_backend()
    try:
        raw_bytes = storage.get_bytes(doc.storage_key)
    except StorageObjectMissingError:
        record_audit_event(
            db,
            action="document.integrity_failed",
            resource_type="document",
            resource_id=doc.id,
            organization_id=ctx.case.organization_id,
            case_id=ctx.case.id,
            actor_id=current_user.id,
            outcome="error",
            metadata={"reason": "storage_object_missing"},
            ip_address=ip_addr,
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Original evidence object is missing from private storage.",
        )

    verified, actual_sha = verify_sha256_integrity(raw_bytes, doc.sha256_hash)
    record_audit_event(
        db,
        action="document.integrity_verified" if verified else "document.integrity_failed",
        resource_type="document",
        resource_id=doc.id,
        organization_id=ctx.case.organization_id,
        case_id=ctx.case.id,
        actor_id=current_user.id,
        outcome="success" if verified else "alert",
        metadata={
            "expected_sha256": doc.sha256_hash,
            "actual_sha256": actual_sha,
            "verified": verified,
        },
        ip_address=ip_addr,
    )
    db.commit()

    return IntegrityCheckResponse(
        document_id=doc.id,
        original_filename=doc.original_filename,
        expected_sha256=doc.sha256_hash,
        actual_sha256=actual_sha,
        verified=verified,
        size_bytes=len(raw_bytes),
        checked_at=datetime.now(timezone.utc),
    )


@router.get("/{document_id}/jobs", response_model=List[ProcessingJobResponse])
def list_document_jobs(
    case_id: str,
    document_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[ProcessingJobResponse]:
    require_case_access(db, current_user, case_id, ip_address=get_client_ip(request))
    _get_case_document(db, case_id, document_id)
    jobs = (
        db.execute(
            select(ProcessingJob)
            .where(ProcessingJob.document_id == document_id)
            .order_by(ProcessingJob.created_at.desc())
        )
        .scalars()
        .all()
    )
    return [_serialize_job(j) for j in jobs]


@router.post("/{document_id}/retry", response_model=ProcessingJobResponse)
def retry_document_extraction(
    case_id: str,
    document_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProcessingJobResponse:
    """Re-queue extraction for a failed or previously extracted document (original file untouched)."""
    ip_addr = get_client_ip(request)
    ctx = require_case_access(
        db,
        current_user,
        case_id,
        allowed_roles=UPLOAD_ALLOWED_ROLES,
        ip_address=ip_addr,
    )
    doc = _get_case_document(db, case_id, document_id)

    job = enqueue_extraction_job(
        db,
        document=doc,
        actor_id=current_user.id,
        idempotency_key=f"extract:{doc.id}:retry:{uuid.uuid4().hex[:8]}",
    )
    record_audit_event(
        db,
        action="document.extraction_retried",
        resource_type="document",
        resource_id=doc.id,
        organization_id=ctx.case.organization_id,
        case_id=ctx.case.id,
        actor_id=current_user.id,
        metadata={"job_id": job.id},
        ip_address=ip_addr,
    )
    db.commit()
    db.refresh(job)

    if get_settings().job_worker_enabled:
        get_job_runner().wake()

    return _serialize_job(job)
