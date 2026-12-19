"""FastAPI authentication and authorization dependencies.

Every protected endpoint resolves the authenticated user from a verified JWT
and strictly enforces organization and case membership roles on the backend.
"""

from dataclasses import dataclass
from typing import Iterable, Optional, Tuple

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import decode_access_token
from app.db.session import get_db
from app.models.entities import Case, CaseMembership, OrganizationMembership, User
from app.services.audit import record_audit_event

bearer_scheme = HTTPBearer(auto_error=False)

# Privilege ranking for role checks
ORG_ROLE_RANK = {
    "viewer": 10,
    "reviewer": 20,
    "analyst": 30,
    "lead_investigator": 40,
    "admin": 50,
    "owner": 60,
}

ORG_ADMIN_ROLES = {"owner", "admin"}
CASE_CREATOR_ORG_ROLES = {"owner", "admin", "lead_investigator"}


@dataclass(frozen=True)
class AuthorizedCaseContext:
    case: Case
    org_membership: OrganizationMembership
    case_membership: Optional[CaseMembership]
    effective_role: str


def get_client_ip(request: Request) -> Optional[str]:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


_PASSWORD_CHANGE_ALLOWLIST_SUFFIXES = (
    "/auth/me",
    "/auth/change-password",
    "/auth/logout",
)


def get_current_user(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials were not provided.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        payload = decode_access_token(credentials.credentials)
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    sub = str(payload.get("sub") or "")
    email = str(payload.get("email") or "").lower().strip()
    if not sub:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token is missing subject claim.",
        )

    user = db.execute(
        select(User).where((User.id == sub) | (User.supabase_auth_id == sub))
    ).scalar_one_or_none()

    if user is None and email:
        # Support first login of a pre-provisioned user linked via Supabase Auth ID
        user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
        if user is not None and not user.supabase_auth_id and "supabase" in str(payload.get("iss") or ""):
            user.supabase_auth_id = sub
            db.commit()
            db.refresh(user)

    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authenticated user account is unavailable or inactive.",
        )

    # Verify token version so password changes & full session revocations take effect immediately
    iss = str(payload.get("iss") or "")
    if iss == "evidenceiq-local":
        token_tv = payload.get("tv")
        if token_tv is not None and int(token_tv) != int(user.token_version):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Session has been invalidated. Please sign in again.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        # Immediately revoke tokens scoped to an organization the user was removed from
        token_org_id = payload.get("org_id")
        if token_org_id:
            active_org_mem = db.execute(
                select(OrganizationMembership.id).where(
                    OrganizationMembership.organization_id == str(token_org_id),
                    OrganizationMembership.user_id == user.id,
                )
            ).scalar_one_or_none()
            if active_org_mem is None:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Organization access has been revoked. Please sign in again.",
                    headers={"WWW-Authenticate": "Bearer"},
                )

    # Enforce mandatory password change server-side across all non-auth endpoints
    if user.must_change_password:
        path = request.url.path.rstrip("/")
        if not any(path.endswith(suffix) for suffix in _PASSWORD_CHANGE_ALLOWLIST_SUFFIXES):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Password change required before accessing workspace resources.",
            )

    return user


def require_org_membership(
    db: Session,
    user: User,
    organization_id: str,
    allowed_roles: Optional[Iterable[str]] = None,
    ip_address: Optional[str] = None,
) -> OrganizationMembership:
    membership = db.execute(
        select(OrganizationMembership).where(
            OrganizationMembership.organization_id == organization_id,
            OrganizationMembership.user_id == user.id,
        )
    ).scalar_one_or_none()

    if membership is None:
        record_audit_event(
            db,
            action="authz.org_access_denied",
            resource_type="organization",
            resource_id=organization_id,
            actor_id=user.id,
            outcome="denied",
            metadata={"reason": "not_a_member"},
            ip_address=ip_address,
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this organization.",
        )

    if allowed_roles is not None and membership.role not in set(allowed_roles):
        record_audit_event(
            db,
            action="authz.org_role_denied",
            resource_type="organization",
            resource_id=organization_id,
            organization_id=organization_id,
            actor_id=user.id,
            outcome="denied",
            metadata={"user_role": membership.role, "required_roles": sorted(set(allowed_roles))},
            ip_address=ip_address,
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your organization role does not permit this action.",
        )
    return membership


def require_case_access(
    db: Session,
    user: User,
    case_id: str,
    allowed_roles: Optional[Iterable[str]] = None,
    ip_address: Optional[str] = None,
) -> AuthorizedCaseContext:
    case = db.execute(select(Case).where(Case.id == case_id)).scalar_one_or_none()
    if case is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Case not found.")

    org_membership = db.execute(
        select(OrganizationMembership).where(
            OrganizationMembership.organization_id == case.organization_id,
            OrganizationMembership.user_id == user.id,
        )
    ).scalar_one_or_none()

    if org_membership is None:
        record_audit_event(
            db,
            action="authz.case_access_denied",
            resource_type="case",
            resource_id=case_id,
            actor_id=user.id,
            outcome="denied",
            metadata={"reason": "cross_org_denied"},
            ip_address=ip_address,
        )
        db.commit()
        # Return 404 to avoid leaking existence of cases across organizations
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Case not found.")

    case_membership = db.execute(
        select(CaseMembership).where(
            CaseMembership.case_id == case.id,
            CaseMembership.user_id == user.id,
        )
    ).scalar_one_or_none()

    # Org owners/admins have implicit oversight access; other org roles require explicit case membership
    if org_membership.role in ORG_ADMIN_ROLES:
        effective_role = org_membership.role
    elif case_membership is not None:
        effective_role = case_membership.role
    else:
        record_audit_event(
            db,
            action="authz.case_access_denied",
            resource_type="case",
            resource_id=case_id,
            organization_id=case.organization_id,
            case_id=case.id,
            actor_id=user.id,
            outcome="denied",
            metadata={"reason": "not_assigned_to_case", "org_role": org_membership.role},
            ip_address=ip_address,
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not assigned to this case.",
        )

    if allowed_roles is not None and effective_role not in set(allowed_roles):
        record_audit_event(
            db,
            action="authz.case_role_denied",
            resource_type="case",
            resource_id=case_id,
            organization_id=case.organization_id,
            case_id=case.id,
            actor_id=user.id,
            outcome="denied",
            metadata={"effective_role": effective_role, "required_roles": sorted(set(allowed_roles))},
            ip_address=ip_address,
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your case role does not permit this action.",
        )

    return AuthorizedCaseContext(
        case=case,
        org_membership=org_membership,
        case_membership=case_membership,
        effective_role=effective_role,
    )


def get_primary_org_membership(db: Session, user: User) -> Tuple[Optional[OrganizationMembership], list]:
    memberships = list(
        db.execute(
            select(OrganizationMembership).where(OrganizationMembership.user_id == user.id)
        ).scalars().all()
    )
    return (memberships[0] if memberships else None), memberships
