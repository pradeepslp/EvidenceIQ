"""Organization management, member roles, AI data-processing governance, and audit log API."""

from datetime import datetime, timezone
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.api.deps import ORG_ADMIN_ROLES, get_client_ip, get_current_user, require_org_membership
from app.core.security import hash_password
from app.db.session import get_db
from app.models.entities import (
    AuditEvent,
    Case,
    CaseMembership,
    Organization,
    OrganizationMembership,
    User,
)
from app.schemas.common import (
    AddOrgMemberRequest,
    AuditEventResponse,
    OrganizationSummary,
    OrgMemberResponse,
    RemoveMemberResponse,
    UpdateOrgAIGovernanceRequest,
    UpdateOrgMemberRoleRequest,
)
from app.services.audit import record_audit_event

router = APIRouter(prefix="/organizations", tags=["organizations"])


@router.get("/{org_id}", response_model=OrganizationSummary)
def get_organization(
    org_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrganizationSummary:
    require_org_membership(db, current_user, org_id, ip_address=get_client_ip(request))
    org = db.execute(select(Organization).where(Organization.id == org_id)).scalar_one()
    return OrganizationSummary.model_validate(org)


@router.patch("/{org_id}/ai-governance", response_model=OrganizationSummary)
def update_ai_governance(
    org_id: str,
    payload: UpdateOrgAIGovernanceRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrganizationSummary:
    """Explicitly approve or revoke external AI data processing for this organization."""
    require_org_membership(
        db,
        current_user,
        org_id,
        allowed_roles=ORG_ADMIN_ROLES,
        ip_address=get_client_ip(request),
    )
    org = db.execute(select(Organization).where(Organization.id == org_id)).scalar_one()
    previous = org.ai_data_processing_approved

    org.ai_data_processing_approved = payload.ai_data_processing_approved
    org.ai_dpa_reference = payload.ai_dpa_reference.strip() if payload.ai_dpa_reference else None
    org.ai_approved_at = datetime.now(timezone.utc) if payload.ai_data_processing_approved else None

    record_audit_event(
        db,
        action="org.ai_governance_updated",
        resource_type="organization",
        resource_id=org.id,
        organization_id=org.id,
        actor_id=current_user.id,
        metadata={
            "previous_approved": previous,
            "new_approved": org.ai_data_processing_approved,
            "dpa_reference": org.ai_dpa_reference,
        },
        ip_address=get_client_ip(request),
    )
    db.commit()
    db.refresh(org)
    return OrganizationSummary.model_validate(org)


@router.get("/{org_id}/members", response_model=List[OrgMemberResponse])
def list_org_members(
    org_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[OrgMemberResponse]:
    require_org_membership(db, current_user, org_id, ip_address=get_client_ip(request))
    rows = db.execute(
        select(OrganizationMembership, User)
        .join(User, User.id == OrganizationMembership.user_id)
        .where(OrganizationMembership.organization_id == org_id)
        .order_by(OrganizationMembership.created_at.asc())
    ).all()
    return [
        OrgMemberResponse(
            membership_id=m.id,
            user_id=u.id,
            email=u.email,
            full_name=u.full_name,
            role=m.role,  # type: ignore[arg-type]
            is_active=u.is_active,
            must_change_password=bool(u.must_change_password),
            created_at=m.created_at,
        )
        for m, u in rows
    ]


@router.post("/{org_id}/members", response_model=OrgMemberResponse, status_code=status.HTTP_201_CREATED)
def add_org_member(
    org_id: str,
    payload: AddOrgMemberRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrgMemberResponse:
    """Provision a new user into the organization (owner/admin only)."""
    actor_membership = require_org_membership(
        db,
        current_user,
        org_id,
        allowed_roles=ORG_ADMIN_ROLES,
        ip_address=get_client_ip(request),
    )
    if payload.role == "owner" and actor_membership.role != "owner":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only an organization owner can assign the owner role.",
        )

    normalized_email = payload.email.lower().strip()
    user = db.execute(select(User).where(User.email == normalized_email)).scalar_one_or_none()
    if user is None:
        user = User(
            email=normalized_email,
            full_name=payload.full_name.strip(),
            password_hash=hash_password(payload.password),
            must_change_password=True,  # Temporary password MUST be changed on first login
            is_active=True,
        )
        db.add(user)
        db.flush()
    else:
        existing_membership = db.execute(
            select(OrganizationMembership).where(
                OrganizationMembership.organization_id == org_id,
                OrganizationMembership.user_id == user.id,
            )
        ).scalar_one_or_none()
        if existing_membership is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This user is already a member of the organization.",
            )

    membership = OrganizationMembership(
        organization_id=org_id,
        user_id=user.id,
        role=payload.role,
    )
    db.add(membership)
    db.flush()

    record_audit_event(
        db,
        action="org.member_added",
        resource_type="organization_membership",
        resource_id=membership.id,
        organization_id=org_id,
        actor_id=current_user.id,
        metadata={"member_user_id": user.id, "member_email": user.email, "role": payload.role},
        ip_address=get_client_ip(request),
    )
    db.commit()
    db.refresh(membership)
    db.refresh(user)

    return OrgMemberResponse(
        membership_id=membership.id,
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=membership.role,  # type: ignore[arg-type]
        is_active=user.is_active,
        must_change_password=bool(user.must_change_password),
        created_at=membership.created_at,
    )


@router.patch("/{org_id}/members/{membership_id}", response_model=OrgMemberResponse)
def update_org_member_role(
    org_id: str,
    membership_id: str,
    payload: UpdateOrgMemberRoleRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrgMemberResponse:
    actor_membership = require_org_membership(
        db,
        current_user,
        org_id,
        allowed_roles=ORG_ADMIN_ROLES,
        ip_address=get_client_ip(request),
    )
    membership = db.execute(
        select(OrganizationMembership).where(
            OrganizationMembership.id == membership_id,
            OrganizationMembership.organization_id == org_id,
        )
    ).scalar_one_or_none()
    if membership is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization member not found.")

    if (membership.role == "owner" or payload.role == "owner") and actor_membership.role != "owner":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only an organization owner can modify owner role assignments.",
        )
    if membership.role == "owner" and payload.role != "owner":
        owner_count = len(
            db.execute(
                select(OrganizationMembership.id).where(
                    OrganizationMembership.organization_id == org_id,
                    OrganizationMembership.role == "owner",
                )
            ).all()
        )
        if owner_count <= 1:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot demote the last owner of the organization.",
            )

    prev_role = membership.role
    membership.role = payload.role
    user = db.execute(select(User).where(User.id == membership.user_id)).scalar_one()

    record_audit_event(
        db,
        action="org.member_role_updated",
        resource_type="organization_membership",
        resource_id=membership.id,
        organization_id=org_id,
        actor_id=current_user.id,
        metadata={"member_user_id": user.id, "previous_role": prev_role, "new_role": payload.role},
        ip_address=get_client_ip(request),
    )
    db.commit()
    db.refresh(membership)

    return OrgMemberResponse(
        membership_id=membership.id,
        user_id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=membership.role,  # type: ignore[arg-type]
        is_active=user.is_active,
        must_change_password=bool(user.must_change_password),
        created_at=membership.created_at,
    )


@router.delete("/{org_id}/members/{membership_id}", response_model=RemoveMemberResponse)
def remove_org_member(
    org_id: str,
    membership_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RemoveMemberResponse:
    """Owner-only safe membership removal.

    Removes ONLY organization and org-scoped case memberships, preserving the
    underlying User record, other organization memberships, and all historical
    cases, evidence, findings, reviews, and audit records. Immediately revokes
    active sessions/tokens for this organization.
    """
    ip_addr = get_client_ip(request)
    require_org_membership(
        db,
        current_user,
        org_id,
        allowed_roles={"owner"},
        ip_address=ip_addr,
    )

    membership = db.execute(
        select(OrganizationMembership).where(
            OrganizationMembership.id == membership_id,
            OrganizationMembership.organization_id == org_id,
        )
    ).scalar_one_or_none()
    if membership is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization member not found.",
        )

    target_user = db.execute(select(User).where(User.id == membership.user_id)).scalar_one()

    # Prevent accidental self-deletion
    if target_user.id == current_user.id:
        record_audit_event(
            db,
            action="org.member_removal_denied",
            resource_type="organization_membership",
            resource_id=membership.id,
            organization_id=org_id,
            actor_id=current_user.id,
            outcome="denied",
            metadata={"reason": "self_deletion_blocked", "target_user_id": target_user.id},
            ip_address=ip_addr,
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot delete your own account from the organization.",
        )

    # Prevent removing the last remaining Owner
    if membership.role == "owner":
        owner_count = len(
            db.execute(
                select(OrganizationMembership.id).where(
                    OrganizationMembership.organization_id == org_id,
                    OrganizationMembership.role == "owner",
                )
            ).all()
        )
        if owner_count <= 1:
            record_audit_event(
                db,
                action="org.member_removal_denied",
                resource_type="organization_membership",
                resource_id=membership.id,
                organization_id=org_id,
                actor_id=current_user.id,
                outcome="denied",
                metadata={"reason": "last_owner_protected", "target_user_id": target_user.id},
                ip_address=ip_addr,
            )
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot remove the last remaining Owner of the organization.",
            )

    removed_role = membership.role
    removed_membership_id = membership.id

    # Revoke case memberships strictly within this organization (cases & evidence remain intact)
    org_case_ids = list(
        db.execute(select(Case.id).where(Case.organization_id == org_id)).scalars().all()
    )
    case_memberships_revoked = 0
    if org_case_ids:
        result = db.execute(
            delete(CaseMembership).where(
                CaseMembership.user_id == target_user.id,
                CaseMembership.case_id.in_(org_case_ids),
            )
        )
        case_memberships_revoked = int(result.rowcount or 0)

    db.delete(membership)
    db.flush()

    # Check if user still belongs to any other org; if not, bump token_version globally too
    remaining_other_orgs = db.execute(
        select(OrganizationMembership.id).where(OrganizationMembership.user_id == target_user.id)
    ).first()
    if remaining_other_orgs is None:
        target_user.token_version = int(target_user.token_version) + 1
    sessions_invalidated = True  # Org-scoped JWTs are ALWAYS rejected on next request

    record_audit_event(
        db,
        action="org.member_removed",
        resource_type="organization_membership",
        resource_id=removed_membership_id,
        organization_id=org_id,
        actor_id=current_user.id,
        outcome="success",
        metadata={
            "removed_user_id": target_user.id,
            "removed_user_email": target_user.email,
            "removed_user_name": target_user.full_name,
            "removed_role": removed_role,
            "case_memberships_revoked": case_memberships_revoked,
            "underlying_user_preserved": True,
        },
        ip_address=ip_addr,
    )
    db.commit()

    return RemoveMemberResponse(
        membership_id=removed_membership_id,
        user_id=target_user.id,
        email=target_user.email,
        full_name=target_user.full_name,
        removed_role=removed_role,  # type: ignore[arg-type]
        case_memberships_revoked=case_memberships_revoked,
        sessions_invalidated=sessions_invalidated,
    )


@router.get("/{org_id}/audit-events", response_model=List[AuditEventResponse])
def list_audit_events(
    org_id: str,
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[AuditEventResponse]:
    require_org_membership(
        db,
        current_user,
        org_id,
        allowed_roles=ORG_ADMIN_ROLES,
        ip_address=get_client_ip(request),
    )
    events = db.execute(
        select(AuditEvent)
        .where(AuditEvent.organization_id == org_id)
        .order_by(AuditEvent.created_at.desc())
        .limit(limit)
    ).scalars().all()
    return [
        AuditEventResponse(
            id=e.id,
            organization_id=e.organization_id,
            case_id=e.case_id,
            actor_id=e.actor_id,
            action=e.action,
            resource_type=e.resource_type,
            resource_id=e.resource_id,
            outcome=e.outcome,
            metadata_json=e.metadata_json or {},
            ip_address=e.ip_address,
            created_at=e.created_at,
        )
        for e in events
    ]
