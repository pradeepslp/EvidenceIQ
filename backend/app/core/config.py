"""Application configuration loaded from environment variables."""

from functools import lru_cache
from typing import List

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed, validated configuration for the EvidenceIQ modular monolith."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Runtime
    app_env: str = Field(default="development")
    app_name: str = Field(default="EvidenceIQ")
    api_prefix: str = Field(default="/api/v1")
    cors_origins: str = Field(default="http://localhost:3000,http://127.0.0.1:3000")
    log_level: str = Field(default="INFO")

    # Security & Auth
    jwt_secret_key: str = Field(default="dev-only-insecure-secret-change-in-production-32chars")
    jwt_algorithm: str = Field(default="HS256")
    access_token_expire_minutes: int = Field(default=480, ge=5, le=10080)
    auth_mode: str = Field(default="hybrid")  # local | supabase | hybrid

    # Supabase
    supabase_url: str = Field(default="")
    supabase_anon_key: str = Field(default="")
    supabase_service_role_key: str = Field(default="")
    supabase_jwt_secret: str = Field(default="")
    supabase_storage_bucket: str = Field(default="evidence-immutable")

    # Database
    database_url: str = Field(default="sqlite:///./data/evidenceiq.db")

    # Storage
    storage_backend: str = Field(default="local")  # local | supabase
    local_storage_root: str = Field(default="./data/storage")
    max_upload_size_mb: int = Field(default=50, ge=1, le=500)

    # AI / Data-processing governance
    external_ai_enabled: bool = Field(default=False)
    gemini_api_key: str = Field(default="")
    gemini_model: str = Field(default="gemini-3.5-flash-lite")
    gemini_embedding_model: str = Field(default="text-embedding-004")
    ai_dpa_reference: str = Field(default="")

    # NLP & Jobs
    spacy_model: str = Field(default="en_core_web_sm")
    job_worker_enabled: bool = Field(default=True)
    job_poll_interval_seconds: float = Field(default=1.5, ge=0.2, le=30.0)
    job_max_attempts: int = Field(default=3, ge=1, le=10)

    @property
    def cors_origin_list(self) -> List[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def is_supabase_configured(self) -> bool:
        return bool(self.supabase_url and (self.supabase_anon_key or self.supabase_service_role_key))

    @property
    def is_postgres(self) -> bool:
        return self.database_url.startswith("postgresql")

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def max_upload_size_bytes(self) -> int:
        return self.max_upload_size_mb * 1024 * 1024


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
