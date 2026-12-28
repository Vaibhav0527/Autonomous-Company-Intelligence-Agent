"""SQLAlchemy database session, WAL concurrency, and safe schema migration."""

from collections.abc import Generator
from pathlib import Path

from sqlalchemy import Engine, create_engine, event, text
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
    """Create a SQLAlchemy engine with reliable SQLite concurrency pragmas."""
    url = database_url or get_settings().DATABASE_URL
    _ensure_sqlite_directory(url)
    connect_args = (
        {"check_same_thread": False, "timeout": 30} if url.startswith("sqlite") else {}
    )
    engine = create_engine(url, connect_args=connect_args, future=True)

    if url.startswith("sqlite"):
        is_memory = url.endswith(":memory:")

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=5000")
            if not is_memory:
                cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

    return engine


def _migrate_sqlite_schema(engine: Engine) -> None:
    """Safely add new columns to existing SQLite tables without deleting data."""
    expected_columns: dict[str, dict[str, str]] = {
        "research_jobs": {
            "total_domains": "INTEGER NOT NULL DEFAULT 0",
            "completed_domains": "INTEGER NOT NULL DEFAULT 0",
            "current_attempt": "INTEGER NOT NULL DEFAULT 1",
            "retry_count": "INTEGER NOT NULL DEFAULT 0",
            "max_pages_per_domain": "INTEGER NOT NULL DEFAULT 10",
            "enable_external_search": "BOOLEAN NOT NULL DEFAULT 1",
            "token_usage_json": "TEXT",
            "started_at": "DATETIME",
            "completed_at": "DATETIME",
        },
        "company_results": {
            "attempt_number": "INTEGER NOT NULL DEFAULT 1",
            "company_name": "VARCHAR(255)",
            "company_overview": "TEXT",
            "target_audience_icp": "TEXT",
            "confidence_score": "FLOAT NOT NULL DEFAULT 0.0",
            "confidence_breakdown_json": "TEXT",
            "extraction_status": "VARCHAR(32) NOT NULL DEFAULT 'unavailable'",
            "pages_discovered": "INTEGER NOT NULL DEFAULT 0",
            "pages_crawled": "INTEGER NOT NULL DEFAULT 0",
            "pages_visited": "INTEGER NOT NULL DEFAULT 0",
            "duration_ms": "INTEGER NOT NULL DEFAULT 0",
            "crawled_pages_meta_json": "TEXT",
            "execution_trace_json": "TEXT",
            "token_usage_json": "TEXT",
            "warnings_json": "TEXT",
            "started_at": "DATETIME",
            "updated_at": "DATETIME",
            "completed_at": "DATETIME",
        },
        "agent_events": {
            "attempt_number": "INTEGER NOT NULL DEFAULT 1",
        },
    }
    with engine.begin() as conn:
        for table_name, columns in expected_columns.items():
            rows = conn.execute(text(f"PRAGMA table_info({table_name})")).fetchall()
            existing = {row[1] for row in rows}
            for col_name, col_def in columns.items():
                if col_name not in existing:
                    conn.execute(
                        text(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_def}")
                    )


def init_db(database_url: str | None = None) -> Engine:
    """Initialize database tables, apply safe migrations, and return the engine."""
    try:
        from backend.app.database import models  # noqa: F401

        engine = create_db_engine(database_url)
        Base.metadata.create_all(bind=engine)
        if str(engine.url).startswith("sqlite"):
            _migrate_sqlite_schema(engine)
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
