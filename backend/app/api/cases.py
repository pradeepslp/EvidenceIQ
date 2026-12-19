"""Cases and case membership management with strict RBAC and multi-tenant isolation."""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import (
    CASE_CREATOR_ORG_ROLES,
    ORG_ADMIN_ROLES,
    get_client_ip,
    get_current_user,
    get_primary_org_membership,
    require_case_access,
    require_org_membership,
)
from app.db.session import get_db
from app.models.entities import Case, CaseMembership, Document, OrganizationMembership, User
from app.schemas.common import (
    AddCaseMemberRequest,
    CaseMemberResponse,
    CaseResponse,
    CreateCaseRequest,
    UpdateCaseRequest,
)
from app.services.audit import record_audit_event

router = APIRouter(prefix="/cases", tags=["cases"])


def _serialize_case(db: Session, case: Case, effective_role: str) -> CaseResponse:
    doc_count = db.execute(
        select(func.count(Document.id)).where(Document.case_id == case.id)
    ).scalar_one()
    member_count = db.execute(
        select(func.count(CaseMembership.id)).where(CaseMembership.case_id == case.id)
    ).scalar_one()
    return CaseResponse(
        id=case.id,
        organization_id=case.organization_id,
        case_number=case.case_number,
        title=case.title,
        description=case.description,
        status=case.status,  # type: ignore[arg-type]
        classification=case.classification,
        allow_external_ai=case.allow_external_ai,
        effective_role=effective_role,
        created_by=case.created_by,
        document_count=int(doc_count),
        member_count=int(member_count),
        created_at=case.created_at,
        updated_at=case.updated_at,
    )


@router.get("", response_model=List[CaseResponse])
def list_cases(
    request: Request,
    organization_id: Optional[str] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[CaseResponse]:
    """List only cases the authenticated user is authorized to access."""
    ip_addr = get_client_ip(request)
    if organization_id:
        org_membership = require_org_membership(db, current_user, organization_id, ip_address=ip_addr)
        org_memberships = [org_membership]
    else:
        _, org_memberships = get_primary_org_membership(db, current_user)

    results: List[CaseResponse] = []
    for org_mem in org_memberships:
        if org_mem.role in ORG_ADMIN_ROLES:
            cases = db.execute(
                select(Case)
                .where(Case.organization_id == org_mem.organization_id)
                .order_by(Case.created_at.desc())
            ).scalars().all()
            for c in cases:
                results.append(_serialize_case(db, c, org_mem.role))
        else:
            rows = db.execute(
                select(Case, CaseMembership)
                .join(CaseMembership, CaseMembership.case_id == Case.id)
                .where(
                    Case.organization_id == org_mem.organization_id,
                    CaseMembership.user_id == current_user.id,
                )
                .order_by(Case.created_at.desc())
            ).all()
            for c, cm in rows:
                results.append(_serialize_case(db, c, cm.role))
    return results


@router.post("", response_model=CaseResponse, status_code=status.HTTP_201_CREATED)
def create_case(
    payload: CreateCaseRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CaseResponse:
    """Create a new forensic investigation case and assign the creator as lead investigator."""
    ip_addr = get_client_ip(request)
    if payload.organization_id:
        org_id = payload.organization_id
    else:
        primary, _ = get_primary_org_membership(db, current_user)
        if primary is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not belong to any organization.",
            )
        org_id = primary.organization_id

    org_membership = require_org_membership(
        db,
        current_user,
        org_id,
        allowed_roles=CASE_CREATOR_ORG_ROLES,
        ip_address=ip_addr,
    )

    normalized_number = payload.case_number.strip().upper()
    dup = db.execute(
        select(Case.id).where(Case.organization_id == org_id, Case.case_number == normalized_number)
    ).scalar_one_or_none()
    if dup is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Case number '{normalized_number}' already exists in this organization.",
        )

    case = Case(
        organization_id=org_id,
        case_number=normalized_number,
        title=payload.title.strip(),
        description=payload.description.strip() if payload.description else None,
        status="open",
        classification=payload.classification,
        allow_external_ai=payload.allow_external_ai,
        created_by=current_user.id,
    )
    db.add(case)
    db.flush()

    db.add(
        CaseMembership(
            case_id=case.id,
            user_id=current_user.id,
            role="lead_investigator",
            added_by=current_user.id,
        )
    )
    record_audit_event(
        db,
        action="case.created",
        resource_type="case",
        resource_id=case.id,
        organization_id=org_id,
        case_id=case.id,
        actor_id=current_user.id,
        metadata={
            "case_number": case.case_number,
            "classification": case.classification,
            "allow_external_ai": case.allow_external_ai,
        },
        ip_address=ip_addr,
    )
    db.commit()
    db.refresh(case)
    return _serialize_case(db, case, org_membership.role if org_membership.role in ORG_ADMIN_ROLES else "lead_investigator")


