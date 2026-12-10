"""Canonical URL guard — the ONE owner for URL policy (pure, stdlib only)."""
from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

from .errors import ErrorCode, Result

_LABEL = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")
MAX_URL_LEN = 2048
MAX_REDIRECTS = 5


@dataclass(frozen=True)
class CanonicalUrl:
    url: str
    host: str


def _err(message: str) -> Result:
    return Result.err(ErrorCode.INVALID_REQUEST, message)


def canonical_host(hostname: str) -> Result[str]:
    if not hostname or len(hostname) > 253:
        return _err("invalid hostname")
    host = hostname.rstrip(".").lower()
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None:
        if not ip.is_global:
            return _err("non-public IP host rejected")
        return Result.ok(host)
    if host == "localhost" or "_" in host:
        return _err("host not allowed")
    try:
        ascii_host = host.encode("idna").decode("ascii")
    except (UnicodeError, ValueError):
        return _err("invalid IDNA hostname")
    if not ascii_host or not all(_LABEL.match(p) for p in ascii_host.split(".")):
        return _err("invalid hostname")
    return Result.ok(ascii_host)


def canonical_https_url(raw: str) -> Result[CanonicalUrl]:
    if not isinstance(raw, str) or not raw or len(raw) > MAX_URL_LEN:
        return _err("invalid URL")
    if any(ord(c) < 0x20 for c in raw):
        return _err("control characters in URL")
    parts = urlsplit(raw)
    if parts.scheme.lower() != "https":
        return _err("https required")
    if parts.username or parts.password:
        return _err("userinfo rejected")
    if parts.port not in (None, 443):
        return _err("non-standard port rejected")
    host_r = canonical_host(parts.hostname or "")
    if not host_r.is_ok:
        return host_r
    netloc = f"[{host_r.value}]" if ":" in host_r.value else host_r.value
    url = urlunsplit(("https", netloc, parts.path or "/", parts.query, ""))
    return Result.ok(CanonicalUrl(url=url, host=host_r.value))


def canonical_origin(raw: str) -> Result[str]:
    r = canonical_https_url(raw if raw.endswith("/") else raw + "/")
    if not r.is_ok:
        return r
    parts = urlsplit(r.value.url)
    return Result.ok(f"{parts.scheme}://{parts.netloc}")


def validate_public_addresses(addresses) -> Result:
    if not addresses:
        return _err("no resolved addresses")
    for addr in addresses:
        try:
            ip = ipaddress.ip_address(str(addr))
        except ValueError:
            return _err("invalid resolved address")
        if not ip.is_global:
            return _err("non-public resolved address rejected")
    return Result.ok(True)


def validate_redirect_chain(urls) -> Result:
    if not urls or len(urls) > MAX_REDIRECTS:
        return _err("redirect chain length rejected")
    for url in urls:
        if not canonical_https_url(url).is_ok:
            return _err("redirect hop rejected")
    return Result.ok(True)
