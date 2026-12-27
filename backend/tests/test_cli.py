"""Tests for the root CLI entry point."""

from pathlib import Path

import pytest

from backend.app.cli import main
from backend.app.core.config import clear_settings_cache


def test_cli_help_exits_zero(capsys: pytest.CaptureFixture[str]) -> None:
    """--help should print usage and exit with code 0."""
    with pytest.raises(SystemExit) as exc_info:
        main(["--help"])
    assert exc_info.value.code == 0
    captured = capsys.readouterr()
    assert "--domains" in captured.out


def test_cli_domains_reports_missing_credentials_without_api_key(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """--domains without API keys should fail cleanly without fabricating output.json."""
    db_file = tmp_path / "cli_test.db"
    out_file = tmp_path / "output.json"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("GROQ_API_KEY", "")
    clear_settings_cache()

    exit_code = main(
        ["--domains", "postman.com", "supabase.com", "vapi.ai", "--output", str(out_file)]
    )
    clear_settings_cache()

    assert exit_code == 1
    assert not out_file.exists()
    captured = capsys.readouterr()
    assert "MISSING_API_CREDENTIALS" in captured.out
    assert "postman.com" in captured.out
    assert "supabase.com" in captured.out
    assert "vapi.ai" in captured.out


def test_cli_rejects_invalid_domain() -> None:
    """Invalid domain input should fail with exit code 2."""
    exit_code = main(["--domains", "not_a_valid_domain"])
    assert exit_code == 2
