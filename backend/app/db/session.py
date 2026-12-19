"""Database engine, session management, and connectivity verification."""

from pathlib import Path
from typing import Generator, Tuple

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.db.base import Base


def _build_engine(database_url: str) -> Engine:
    connect_args = {}
    engine_kwargs = {"pool_pre_ping": True, "future": True}

    if database_url.startswith("sqlite"):
        # Ensure parent directory exists for file-backed SQLite
        if ":///" in database_url and ":memory:" not in database_url:
            db_path_str = database_url.split(":///", 1)[1]
            db_path = Path(db_path_str)
            db_path.parent.mkdir(parents=True, exist_ok=True)
        connect_args = {"check_same_thread": False, "timeout": 30}
        if ":memory:" not in database_url:
            engine_kwargs.update({"pool_size": 20, "max_overflow": 30, "pool_timeout": 30})
    else:
        engine_kwargs.update({"pool_size": 20, "max_overflow": 30, "pool_timeout": 30})

    engine = create_engine(database_url, connect_args=connect_args, **engine_kwargs)

    if database_url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _set_sqlite_pragmas(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON;")
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA busy_timeout=5000;")
            cursor.close()

    return engine


settings = get_settings()
engine = _build_engine(settings.database_url)
SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)


def _ensure_additive_columns(target_engine: Engine) -> None:
    """Safely apply additive user security columns to pre-existing SQLite/Postgres DBs."""
    with target_engine.begin() as conn:
        dialect = target_engine.dialect.name
        if dialect == "sqlite":
            cols = {row[1] for row in conn.execute(text("PRAGMA table_info(users)")).fetchall()}
            if "must_change_password" not in cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN must_change_password BOOLEAN NOT NULL DEFAULT 0"))
            if "password_changed_at" not in cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN password_changed_at DATETIME"))
            if "token_version" not in cols:
                conn.execute(text("ALTER TABLE users ADD COLUMN token_version INTEGER NOT NULL DEFAULT 1"))
        elif dialect == "postgresql":
            conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS must_change_password BOOLEAN NOT NULL DEFAULT FALSE"))
            conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS password_changed_at TIMESTAMPTZ"))
            conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS token_version INTEGER NOT NULL DEFAULT 1"))


def init_db(target_engine: Engine = engine) -> None:
    """Create tables if they do not exist and apply safe additive column upgrades."""
    # Import models so metadata is populated before create_all
    from app.models import entities  # noqa: F401

    Base.metadata.create_all(bind=target_engine)
    _ensure_additive_columns(target_engine)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a scoped SQLAlchemy session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def check_database_health(target_engine: Engine = engine) -> Tuple[bool, str, str]:
    """Return (ok, dialect, message) for health-check diagnostics."""
    try:
        with target_engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True, target_engine.dialect.name, "connected"
    except Exception as exc:
        return False, target_engine.dialect.name, f"error: {type(exc).__name__}"
