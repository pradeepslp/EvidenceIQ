"""Report export API: PDF, Markdown, and JSON investigation reports with audit logging."""

from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_client_ip, get_current_user, require_case_access
from app.db.session import get_db
from app.models.entities import Organization, User
from app.services.audit import record_audit_event
from app.services.reports import (
    build_case_report_data,
    render_report_json,
    render_report_markdown,
    render_report_pdf,
)

router = APIRouter(prefix="/cases/{case_id}/reports", tags=["reports"])


@router.get("/export")
def export_case_report(
    case_id: str,
    request: Request,
    fmt: Literal["pdf", "markdown", "json"] = Query(default="pdf", alias="format"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """Export an authorized investigation report in PDF, Markdown, or JSON format."""
    ip_addr = get_client_ip(request)
    ctx = require_case_access(db, current_user, case_id, ip_address=ip_addr)
    org = db.execute(select(Organization).where(Organization.id == ctx.case.organization_id)).scalar_one()

    data = build_case_report_data(
        db,
        organization=org,
        case=ctx.case,
        generated_by=current_user,
    )

    safe_case_num = ctx.case.case_number.replace(" ", "_").replace('"', "")
    if fmt == "json":
        content = render_report_json(data)
        media_type = "application/json"
        filename = f"EvidenceIQ_{safe_case_num}_report.json"
    elif fmt == "markdown":
        content = render_report_markdown(data)
        media_type = "text/markdown; charset=utf-8"
        filename = f"EvidenceIQ_{safe_case_num}_report.md"
    else:
        content = render_report_pdf(data)
        media_type = "application/pdf"
        filename = f"EvidenceIQ_{safe_case_num}_report.pdf"

    record_audit_event(
        db,
        action="report.exported",
        resource_type="case",
        resource_id=ctx.case.id,
        organization_id=ctx.case.organization_id,
        case_id=ctx.case.id,
        actor_id=current_user.id,
        metadata={
            "format": fmt,
            "size_bytes": len(content),
            "document_count": data["summary"]["document_count"],
            "finding_count": data["summary"]["finding_count"],
        },
        ip_address=ip_addr,
    )
    db.commit()

    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )
