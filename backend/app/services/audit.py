"""Append-only audit event recording helper."""

from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from app.models.entities import AuditEvent


def record_audit_event(
    db: Session,
    *,
    action: str,
    resource_type: str,
    resource_id: Optional[str] = None,
    organization_id: Optional[str] = None,
    case_id: Optional[str] = None,
    actor_id: Optional[str] = None,
    outcome: str = "success",
    metadata: Optional[Dict[str, Any]] = None,
    ip_address: Optional[str] = None,
) -> AuditEvent:
    """Append an immutable audit event record to the current database session."""
    event = AuditEvent(
        organization_id=organization_id,
        case_id=case_id,
        actor_id=actor_id,
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id is not None else None,
        outcome=outcome,
        metadata_json=metadata or {},
        ip_address=ip_address,
    )
    db.add(event)
    db.flush()
    return event
