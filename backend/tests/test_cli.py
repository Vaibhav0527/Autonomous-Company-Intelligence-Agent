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


def test_cli_domains_reports_phase_1_not_implemented(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """--domains should validate inputs and clearly report Phase 1 non-implementation."""
    db_file = tmp_path / "cli_test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    clear_settings_cache()

    exit_code = main(["--domains", "postman.com", "supabase.com", "vapi.ai"])
    clear_settings_cache()

    assert exit_code == 1
    captured = capsys.readouterr()
    assert "not_implemented" in captured.out
    assert "postman.com" in captured.out
    assert "supabase.com" in captured.out
    assert "vapi.ai" in captured.out


def test_cli_rejects_invalid_domain() -> None:
    """Invalid domain input should fail with exit code 2."""
    exit_code = main(["--domains", "not_a_valid_domain"])
    assert exit_code == 2
