"""Tests for SQLite initialization and FastAPI /api/health endpoint."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.api.app import create_app
from backend.app.core.config import clear_settings_cache
from backend.app.database.session import check_db_health, init_db


def test_sqlite_init_and_health_check(tmp_path: Path) -> None:
    """SQLite database should initialize tables and pass health check."""
    db_file = tmp_path / "nested" / "test_leadscope.db"
    engine = init_db(f"sqlite:///{db_file.as_posix()}")
    try:
        assert db_file.exists()
        assert check_db_health(engine) is True
    finally:
        engine.dispose()


def test_api_health_endpoint(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """GET /api/health should return ok status and database connectivity without secrets."""
    db_file = tmp_path / "api_health.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("GROQ_API_KEY", "")
    clear_settings_cache()

    app = create_app()
    with TestClient(app) as client:
        response = client.get("/api/health")

    clear_settings_cache()
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["database"] == "connected"
    assert payload["llm_configured"] is False
    assert "GEMINI_API_KEY" not in payload
