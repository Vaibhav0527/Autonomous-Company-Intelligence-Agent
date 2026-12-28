"""SSRF and network destination safety checks for URLs and HTTP redirects."""

import ipaddress
import socket
from urllib.parse import urljoin, urlparse

import httpx

_UNSAFE_HOSTNAMES = frozenset({"localhost", "localhost.localdomain", "ip6-localhost"})
_UNSAFE_SUFFIXES = (".local", ".internal", ".localhost", ".arpa")
_REDIRECT_STATUS_CODES = frozenset({301, 302, 303, 307, 308})


def _is_public_ip(ip_str: str) -> bool:
    """Return True only if ip_str is a globally routable public IP address."""
    try:
        ip_obj = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    return (
        ip_obj.is_global
        and not ip_obj.is_private
        and not ip_obj.is_loopback
        and not ip_obj.is_link_local
        and not ip_obj.is_reserved
        and not ip_obj.is_multicast
        and not ip_obj.is_unspecified
    )


def is_safe_url(url: str, *, allow_localhost: bool = False) -> tuple[bool, str | None]:
    """Validate that a URL targets a safe, public HTTP/HTTPS destination.

    Blocks non-HTTP(S) schemes, localhost, internal suffixes, and private/loopback/
    link-local/reserved IP addresses (including via DNS resolution).
    """
    parsed = urlparse(url)
    if parsed.scheme.lower() not in ("http", "https"):
        return False, f"Unsafe URL scheme: {parsed.scheme or 'missing'}"

    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        return False, "Missing hostname"

    if allow_localhost and host in ("127.0.0.1", "localhost", "::1"):
        return True, None

    if host in _UNSAFE_HOSTNAMES or any(host.endswith(suffix) for suffix in _UNSAFE_SUFFIXES):
        return False, f"Blocked local/internal hostname: {host}"

    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        if not _is_public_ip(host):
            return False, f"Blocked non-public IP address: {host}"
        return True, None

    try:
        addr_infos = socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)
    except socket.gaierror:
        return True, None

    for info in addr_infos:
        resolved_ip = info[4][0]
        if not _is_public_ip(resolved_ip):
            return False, f"Blocked DNS resolution to non-public IP {resolved_ip} for {host}"

    return True, None


async def safe_http_get(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: float = 5.0,
    max_redirects: int = 5,
    allow_localhost: bool = False,
) -> httpx.Response:
    """Perform an HTTP GET that validates every redirect destination before requesting it."""
    current_url = url
    async with httpx.AsyncClient(
        timeout=timeout,
        follow_redirects=False,
        trust_env=not allow_localhost,
    ) as client:
        for _ in range(max_redirects + 1):
            safe, reason = is_safe_url(current_url, allow_localhost=allow_localhost)
            if not safe:
                raise ValueError(reason or f"Unsafe URL blocked: {current_url}")

            response = await client.get(current_url, headers=headers)
            if response.status_code not in _REDIRECT_STATUS_CODES:
                return response

            location = response.headers.get("location")
            if not location:
                return response

            next_url = urljoin(current_url, location)
            next_safe, next_reason = is_safe_url(next_url, allow_localhost=allow_localhost)
            if not next_safe:
                raise ValueError(next_reason or f"Unsafe redirect destination blocked: {next_url}")
            current_url = next_url

    raise ValueError(f"Exceeded maximum redirect limit ({max_redirects}) for {url}")
