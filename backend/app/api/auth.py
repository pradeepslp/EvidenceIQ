"""Authentication endpoints: organization registration, login, profile, and password management."""

from datetime import datetime, timezone
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_client_ip, get_current_user
from app.core.rate_limit import login_rate_limiter, password_change_limiter
from app.core.security import (
    create_access_token,
    hash_password,
    slugify,
    validate_password_strength,
    verify_password,
)
from app.db.session import get_db
from app.models.entities import Organization, OrganizationMembership, User
from app.schemas.common import (
    AuthResponse,
    ChangePasswordRequest,
    LoginRequest,
    MembershipSummary,
    OrganizationSummary,
    RegisterRequest,
    UserProfile,
)
from app.services.audit import record_audit_event
from app.services.supabase_client import get_supabase_client

router = APIRouter(prefix="/auth", tags=["auth"])


def _build_user_profile(db: Session, user: User) -> tuple[UserProfile, List[OrganizationMembership]]:
    rows = list(
        db.execute(
            select(OrganizationMembership, Organization)
            .join(Organization, Organization.id == OrganizationMembership.organization_id)
            .where(OrganizationMembership.user_id == user.id)
            .order_by(OrganizationMembership.created_at.asc())
        ).all()
    )
    memberships = [
        MembershipSummary(
            organization_id=org.id,
            organization_name=org.name,
            organization_slug=org.slug,
            role=m.role,  # type: ignore[arg-type]
            ai_data_processing_approved=org.ai_data_processing_approved,
        )
        for m, org in rows
    ]
    profile = UserProfile(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        is_active=user.is_active,
        must_change_password=bool(user.must_change_password),
        password_changed_at=user.password_changed_at,
        created_at=user.created_at,
        memberships=memberships,
    )
    return profile, [m for m, _ in rows]


def _unique_org_slug(db: Session, org_name: str) -> str:
    base = slugify(org_name)
    candidate = base
    suffix = 1
    while db.execute(select(Organization.id).where(Organization.slug == candidate)).scalar_one_or_none():
        suffix += 1
        candidate = f"{base[:56]}-{suffix}"
    return candidate


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register_organization(
    payload: RegisterRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> AuthResponse:
    """Register a new organization and its initial owner account."""
    normalized_email = payload.email.lower().strip()
    existing_user = db.execute(select(User).where(User.email == normalized_email)).scalar_one_or_none()
    if existing_user is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email address already exists.",
        )

    org = Organization(
        name=payload.organization_name.strip(),
        slug=_unique_org_slug(db, payload.organization_name),
        description=payload.organization_description.strip() if payload.organization_description else None,
        ai_data_processing_approved=False,
    )
    user = User(
        email=normalized_email,
        full_name=payload.full_name.strip(),
        password_hash=hash_password(payload.password),
        is_active=True,
    )
    db.add(org)
    db.add(user)
    db.flush()

    membership = OrganizationMembership(
        organization_id=org.id,
        user_id=user.id,
        role="owner",
    )
    db.add(membership)
    db.flush()

    record_audit_event(
        db,
        action="org.registered",
        resource_type="organization",
        resource_id=org.id,
        organization_id=org.id,
        actor_id=user.id,
        metadata={"org_slug": org.slug, "owner_email": user.email},
        ip_address=get_client_ip(request),
    )
    db.commit()
    db.refresh(org)
    db.refresh(user)

    token = create_access_token(
        subject=user.id,
        email=user.email,
        extra_claims={"org_id": org.id, "role": "owner", "tv": user.token_version},
    )
    profile, _ = _build_user_profile(db, user)
    return AuthResponse(
        access_token=token,
        user=profile,
        active_organization=OrganizationSummary.model_validate(org),
    )


