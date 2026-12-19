"""Supabase HTTP client wrapper for Auth, Storage, and connectivity checks.

Uses httpx directly to keep dependencies lean and enforce explicit timeouts,
strict error handling, and private write-once storage semantics.
"""

from dataclasses import dataclass
from typing import Any, Dict, Optional

import httpx

from app.core.config import get_settings


@dataclass(frozen=True)
class SupabaseStatus:
    configured: bool
    reachable: bool
    storage_bucket: str
    detail: str


def _is_placeholder(value: str) -> bool:
    lowered = value.strip().lower()
    return (
        not lowered
        or "your-project-ref" in lowered
        or "your-supabase-" in lowered
        or "replace-with-" in lowered
    )


class SupabaseClient:
    """Thin server-side Supabase client honoring least privilege."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.base_url = self.settings.supabase_url.rstrip("/")
        self.anon_key = self.settings.supabase_anon_key
        self.service_role_key = self.settings.supabase_service_role_key
        self.bucket = self.settings.supabase_storage_bucket

    @property
    def is_configured(self) -> bool:
        return (
            not _is_placeholder(self.base_url)
            and (not _is_placeholder(self.service_role_key) or not _is_placeholder(self.anon_key))
        )

    def _admin_headers(self, content_type: Optional[str] = "application/json") -> Dict[str, str]:
        key = self.service_role_key or self.anon_key
        headers = {
            "apikey": key,
            "Authorization": f"Bearer {key}",
        }
        if content_type:
            headers["Content-Type"] = content_type
        return headers

    def health_check(self) -> SupabaseStatus:
        if not self.is_configured:
            return SupabaseStatus(
                configured=False,
                reachable=False,
                storage_bucket=self.bucket,
                detail="not_configured (using local database/storage fallback)",
            )
        try:
            with httpx.Client(timeout=3.0) as client:
                resp = client.get(
                    f"{self.base_url}/auth/v1/health",
                    headers={"apikey": self.anon_key or self.service_role_key},
                )
            ok = resp.status_code == 200
            return SupabaseStatus(
                configured=True,
                reachable=ok,
                storage_bucket=self.bucket,
                detail="connected" if ok else f"http_{resp.status_code}",
            )
        except Exception as exc:
            return SupabaseStatus(
                configured=True,
                reachable=False,
                storage_bucket=self.bucket,
                detail=f"unreachable: {type(exc).__name__}",
            )

    def upload_immutable_object(self, storage_key: str, data: bytes, content_type: str) -> str:
        """Upload object with upsert=false so existing evidence can never be overwritten."""
        if not (self.base_url and self.service_role_key):
            raise RuntimeError("Supabase service role key is required for private storage uploads.")
        headers = self._admin_headers(content_type=content_type)
        headers["x-upsert"] = "false"
        url = f"{self.base_url}/storage/v1/object/{self.bucket}/{storage_key.lstrip('/')}"
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(url, headers=headers, content=data)
            if resp.status_code not in (200, 201):
                raise RuntimeError(f"Supabase storage upload failed ({resp.status_code}): {resp.text}")
        return storage_key

    def download_object(self, storage_key: str) -> bytes:
        if not (self.base_url and self.service_role_key):
            raise RuntimeError("Supabase service role key is required for private storage reads.")
        url = f"{self.base_url}/storage/v1/object/{self.bucket}/{storage_key.lstrip('/')}"
        with httpx.Client(timeout=30.0) as client:
            resp = client.get(url, headers=self._admin_headers(content_type=None))
            if resp.status_code != 200:
                raise RuntimeError(f"Supabase storage download failed ({resp.status_code}).")
            return resp.content

    def get_auth_user(self, access_token: str) -> Dict[str, Any]:
        """Validate a user access token against Supabase Auth API."""
        if not self.is_configured:
            raise RuntimeError("Supabase Auth is not configured.")
        with httpx.Client(timeout=5.0) as client:
            resp = client.get(
                f"{self.base_url}/auth/v1/user",
                headers={
                    "apikey": self.anon_key or self.service_role_key,
                    "Authorization": f"Bearer {access_token}",
                },
            )
            if resp.status_code != 200:
                raise ValueError("Invalid Supabase Auth session token.")
            return resp.json()

    def update_user_password(self, supabase_auth_id: str, new_password: str) -> None:
        """Update a user's password via Supabase Admin Auth API when linked."""
        if not (self.base_url and self.service_role_key):
            raise RuntimeError("Supabase service role key is required to update Auth passwords.")
        with httpx.Client(timeout=10.0) as client:
            resp = client.put(
                f"{self.base_url}/auth/v1/admin/users/{supabase_auth_id}",
                headers=self._admin_headers(),
                json={"password": new_password},
            )
            if resp.status_code not in (200, 204):
                raise RuntimeError(f"Supabase password update failed ({resp.status_code}).")


def get_supabase_client() -> SupabaseClient:
    return SupabaseClient()
