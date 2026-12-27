"""Domain normalization and validation utilities."""

import ipaddress
import re
from collections.abc import Sequence
from urllib.parse import urlparse

from backend.app.core.exceptions import DomainValidationError

_DOMAIN_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_TLD_RE = re.compile(r"^[a-z]{2,63}$")


def normalize_domain(raw_domain: str) -> str:
    """Normalize a raw domain or URL string into a lowercase canonical hostname.

    Examples:
        "https://www.Postman.com/pricing/" -> "postman.com"
        "  supabase.com.  " -> "supabase.com"
    """
    if not isinstance(raw_domain, str):
        raise DomainValidationError(
            "Domain must be a string.",
            details={"raw_domain": repr(raw_domain)},
        )

    candidate = raw_domain.strip().lower()
    if not candidate:
        raise DomainValidationError("Domain cannot be empty.")

    if " " in candidate or "\t" in candidate or "\n" in candidate:
        raise DomainValidationError(
            f"Domain contains whitespace: '{raw_domain}'",
            details={"raw_domain": raw_domain},
        )

    try:
        parsed = urlparse(candidate if "://" in candidate else f"https://{candidate}")
        host = parsed.hostname or ""
        # Accessing port also validates its format and range.
        port = parsed.port
    except ValueError as exc:
        raise DomainValidationError("Malformed domain or URL.") from exc
    if parsed.scheme not in {"http", "https"} or parsed.username is not None or port == 0:
        raise DomainValidationError("Expected a domain or HTTP(S) URL without credentials.")

    host = host.rstrip(".")
    if host.startswith("www."):
        host = host[4:]

    return host


def validate_domain(raw_domain: str) -> str:
    """Normalize and strictly validate a domain name.

    Rejects empty strings, IP addresses, localhost, invalid labels, and missing TLDs.
    """
    domain = normalize_domain(raw_domain)

    if not domain or len(domain) > 253:
        raise DomainValidationError(
            f"Invalid domain length: '{raw_domain}'",
            details={"raw_domain": raw_domain, "normalized": domain},
        )

    # Reject IPv4/IPv6 addresses
    try:
        ipaddress.ip_address(domain)
    except ValueError:
        pass
    else:
        raise DomainValidationError(
            f"IP addresses are not supported as company domains: '{raw_domain}'",
            details={"raw_domain": raw_domain, "normalized": domain},
        )

    labels = domain.split(".")
    if len(labels) < 2:
        raise DomainValidationError(
            f"Domain must include a valid top-level domain: '{raw_domain}'",
            details={"raw_domain": raw_domain, "normalized": domain},
        )

    for label in labels:
        if not _DOMAIN_LABEL_RE.match(label):
            raise DomainValidationError(
                f"Invalid domain label '{label}' in '{raw_domain}'",
                details={"raw_domain": raw_domain, "normalized": domain, "label": label},
            )

    if not _TLD_RE.match(labels[-1]):
        raise DomainValidationError(
            f"Invalid top-level domain '{labels[-1]}' in '{raw_domain}'",
            details={"raw_domain": raw_domain, "normalized": domain},
        )

    return domain


def normalize_and_deduplicate_domains(raw_domains: Sequence[str]) -> list[str]:
    """Validate, normalize, and deduplicate domains while preserving input order."""
    seen: set[str] = set()
    normalized: list[str] = []
    for raw in raw_domains:
        domain = validate_domain(raw)
        if domain not in seen:
            seen.add(domain)
            normalized.append(domain)
    return normalized
