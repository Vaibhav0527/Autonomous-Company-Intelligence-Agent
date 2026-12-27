"""Crawler resilience helpers: bot-blocker detection, retryability, and backoff."""

import re

_BOT_BLOCKER_PATTERNS = (
    re.compile(r"cf-browser-verification", re.IGNORECASE),
    re.compile(r"attention required!\s*\|\s*cloudflare", re.IGNORECASE),
    re.compile(r"just a moment\.\.\.", re.IGNORECASE),
    re.compile(r"verify you are human", re.IGNORECASE),
    re.compile(r"checking your browser before accessing", re.IGNORECASE),
    re.compile(r"access denied", re.IGNORECASE),
    re.compile(r"g-recaptcha|hcaptcha|cf-turnstile", re.IGNORECASE),
)

_RETRYABLE_STATUS_CODES = frozenset({408, 429, 500, 502, 503, 504})


def detect_bot_blocker(status_code: int | None, html: str | None) -> str | None:
    """Detect common anti-bot / challenge gates without false-positiving on normal pages."""
    if not html:
        if status_code in (403, 429):
            return f"Blocked with HTTP {status_code}"
        return None

    # Only inspect challenge markers when HTTP status indicates blocking or content is short.
    is_blocked_status = status_code in (403, 429, 503)
    is_short_interstitial = len(html) < 25000
    if not (is_blocked_status or is_short_interstitial):
        return None

    for pattern in _BOT_BLOCKER_PATTERNS:
        if pattern.search(html):
            return f"Bot blocker or challenge detected ({pattern.pattern})"

    if status_code in (403, 429):
        return f"Blocked with HTTP {status_code}"

    return None


def is_retryable_status(status_code: int | None) -> bool:
    """Return True if a failed fetch with this HTTP status should be retried."""
    if status_code is None:
        return True
    return status_code in _RETRYABLE_STATUS_CODES


def compute_backoff_seconds(attempt: int, base: float = 0.75, cap: float = 6.0) -> float:
    """Compute bounded exponential backoff delay in seconds (0-indexed attempt)."""
    delay = base * (2**attempt)
    return min(delay, cap)


def parse_retry_after(headers: dict[str, str] | None, cap: float = 10.0) -> float | None:
    """Parse numeric Retry-After header seconds, bounded by cap."""
    if not headers:
        return None
    for key, value in headers.items():
        if key.lower() == "retry-after":
            try:
                seconds = float(value.strip())
                return max(0.0, min(seconds, cap))
            except ValueError:
                return None
    return None
