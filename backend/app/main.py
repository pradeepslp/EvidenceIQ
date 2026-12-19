"""FastAPI application entry point for EvidenceIQ modular monolith."""

from contextlib import asynccontextmanager
import logging
import time
import uuid
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import (
    auth,
    cases,
    chat,
    documents,
    health,
    intelligence,
    ops,
    organizations,
    reports,
    workspace,
)
from app.core.config import get_settings
from app.core.logging_config import configure_structured_logging, metrics
from app.db.session import init_db
from app.workers.job_worker import get_job_runner

logger = logging.getLogger("evidenceiq")


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_structured_logging(settings.log_level)
    if settings.is_sqlite:
        # In Postgres/Supabase environments apply supabase/migrations/0001_initial_schema.sql
        init_db()
    else:
        logger.info("PostgreSQL mode detected; ensuring schema tables exist.")
        init_db()
    if settings.job_worker_enabled:
        get_job_runner().start()
    logger.info("EvidenceIQ API started (env=%s, auth_mode=%s)", settings.app_env, settings.auth_mode)
    yield
    if settings.job_worker_enabled:
        get_job_runner().stop()
    logger.info("EvidenceIQ API shutting down.")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="EvidenceIQ API",
        version="0.5.0-pilot",
        description="Organizational forensic evidence intelligence platform API.",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        expose_headers=["X-Request-ID", "X-Evidence-SHA256", "Content-Disposition"],
    )

    @app.middleware("http")
    async def security_and_logging_middleware(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        t0 = time.monotonic()
        try:
            response = await call_next(request)
        except Exception:
            latency_ms = int((time.monotonic() - t0) * 1000)
            metrics.record_request(500)
            logger.exception(
                "request_failed",
                extra={
                    "request_id": request_id,
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": 500,
                    "latency_ms": latency_ms,
                },
            )
            raise

        latency_ms = int((time.monotonic() - t0) * 1000)
        metrics.record_request(response.status_code)

        # Security headers (hardened for pilot API responses)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Cache-Control"] = "no-store"
        if not request.url.path.startswith(("/docs", "/redoc", "/openapi.json")):
            response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"

        # Never log query strings, headers, tokens, or request bodies
        logger.info(
            "request_completed",
            extra={
                "request_id": request_id,
                "method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "latency_ms": latency_ms,
            },
        )
        return response

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(_request: Request, exc: Exception):
        logger.exception("Unhandled server exception: %s", type(exc).__name__)
        return JSONResponse(
            status_code=500,
            content={"detail": "An internal server error occurred."},
        )

    # Root-level and versioned health checks
    app.include_router(health.router)
    app.include_router(health.router, prefix=settings.api_prefix)
    app.include_router(auth.router, prefix=settings.api_prefix)
    app.include_router(organizations.router, prefix=settings.api_prefix)
    app.include_router(cases.router, prefix=settings.api_prefix)
    app.include_router(documents.router, prefix=settings.api_prefix)
    app.include_router(intelligence.router, prefix=settings.api_prefix)
    app.include_router(chat.router, prefix=settings.api_prefix)
    app.include_router(workspace.router, prefix=settings.api_prefix)
    app.include_router(reports.router, prefix=settings.api_prefix)
    app.include_router(ops.router, prefix=settings.api_prefix)

    return app


app = create_app()