@router.post("/login", response_model=AuthResponse)
def login(
    payload: LoginRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> AuthResponse:
    """Authenticate an existing user and return a signed JWT access token."""
    normalized_email = payload.email.lower().strip()
    ip_addr = get_client_ip(request)
    login_rate_limiter.check(f"{ip_addr or 'unknown'}:{normalized_email}")
    user = db.execute(select(User).where(User.email == normalized_email)).scalar_one_or_none()

    if user is None or not user.is_active or not verify_password(payload.password, user.password_hash):
        record_audit_event(
            db,
            action="auth.login_failed",
            resource_type="user",
            resource_id=user.id if user else None,
            actor_id=user.id if user else None,
            outcome="denied",
            metadata={"email": normalized_email},
            ip_address=ip_addr,
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    profile, raw_memberships = _build_user_profile(db, user)
    if not raw_memberships:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is not assigned to any active organization.",
        )

    primary_membership = raw_memberships[0]
    active_org = db.execute(
        select(Organization).where(Organization.id == primary_membership.organization_id)
    ).scalar_one()

    record_audit_event(
        db,
        action="auth.login_succeeded",
        resource_type="user",
        resource_id=user.id,
        organization_id=active_org.id,
        actor_id=user.id,
        metadata={"role": primary_membership.role},
        ip_address=ip_addr,
    )
    db.commit()

    token = create_access_token(
        subject=user.id,
        email=user.email,
        extra_claims={
            "org_id": active_org.id,
            "role": primary_membership.role,
            "tv": user.token_version,
        },
    )
    return AuthResponse(
        access_token=token,
        user=profile,
        active_organization=OrganizationSummary.model_validate(active_org),
    )


@router.post("/change-password", response_model=AuthResponse)
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AuthResponse:
    """Allow an authenticated user to change ONLY their own password securely.

    Clears must_change_password, increments token_version to invalidate prior
    sessions/tokens, records an audit event without logging any password, and
    returns a fresh access token.
    """
    ip_addr = get_client_ip(request)
    password_change_limiter.check(f"{current_user.id}:{ip_addr or 'unknown'}")

    # Resolve primary org membership for audit trail & fresh JWT
    profile, raw_memberships = _build_user_profile(db, current_user)
    if not raw_memberships:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is not assigned to any active organization.",
        )
    primary_membership = raw_memberships[0]

    # Verify current password in constant time
    if not verify_password(payload.current_password, current_user.password_hash):
        record_audit_event(
            db,
            action="auth.password_change_failed",
            resource_type="user",
            resource_id=current_user.id,
            organization_id=primary_membership.organization_id,
            actor_id=current_user.id,
            outcome="denied",
            metadata={"reason": "invalid_current_password"},
            ip_address=ip_addr,
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect.",
        )

    if payload.new_password != payload.confirm_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password and confirmation do not match.",
        )

    try:
        validate_password_strength(payload.new_password)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    # Disallow reusing current / temporary password
    if verify_password(payload.new_password, current_user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password must be different from your current password.",
        )

    # Sync password update with Supabase Auth when configured & linked
    supa = get_supabase_client()
    if supa.is_configured and current_user.supabase_auth_id:
        try:
            supa.update_user_password(current_user.supabase_auth_id, payload.new_password)
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Identity provider password update failed: {type(exc).__name__}",
            ) from exc

    was_mandatory = bool(current_user.must_change_password)
    current_user.password_hash = hash_password(payload.new_password)
    current_user.must_change_password = False
    current_user.password_changed_at = datetime.now(timezone.utc)
    current_user.token_version = int(current_user.token_version) + 1

    record_audit_event(
        db,
        action="auth.mandatory_password_changed" if was_mandatory else "auth.password_changed",
        resource_type="user",
        resource_id=current_user.id,
        organization_id=primary_membership.organization_id,
        actor_id=current_user.id,
        outcome="success",
        metadata={"mandatory_reset_cleared": was_mandatory},
        ip_address=ip_addr,
    )
    db.commit()
    db.refresh(current_user)

    active_org = db.execute(
        select(Organization).where(Organization.id == primary_membership.organization_id)
    ).scalar_one()
    updated_profile, _ = _build_user_profile(db, current_user)
    new_token = create_access_token(
        subject=current_user.id,
        email=current_user.email,
        extra_claims={
            "org_id": active_org.id,
            "role": primary_membership.role,
            "tv": current_user.token_version,
        },
    )
    return AuthResponse(
        access_token=new_token,
        user=updated_profile,
        active_organization=OrganizationSummary.model_validate(active_org),
    )


@router.get("/me", response_model=UserProfile)
def get_me(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserProfile:
    profile, _ = _build_user_profile(db, current_user)
    return profile


@router.post("/logout", status_code=status.HTTP_200_OK)
def logout(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    membership = db.execute(
        select(OrganizationMembership).where(OrganizationMembership.user_id == current_user.id)
    ).scalars().first()
    record_audit_event(
        db,
        action="auth.logout",
        resource_type="user",
        resource_id=current_user.id,
        organization_id=membership.organization_id if membership else None,
        actor_id=current_user.id,
        ip_address=get_client_ip(request),
    )
    db.commit()
    return {"status": "logged_out"}
