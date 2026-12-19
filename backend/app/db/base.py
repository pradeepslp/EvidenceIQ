"""SQLAlchemy declarative base and shared model helpers."""

from datetime import datetime, timezone
import uuid

from sqlalchemy.orm import DeclarativeBase


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_uuid() -> str:
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    """Base class for all EvidenceIQ ORM models."""
