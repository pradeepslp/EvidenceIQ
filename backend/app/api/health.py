"""Health-check endpoints verifying database and Supabase configuration."""

from datetime import datetime, timezone

from fastapi import APIRouter, Response, status

from app.core.config import get_settings
from app.db.session import check_database_health
from app.schemas.common import HealthComponent, HealthResponse
from app.services.supabase_client import get_supabase_client

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
def health_check(response: Response) -> HealthResponse:
    settings = get_settings()
    db_ok, dialect, db_detail = check_database_health()
    supa_status = get_supabase_client().health_check()

    overall_ok = db_ok and (not supa_status.configured or supa_status.reachable)
    if not db_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return HealthResponse(
        status="ok" if overall_ok else "degraded",
        service=settings.app_name,
        environment=settings.app_env,
        auth_mode=settings.auth_mode,
        storage_backend=settings.storage_backend,
        external_ai_enabled=settings.external_ai_enabled,
        database=HealthComponent(
            status="ok" if db_ok else "error",
            detail=f"{dialect}:{db_detail}",
        ),
        supabase=HealthComponent(
            status="ok" if supa_status.reachable else ("unconfigured" if not supa_status.configured else "degraded"),
            detail=supa_status.detail,
        ),
        timestamp=datetime.now(timezone.utc),
    )
