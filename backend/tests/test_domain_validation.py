"""Tests for domain normalization and validation."""

import pytest

from backend.app.core.exceptions import DomainValidationError
from backend.app.utils.domain import (
    normalize_and_deduplicate_domains,
    normalize_domain,
    validate_domain,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("postman.com", "postman.com"),
        ("https://www.Postman.com/pricing/", "postman.com"),
        ("http://supabase.com/docs", "supabase.com"),
        ("  vapi.ai.  ", "vapi.ai"),
        ("docs.vapi.ai:443/quickstart", "docs.vapi.ai"),
    ],
)
def test_validate_domain_normalizes_valid_inputs(raw: str, expected: str) -> None:
    """Valid domains and URLs should normalize cleanly."""
    assert validate_domain(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        "localhost",
        "127.0.0.1",
        "invalid_domain.com",
        "has space.com",
        "-leading-hyphen.com",
        "example.123",
        "https://[bad",
        "https://example.com:99999",
        "ftp://example.com",
        "https://user:password@example.com",
    ],
)
def test_validate_domain_rejects_invalid_inputs(raw: str) -> None:
    """Invalid domains, IPs, and malformed hosts must raise DomainValidationError."""
    with pytest.raises(DomainValidationError):
        validate_domain(raw)


def test_normalize_domain_handles_non_string() -> None:
    """Non-string inputs should raise DomainValidationError."""
    with pytest.raises(DomainValidationError):
        normalize_domain(123)  # type: ignore[arg-type]


def test_normalize_and_deduplicate_preserves_order() -> None:
    """Duplicate domains across variants should collapse while preserving order."""
    result = normalize_and_deduplicate_domains(
        [
            "https://www.postman.com",
            "supabase.com",
            "postman.com/api-platform",
            "vapi.ai",
        ]
    )
    assert result == ["postman.com", "supabase.com", "vapi.ai"]
