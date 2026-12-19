"""Investigation workspace APIs: append-only finding reviews, investigator notes, live jobs, and timeline."""

from typing import Dict, List

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_client_ip, get_current_user, require_case_access
from app.db.session import get_db
from app.models.entities import AuditEvent, Document, Finding, ProcessingJob, Review, User
from app.schemas.common import (
    CreateNoteRequest,
    CreateReviewRequest,
    NoteResponse,
    ProcessingJobResponse,
    ReviewResponse,
    TimelineEntryResponse,
)
from app.services.audit import record_audit_event

router = APIRouter(prefix="/cases/{case_id}", tags=["workspace"])

REVIEW_ALLOWED_ROLES = {"owner", "admin", "lead_investigator", "reviewer", "analyst"}
NOTE_ALLOWED_ROLES = {"owner", "admin", "lead_investigator", "reviewer", "analyst"}

_DECISION_TO_STATUS = {
    "confirmed": "confirmed",
    "dismissed": "dismissed",
    "escalated": "escalated",
    "needs_more_info": "needs_more_info",
    "resolved": "resolved",
}


def _user_name_map(db: Session, user_ids: set[str]) -> Dict[str, str]:
    if not user_ids:
        return {}
    users = db.execute(select(User).where(User.id.in_(user_ids))).scalars().all()
    return {u.id: u.full_name for u in users}


