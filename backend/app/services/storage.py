"""Immutable private evidence storage adapter (local write-once & Supabase Storage)."""

from abc import ABC, abstractmethod
import hashlib
import hmac
import os
from pathlib import Path
import stat
from typing import Tuple

from app.core.config import get_settings
from app.services.supabase_client import get_supabase_client


class StorageConflictError(RuntimeError):
    """Raised when attempting to overwrite an existing immutable evidence object."""


class StorageObjectMissingError(FileNotFoundError):
    """Raised when an expected evidence object cannot be found in storage."""


def build_storage_key(organization_id: str, case_id: str, document_id: str, sha256_hash: str, ext: str) -> str:
    """Construct a deterministic, content-addressed, non-colliding storage key."""
    safe_ext = ext.lower().lstrip(".")
    if safe_ext not in {"pdf", "docx", "txt"}:
        safe_ext = "bin"
    return f"orgs/{organization_id}/cases/{case_id}/docs/{document_id}/{sha256_hash}.{safe_ext}"


class ImmutableStorageBackend(ABC):
    """Write-once storage contract ensuring original evidence bytes are never modified."""

    name: str

    @abstractmethod
    def put_once(self, storage_key: str, data: bytes, content_type: str) -> str:
        """Persist bytes immutably; fail if object already exists."""

    @abstractmethod
    def get_bytes(self, storage_key: str) -> bytes:
        """Retrieve exact stored bytes."""

    @abstractmethod
    def exists(self, storage_key: str) -> bool:
        """Check whether object exists in storage."""


class LocalImmutableStorage(ImmutableStorageBackend):
    """Local private filesystem write-once store with path-traversal protection."""

    name = "local"

    def __init__(self, root_dir: str) -> None:
        self.root = Path(root_dir).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _safe_path(self, storage_key: str) -> Path:
        clean_rel = storage_key.lstrip("/\\").replace("\\", "/")
        if ".." in Path(clean_rel).parts:
            raise ValueError("Invalid storage key: path traversal detected.")
        candidate = (self.root / clean_rel).resolve()
        try:
            candidate.relative_to(self.root)
        except ValueError as exc:
            raise ValueError("Storage key resolves outside private storage root.") from exc
        return candidate

    def put_once(self, storage_key: str, data: bytes, content_type: str) -> str:  # noqa: ARG002
        target = self._safe_path(storage_key)
        target.parent.mkdir(parents=True, exist_ok=True)

        # Atomic O_CREAT | O_EXCL guarantees write-once semantics (never overwrites)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        if hasattr(os, "O_BINARY"):
            flags |= os.O_BINARY
        try:
            fd = os.open(str(target), flags, 0o444)
        except FileExistsError as exc:
            raise StorageConflictError(f"Immutable evidence object already exists: {storage_key}") from exc

        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
        finally:
            # Mark file read-only on disk as defense in depth
            try:
                os.chmod(target, stat.S_IREAD | stat.S_IRGRP | stat.S_IROTH)
            except OSError:
                pass
        return storage_key

    def get_bytes(self, storage_key: str) -> bytes:
        target = self._safe_path(storage_key)
        if not target.is_file():
            raise StorageObjectMissingError(f"Evidence object missing: {storage_key}")
        return target.read_bytes()

    def exists(self, storage_key: str) -> bool:
        return self._safe_path(storage_key).is_file()


class SupabaseImmutableStorage(ImmutableStorageBackend):
    """Private Supabase Storage bucket backend with x-upsert: false."""

    name = "supabase"

    def __init__(self) -> None:
        self.client = get_supabase_client()

    def put_once(self, storage_key: str, data: bytes, content_type: str) -> str:
        return self.client.upload_immutable_object(storage_key, data, content_type)

    def get_bytes(self, storage_key: str) -> bytes:
        return self.client.download_object(storage_key)

    def exists(self, storage_key: str) -> bool:
        try:
            _ = self.client.download_object(storage_key)
            return True
        except Exception:
            return False


def get_storage_backend() -> ImmutableStorageBackend:
    settings = get_settings()
    if settings.storage_backend == "supabase" and get_supabase_client().is_configured:
        return SupabaseImmutableStorage()
    return LocalImmutableStorage(settings.local_storage_root)


def verify_sha256_integrity(data: bytes, expected_sha256: str) -> Tuple[bool, str]:
    """Recompute SHA-256 on raw bytes and compare in constant time."""
    actual = hashlib.sha256(data).hexdigest()
    matches = hmac.compare_digest(actual.lower(), expected_sha256.lower())
    return matches, actual
