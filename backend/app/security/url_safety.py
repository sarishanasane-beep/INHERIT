"""SSRF-safe validation for public GitHub repository URLs and DNS resolution checks."""

from __future__ import annotations

import ipaddress
import re
import socket
from collections.abc import Callable
from urllib.parse import urlparse

from backend.app.core.errors import ValidationDomainError

_GITHUB_REPO_PATH_RE = re.compile(r"^/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$")
_ALLOWED_GITHUB_API_HOSTS = {"api.github.com"}


def is_public_ip(raw_ip: str) -> bool:
    """Return True only if raw_ip is a globally routable public IPv4 or IPv6 address."""
    try:
        addr = ipaddress.ip_address(raw_ip.split("%")[0])
    except ValueError:
        return False

    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped

    return not (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
    )


def assert_public_dns_resolution(
    hostname: str,
    resolver: Callable[..., list] = socket.getaddrinfo,
) -> list[str]:
    """Verify every DNS-resolved IP for hostname is public (prevents DNS rebinding SSRF)."""
    try:
        records = resolver(hostname, 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ValidationDomainError(
            f"Unable to resolve public host '{hostname}'."
        ) from exc

    resolved_ips: list[str] = []
    for entry in records:
        sockaddr = entry[4]
        ip_str = str(sockaddr[0])
        if not is_public_ip(ip_str):
            raise ValidationDomainError(
                f"Rejected non-public resolved IP '{ip_str}' for host '{hostname}'."
            )
        resolved_ips.append(ip_str)

    if not resolved_ips:
        raise ValidationDomainError(f"Host '{hostname}' did not resolve to any public IP.")
    return resolved_ips


def validate_public_github_url(raw_url: str) -> str:
    """Validate and normalize a public GitHub repository URL to prevent SSRF."""
    if not raw_url or not raw_url.strip():
        raise ValidationDomainError("Repository URL cannot be empty.")

    parsed = urlparse(raw_url.strip())
    if parsed.scheme.lower() != "https":
        raise ValidationDomainError("Only HTTPS GitHub repository URLs are permitted.")

    if parsed.username or parsed.password:
        raise ValidationDomainError("Repository URL must not embed credentials.")

    if parsed.port not in (None, 443):
        raise ValidationDomainError("Unexpected port in repository URL.")

    if parsed.query or parsed.fragment:
        raise ValidationDomainError("Repository URL must not include query parameters or fragments.")

    host = (parsed.hostname or "").lower()
    if host != "github.com":
        raise ValidationDomainError("Only github.com repository URLs are permitted.")

    try:
        ipaddress.ip_address(host)
        raise ValidationDomainError("IP literal repository hosts are forbidden.")
    except ValueError:
        pass

    match = _GITHUB_REPO_PATH_RE.match(parsed.path)
    if not match:
        raise ValidationDomainError(
            "URL must match https://github.com/<owner>/<repository>."
        )

    owner, repo = match.group(1), match.group(2)
    if owner in {".", ".."} or repo in {".", ".."}:
        raise ValidationDomainError("Invalid repository owner or name.")

    return f"https://github.com/{owner}/{repo}"


def validate_github_api_url(raw_url: str, *, allowed_hosts: set[str] | None = None) -> str:
    """Validate an outbound or redirect GitHub API URL strictly against HTTPS & allowlisted hosts."""
    if not raw_url or not raw_url.strip():
        raise ValidationDomainError("GitHub API URL cannot be empty.")
    parsed = urlparse(raw_url.strip())
    if parsed.scheme.lower() != "https":
        raise ValidationDomainError("Only HTTPS GitHub API URLs are permitted.")
    if parsed.username or parsed.password:
        raise ValidationDomainError("GitHub API URL must not embed credentials.")
    if parsed.port not in (None, 443):
        raise ValidationDomainError("Unexpected port in GitHub API URL.")
    host = (parsed.hostname or "").lower()
    hosts = allowed_hosts if allowed_hosts is not None else _ALLOWED_GITHUB_API_HOSTS
    if host not in hosts:
        raise ValidationDomainError(f"Unsupported GitHub API host '{host}'.")
    return raw_url.strip()