@router.get("/findings/{finding_id}/reviews", response_model=List[ReviewResponse])
def list_finding_reviews(
    case_id: str,
    finding_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[ReviewResponse]:
    require_case_access(db, current_user, case_id, ip_address=get_client_ip(request))
    finding = db.execute(
        select(Finding).where(Finding.id == finding_id, Finding.case_id == case_id)
    ).scalar_one_or_none()
    if finding is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Finding not found.")

    reviews = list(
        db.execute(
            select(Review)
            .where(Review.target_type == "finding", Review.target_id == finding_id)
            .order_by(Review.created_at.desc())
        )
        .scalars()
        .all()
    )
    names = _user_name_map(db, {r.reviewer_id for r in reviews})
    return [
        ReviewResponse(
            id=r.id,
            case_id=r.case_id,
            target_type=r.target_type,
            target_id=r.target_id,
            reviewer_id=r.reviewer_id,
            reviewer_name=names.get(r.reviewer_id, "Unknown"),
            decision=r.decision,  # type: ignore[arg-type]
            rationale=r.rationale,
            previous_status=r.previous_status,
            new_status=r.new_status,
            created_at=r.created_at,
        )
        for r in reviews
    ]


@router.post("/findings/{finding_id}/reviews", response_model=ReviewResponse, status_code=status.HTTP_201_CREATED)
def submit_finding_review(
    case_id: str,
    finding_id: str,
    payload: CreateReviewRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReviewResponse:
    """Append a human review decision & rationale to a finding (never overwrites review history)."""
    ip_addr = get_client_ip(request)
    ctx = require_case_access(
        db,
        current_user,
        case_id,
        allowed_roles=REVIEW_ALLOWED_ROLES,
        ip_address=ip_addr,
    )
    finding = db.execute(
        select(Finding).where(Finding.id == finding_id, Finding.case_id == case_id)
    ).scalar_one_or_none()
    if finding is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Finding not found.")

    prev_status = finding.status
    new_status = _DECISION_TO_STATUS[payload.decision]

    review = Review(
        organization_id=ctx.case.organization_id,
        case_id=ctx.case.id,
        target_type="finding",
        target_id=finding.id,
        reviewer_id=current_user.id,
        decision=payload.decision,
        rationale=payload.rationale.strip(),
        previous_status=prev_status,
        new_status=new_status,
    )
    db.add(review)
    finding.status = new_status
    db.flush()

    record_audit_event(
        db,
        action="finding.reviewed",
        resource_type="finding",
        resource_id=finding.id,
        organization_id=ctx.case.organization_id,
        case_id=ctx.case.id,
        actor_id=current_user.id,
        metadata={
            "review_id": review.id,
            "decision": payload.decision,
            "previous_status": prev_status,
            "new_status": new_status,
        },
        ip_address=ip_addr,
    )
    db.commit()
    db.refresh(review)

    return ReviewResponse(
        id=review.id,
        case_id=review.case_id,
        target_type=review.target_type,
        target_id=review.target_id,
        reviewer_id=review.reviewer_id,
        reviewer_name=current_user.full_name,
        decision=review.decision,  # type: ignore[arg-type]
        rationale=review.rationale,
        previous_status=review.previous_status,
        new_status=review.new_status,
        created_at=review.created_at,
    )


@router.get("/notes", response_model=List[NoteResponse])
def list_case_notes(
    case_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[NoteResponse]:
    """List append-only investigator notes for a case."""
    require_case_access(db, current_user, case_id, ip_address=get_client_ip(request))
    events = list(
        db.execute(
            select(AuditEvent)
            .where(AuditEvent.case_id == case_id, AuditEvent.action == "case.note_added")
            .order_by(AuditEvent.created_at.desc())
        )
        .scalars()
        .all()
    )
    names = _user_name_map(db, {e.actor_id for e in events if e.actor_id})
    doc_ids = {
        e.metadata_json.get("linked_document_id")
        for e in events
        if e.metadata_json and e.metadata_json.get("linked_document_id")
    }
    doc_names: Dict[str, str] = {}
    if doc_ids:
        docs = db.execute(select(Document).where(Document.id.in_(doc_ids))).scalars().all()
        doc_names = {d.id: d.original_filename for d in docs}

    return [
        NoteResponse(
            id=e.id,
            case_id=case_id,
            author_id=e.actor_id,
            author_name=names.get(e.actor_id, "Unknown") if e.actor_id else "System",
            content=str((e.metadata_json or {}).get("content", "")),
            linked_document_id=(e.metadata_json or {}).get("linked_document_id"),
            linked_document_filename=doc_names.get((e.metadata_json or {}).get("linked_document_id") or ""),
            page_number=(e.metadata_json or {}).get("page_number"),
            created_at=e.created_at,
        )
        for e in events
    ]


@router.post("/notes", response_model=NoteResponse, status_code=status.HTTP_201_CREATED)
def add_case_note(
    case_id: str,
    payload: CreateNoteRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> NoteResponse:
    """Append an immutable investigator note (optionally anchored to a document & page)."""
    ip_addr = get_client_ip(request)
    ctx = require_case_access(
        db,
        current_user,
        case_id,
        allowed_roles=NOTE_ALLOWED_ROLES,
        ip_address=ip_addr,
    )
    linked_filename = None
    if payload.linked_document_id:
        doc = db.execute(
            select(Document).where(
                Document.id == payload.linked_document_id,
                Document.case_id == case_id,
            )
        ).scalar_one_or_none()
        if doc is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Linked document does not belong to this case.",
            )
        linked_filename = doc.original_filename

    event = record_audit_event(
        db,
        action="case.note_added",
        resource_type="case",
        resource_id=ctx.case.id,
        organization_id=ctx.case.organization_id,
        case_id=ctx.case.id,
        actor_id=current_user.id,
        metadata={
            "content": payload.content.strip(),
            "linked_document_id": payload.linked_document_id,
            "page_number": payload.page_number,
        },
        ip_address=ip_addr,
    )
    db.commit()
    db.refresh(event)

    return NoteResponse(
        id=event.id,
        case_id=case_id,
        author_id=current_user.id,
        author_name=current_user.full_name,
        content=payload.content.strip(),
        linked_document_id=payload.linked_document_id,
        linked_document_filename=linked_filename,
        page_number=payload.page_number,
        created_at=event.created_at,
    )


@router.get("/jobs", response_model=List[ProcessingJobResponse])
def list_case_jobs(
    case_id: str,
    request: Request,
    limit: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[ProcessingJobResponse]:
    """Return live asynchronous job statuses for notifications and monitoring."""
    require_case_access(db, current_user, case_id, ip_address=get_client_ip(request))
    jobs = (
        db.execute(
            select(ProcessingJob)
            .where(ProcessingJob.case_id == case_id)
            .order_by(ProcessingJob.updated_at.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )
    return [
        ProcessingJobResponse(
            id=j.id,
            organization_id=j.organization_id,
            case_id=j.case_id,
            document_id=j.document_id,
            job_type=j.job_type,
            status=j.status,  # type: ignore[arg-type]
            attempts=j.attempts,
            max_attempts=j.max_attempts,
            last_error=j.last_error,
            payload_json=j.payload_json or {},
            started_at=j.started_at,
            completed_at=j.completed_at,
            created_at=j.created_at,
            updated_at=j.updated_at,
        )
        for j in jobs
    ]


@router.get("/timeline", response_model=List[TimelineEntryResponse])
def get_case_timeline(
    case_id: str,
    request: Request,
    limit: int = Query(default=60, ge=1, le=200),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[TimelineEntryResponse]:
    """Unified chronological activity timeline for the case."""
    require_case_access(db, current_user, case_id, ip_address=get_client_ip(request))
    events = list(
        db.execute(
            select(AuditEvent)
            .where(AuditEvent.case_id == case_id)
            .order_by(AuditEvent.created_at.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )
    names = _user_name_map(db, {e.actor_id for e in events if e.actor_id})

    label_map = {
        "case.created": "Case Created",
        "case.updated": "Case Updated",
        "case.member_added": "Member Assigned",
        "case.member_removed": "Member Removed",
        "case.note_added": "Investigator Note Added",
        "case.intelligence_analyzed": "Hybrid AI Analysis Completed",
        "document.uploaded": "Evidence Uploaded",
        "document.upload_rejected": "Upload Rejected",
        "document.extracted": "Document Text Extracted",
        "document.extraction_failed": "Extraction Failed",
        "document.extraction_retried": "Extraction Retried",
        "document.downloaded": "Original Evidence Downloaded",
        "document.integrity_verified": "SHA-256 Integrity Verified",
        "document.integrity_failed": "SHA-256 Integrity Alert",
        "finding.reviewed": "Finding Reviewed",
        "chat.session_created": "Assistant Session Started",
        "chat.question_answered": "Cited Question Answered",
        "authz.case_access_denied": "Access Denied",
        "authz.case_role_denied": "Action Denied (Role)",
    }

    entries: List[TimelineEntryResponse] = []
    for e in events:
        meta = e.metadata_json or {}
        detail = None
        if e.action == "case.note_added":
            detail = str(meta.get("content", ""))
        elif e.action == "document.uploaded":
            detail = f"{meta.get('filename', '')} ({meta.get('size_bytes', 0)} bytes)"
        elif e.action == "document.extracted":
            detail = f"{meta.get('page_count', 0)} pages, {meta.get('chunk_count', 0)} chunks"
        elif e.action == "finding.reviewed":
            detail = f"Decision: {meta.get('decision', '')} ({meta.get('previous_status', '')} → {meta.get('new_status', '')})"
        elif e.action == "case.intelligence_analyzed":
            detail = f"{meta.get('facts_extracted', 0)} facts, {meta.get('findings_created', 0)} findings ({meta.get('provider', '')})"
        elif e.action == "chat.question_answered":
            detail = (
                "Abstained (insufficient evidence)"
                if meta.get("abstained")
                else f"{meta.get('citation_count', 0)} verified citation(s)"
            )

        entries.append(
            TimelineEntryResponse(
                id=e.id,
                entry_type=e.action,
                title=label_map.get(e.action, e.action),
                detail=detail,
                actor_name=names.get(e.actor_id, "System") if e.actor_id else "System",
                outcome=e.outcome,
                metadata_json=meta,
                created_at=e.created_at,
            )
        )
    return entries
