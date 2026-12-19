"""Pilot operations, monitoring metrics, and processing failure recovery endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import (
    ORG_ADMIN_ROLES,
    get_client_ip,
    get_current_user,
    get_primary_org_membership,
    require_case_access,
)
from app.core.config import get_settings
from app.core.logging_config import metrics
from app.db.session import check_database_health, get_db
from app.models.entities import Case, Document, Finding, ModelRun, ProcessingJob, User
from app.schemas.common import ProcessingJobResponse
from app.services.audit import record_audit_event
from app.workers.job_worker import get_job_runner, recover_stale_jobs

router = APIRouter(tags=["ops"])

RETRY_ROLES = {"owner", "admin", "lead_investigator", "analyst"}


@router.get("/ops/metrics")
def get_ops_metrics(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Return organization-scoped pilot monitoring metrics (owner/admin only)."""
    _primary, memberships = get_primary_org_membership(db, current_user)
    admin_org_ids = [m.organization_id for m in memberships if m.role in ORG_ADMIN_ROLES]
    if not admin_org_ids:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only organization Owners and Admins may view operations metrics.",
        )

    db_ok, dialect, db_detail = check_database_health()
    job_rows = db.execute(
        select(ProcessingJob.status, func.count(ProcessingJob.id))
        .where(ProcessingJob.organization_id.in_(admin_org_ids))
        .group_by(ProcessingJob.status)
    ).all()
    job_counts = {str(s): int(c) for s, c in job_rows}

    cases_count = db.execute(
        select(func.count(Case.id)).where(Case.organization_id.in_(admin_org_ids))
    ).scalar_one()
    docs_count = db.execute(
        select(func.count(Document.id)).where(Document.organization_id.in_(admin_org_ids))
    ).scalar_one()
    findings_count = db.execute(
        select(func.count(Finding.id)).where(Finding.organization_id.in_(admin_org_ids))
    ).scalar_one()
    runs_count = db.execute(
        select(func.count(ModelRun.id)).where(ModelRun.organization_id.in_(admin_org_ids))
    ).scalar_one()

    return {
        "database": {"healthy": db_ok, "dialect": dialect, "detail": db_detail},
        "process_metrics": metrics.snapshot(),
        "organization_scope_counts": {
            "cases": int(cases_count),
            "documents": int(docs_count),
            "findings": int(findings_count),
            "model_runs": int(runs_count),
            "jobs": {
                "queued": job_counts.get("queued", 0),
                "running": job_counts.get("running", 0),
                "succeeded": job_counts.get("succeeded", 0),
                "failed": job_counts.get("failed", 0),
                "dead_letter": job_counts.get("dead_letter", 0),
            },
        },
        "scalability_note": (
            "In-memory process metrics and SQLite/single-worker queue are scoped for a "
            "controlled 5-50 user pilot; move to Prometheus + external worker queue for production."
        ),
    }


@router.post("/ops/recover-stale-jobs")
def trigger_stale_job_recovery(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    _primary, memberships = get_primary_org_membership(db, current_user)
    admin_org_ids = [m.organization_id for m in memberships if m.role in ORG_ADMIN_ROLES]
    if not admin_org_ids:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only organization Owners and Admins may trigger job recovery.",
        )
    recovered = recover_stale_jobs(db, stale_after_seconds=300)
    record_audit_event(
        db,
        action="ops.stale_jobs_recovered",
        resource_type="processing_job",
        organization_id=admin_org_ids[0],
        actor_id=current_user.id,
        metadata={"recovered_count": recovered},
        ip_address=get_client_ip(request),
    )
    db.commit()
    if recovered and get_settings().job_worker_enabled:
        get_job_runner().wake()
    return {"recovered_jobs": recovered}


@router.post("/cases/{case_id}/jobs/{job_id}/retry", response_model=ProcessingJobResponse)
def retry_failed_job(
    case_id: str,
    job_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProcessingJobResponse:
    """Safely re-queue a failed or dead-letter processing job without mutating original evidence."""
    ip_addr = get_client_ip(request)
    ctx = require_case_access(
        db,
        current_user,
        case_id,
        allowed_roles=RETRY_ROLES,
        ip_address=ip_addr,
    )
    job = db.execute(
        select(ProcessingJob).where(ProcessingJob.id == job_id, ProcessingJob.case_id == case_id)
    ).scalar_one_or_none()
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Processing job not found.")
    if job.status not in ("failed", "dead_letter"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Only failed or dead_letter jobs can be retried (current status: {job.status}).",
        )

    job.status = "queued"
    job.attempts = 0
    job.last_error = None
    if job.document_id:
        doc = db.execute(select(Document).where(Document.id == job.document_id)).scalar_one_or_none()
        if doc is not None:
            doc.status = "queued"
            doc.error_message = None

    record_audit_event(
        db,
        action="job.retried",
        resource_type="processing_job",
        resource_id=job.id,
        organization_id=ctx.case.organization_id,
        case_id=ctx.case.id,
        actor_id=current_user.id,
        ip_address=ip_addr,
    )
    db.commit()
    db.refresh(job)

    if get_settings().job_worker_enabled:
        get_job_runner().wake()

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