@router.get("/{case_id}", response_model=CaseResponse)
def get_case(
    case_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CaseResponse:
    ctx = require_case_access(db, current_user, case_id, ip_address=get_client_ip(request))
    return _serialize_case(db, ctx.case, ctx.effective_role)


@router.patch("/{case_id}", response_model=CaseResponse)
def update_case(
    case_id: str,
    payload: UpdateCaseRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CaseResponse:
    ctx = require_case_access(
        db,
        current_user,
        case_id,
        allowed_roles={"owner", "admin", "lead_investigator"},
        ip_address=get_client_ip(request),
    )
    case = ctx.case
    changes = {}
    for field in ("title", "description", "status", "classification", "allow_external_ai"):
        val = getattr(payload, field)
        if val is not None:
            cleaned = val.strip() if isinstance(val, str) else val
            changes[field] = {"from": getattr(case, field), "to": cleaned}
            setattr(case, field, cleaned)

    if changes:
        record_audit_event(
            db,
            action="case.updated",
            resource_type="case",
            resource_id=case.id,
            organization_id=case.organization_id,
            case_id=case.id,
            actor_id=current_user.id,
            metadata={"changes": changes},
            ip_address=get_client_ip(request),
        )
        db.commit()
        db.refresh(case)
    return _serialize_case(db, case, ctx.effective_role)


@router.get("/{case_id}/members", response_model=List[CaseMemberResponse])
def list_case_members(
    case_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[CaseMemberResponse]:
    require_case_access(db, current_user, case_id, ip_address=get_client_ip(request))
    rows = db.execute(
        select(CaseMembership, User)
        .join(User, User.id == CaseMembership.user_id)
        .where(CaseMembership.case_id == case_id)
        .order_by(CaseMembership.created_at.asc())
    ).all()
    return [
        CaseMemberResponse(
            membership_id=cm.id,
            user_id=u.id,
            email=u.email,
            full_name=u.full_name,
            role=cm.role,  # type: ignore[arg-type]
            created_at=cm.created_at,
        )
        for cm, u in rows
    ]


@router.post("/{case_id}/members", response_model=CaseMemberResponse, status_code=status.HTTP_201_CREATED)
def add_case_member(
    case_id: str,
    payload: AddCaseMemberRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CaseMemberResponse:
    ip_addr = get_client_ip(request)
    ctx = require_case_access(
        db,
        current_user,
        case_id,
        allowed_roles={"owner", "admin", "lead_investigator"},
        ip_address=ip_addr,
    )
    # Enforce same-organization membership before allowing case assignment
    target_org_mem = db.execute(
        select(OrganizationMembership).where(
            OrganizationMembership.organization_id == ctx.case.organization_id,
            OrganizationMembership.user_id == payload.user_id,
        )
    ).scalar_one_or_none()
    if target_org_mem is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Target user must belong to the same organization before joining a case.",
        )

    existing = db.execute(
        select(CaseMembership).where(
            CaseMembership.case_id == case_id,
            CaseMembership.user_id == payload.user_id,
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="User is already assigned to this case.",
        )

    cm = CaseMembership(
        case_id=case_id,
        user_id=payload.user_id,
        role=payload.role,
        added_by=current_user.id,
    )
    db.add(cm)
    db.flush()

    target_user = db.execute(select(User).where(User.id == payload.user_id)).scalar_one()
    record_audit_event(
        db,
        action="case.member_added",
        resource_type="case_membership",
        resource_id=cm.id,
        organization_id=ctx.case.organization_id,
        case_id=case_id,
        actor_id=current_user.id,
        metadata={"target_user_id": payload.user_id, "role": payload.role},
        ip_address=ip_addr,
    )
    db.commit()
    db.refresh(cm)

    return CaseMemberResponse(
        membership_id=cm.id,
        user_id=target_user.id,
        email=target_user.email,
        full_name=target_user.full_name,
        role=cm.role,  # type: ignore[arg-type]
        created_at=cm.created_at,
    )


@router.delete("/{case_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_case_member(
    case_id: str,
    user_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    ip_addr = get_client_ip(request)
    ctx = require_case_access(
        db,
        current_user,
        case_id,
        allowed_roles={"owner", "admin", "lead_investigator"},
        ip_address=ip_addr,
    )
    cm = db.execute(
        select(CaseMembership).where(
            CaseMembership.case_id == case_id,
            CaseMembership.user_id == user_id,
        )
    ).scalar_one_or_none()
    if cm is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Case member not found.")

    db.delete(cm)
    record_audit_event(
        db,
        action="case.member_removed",
        resource_type="case_membership",
        resource_id=cm.id,
        organization_id=ctx.case.organization_id,
        case_id=case_id,
        actor_id=current_user.id,
        metadata={"target_user_id": user_id},
        ip_address=ip_addr,
    )
    db.commit()
