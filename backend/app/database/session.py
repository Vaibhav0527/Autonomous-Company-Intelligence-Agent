"""SQLAlchemy database session and SQLite initialization."""

from collections.abc import Generator
from pathlib import Path

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from backend.app.core.config import get_settings
from backend.app.core.exceptions import DatabaseError


class Base(DeclarativeBase):
    """Declarative base for SQLAlchemy ORM models."""


def _ensure_sqlite_directory(database_url: str) -> None:
    """Create parent directory for file-backed SQLite databases if missing."""
    if database_url.startswith("sqlite:///") and not database_url.endswith(":memory:"):
        raw_path = database_url.removeprefix("sqlite:///")
        db_path = Path(raw_path)
        if db_path.parent and str(db_path.parent) != ".":
            db_path.parent.mkdir(parents=True, exist_ok=True)


def create_db_engine(database_url: str | None = None) -> Engine:
    """Create a SQLAlchemy engine for the configured database URL."""
    url = database_url or get_settings().DATABASE_URL
    _ensure_sqlite_directory(url)
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    return create_engine(url, connect_args=connect_args, future=True)


def init_db(database_url: str | None = None) -> Engine:
    """Initialize database tables and return the active engine."""
    try:
        from backend.app.database import models  # noqa: F401

        engine = create_db_engine(database_url)
        Base.metadata.create_all(bind=engine)
        return engine
    except Exception as exc:
        raise DatabaseError(
            f"Failed to initialize SQLite database: {exc}",
            details={"database_url": database_url or get_settings().DATABASE_URL},
        ) from exc


def check_db_health(engine: Engine) -> bool:
    """Verify database connectivity by executing a lightweight query."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


def get_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Return a configured sessionmaker bound to the given engine."""
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def get_db_session(engine: Engine) -> Generator[Session, None, None]:
    """Yield a scoped database session."""
    session_factory = get_session_factory(engine)
    session = session_factory()
    try:
        yield session
    finally:
        session.close()
