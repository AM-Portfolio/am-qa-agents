"""Postman-style "send any request" proxy, restricted to an allow-list of dev/preprod hosts.

The browser cannot call arbitrary hosts (CORS) and the QA backend must not become an open proxy
(SSRF). So:

* only hosts that appear in a *registered service's dev/preprod target* or in
  ``SPT_CUSTOM_TRY_ALLOWED_HOSTS`` (comma list, ``*.suffix`` wildcards allowed) are reachable;
* prod targets are never added automatically;
* literal IPs, userinfo (``user@host``) and non-http(s) schemes are rejected;
* redirects are NOT followed (a 3xx could point at a non-allowed host) - the 3xx is returned as is;
* request/response size and time are capped.
"""
from __future__ import annotations

import ipaddress
import os
import time
from typing import Any
from urllib.parse import urlsplit

import httpx

from specs.catalog.catalog_loader import list_registered_services
from specs.config import settings

ALLOWED_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}
MAX_REQUEST_BYTES = 2 * 1024 * 1024
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
DEFAULT_TIMEOUT_S = 30.0
MAX_TIMEOUT_S = 60.0

# Environments whose registered targets may be reached. Prod is deliberately absent.
_SAFE_ENVS = ("dev", "preprod", "dig")
_STRIP_REQUEST_HEADERS = {
    "host",
    "content-length",
    "connection",
    "keep-alive",
    "transfer-encoding",
    "te",
    "upgrade",
    "proxy-authorization",
    "proxy-connection",
    "accept-encoding",
}
_STRIP_RESPONSE_HEADERS = {
    "content-encoding",
    "content-length",
    "transfer-encoding",
    "connection",
    "keep-alive",
    "set-cookie",
}


class CustomTryError(Exception):
    """Raised for requests we refuse; ``status`` maps to the HTTP status returned to the UI."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def _host_of(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def _extra_hosts() -> list[str]:
    raw = os.environ.get("SPT_CUSTOM_TRY_ALLOWED_HOSTS") or getattr(
        settings, "spt_custom_try_allowed_hosts", ""
    )
    return [h.strip().lower() for h in str(raw or "").split(",") if h.strip()]


def allowed_hosts() -> list[str]:
    """Sorted unique host patterns that custom requests may target."""
    hosts: set[str] = set(_extra_hosts())
    public = _host_of(getattr(settings, "spt_public_base_url", "") or "")
    if public:
        hosts.add(public)
    try:
        services = list_registered_services()
    except Exception:  # noqa: BLE001 - registry problems must not break the allow-list endpoint
        services = []
    derived: set[str] = set()
    prod_hosts: set[str] = set()
    for row in services:
        targets = row.get("targets") if isinstance(row.get("targets"), dict) else {}
        for key, value in targets.items():
            k = str(key).lower()
            host = _host_of(str(value or ""))
            if not host:
                continue
            if "prod" in k and "preprod" not in k:
                prod_hosts.add(host)
            elif any(k == env or k == f"public_{env}" for env in _SAFE_ENVS):
                derived.add(host)
    # A "preprod" target that lives on the prod host (am.asrax.in/...) must not open prod, and
    # in-cluster DNS names are internal: both need an explicit SPT_CUSTOM_TRY_ALLOWED_HOSTS entry.
    derived = {h for h in derived if h not in prod_hosts and not h.endswith(".svc.cluster.local")}
    hosts |= derived
    return sorted(hosts)


def host_allowed(host: str, patterns: list[str] | None = None) -> bool:
    host = (host or "").lower().rstrip(".")
    if not host:
        return False
    for pat in patterns if patterns is not None else allowed_hosts():
        if pat.startswith("*."):
            if host.endswith(pat[1:]) and host != pat[2:]:
                return True
        elif host == pat:
            return True
    return False


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]"))
        return True
    except ValueError:
        return False


def validate_target(url: str, patterns: list[str] | None = None) -> str:
    """Return the normalised URL or raise ``CustomTryError``."""
    url = (url or "").strip()
    if not url:
        raise CustomTryError("url is required")
    try:
        parts = urlsplit(url)
        _ = parts.port  # raises ValueError on a bad port
    except ValueError as exc:
        raise CustomTryError(f"invalid url: {exc}") from exc
    if parts.scheme not in ("http", "https"):
        raise CustomTryError("only http and https urls are allowed")
    if parts.username or parts.password or "@" in (parts.netloc or ""):
        raise CustomTryError("credentials in the url are not allowed (use the Auth tab)")
    host = (parts.hostname or "").lower()
    if not host:
        raise CustomTryError("url has no host")
    allow = patterns if patterns is not None else allowed_hosts()
    if _is_ip_literal(host) and not host_allowed(host, allow):
        raise CustomTryError("ip addresses are not allowed; use a registered hostname", 403)
    if not host_allowed(host, allow):
        raise CustomTryError(
            f"host '{host}' is not in the dev/preprod allow-list. "
            "Ask an admin to add it to SPT_CUSTOM_TRY_ALLOWED_HOSTS.",
            403,
        )
    return url


async def send_custom_request(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    body: str | None = None,
    timeout_s: float | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Send one request to an allow-listed host and return an envelope the UI can render."""
    method = (method or "GET").upper()
    if method not in ALLOWED_METHODS:
        raise CustomTryError(f"method {method} is not supported")
    target = validate_target(url)

    payload = (body or "").encode("utf-8")
    if len(payload) > MAX_REQUEST_BYTES:
        raise CustomTryError("request body is larger than 2 MB", 413)

    fwd: dict[str, str] = {}
    for k, v in (headers or {}).items():
        name = str(k).strip()
        if not name or name.lower() in _STRIP_REQUEST_HEADERS:
            continue
        fwd[name] = str(v)
    fwd["Accept-Encoding"] = "identity"
    if not any(k.lower() == "accept" for k in fwd):
        fwd["Accept"] = "*/*"

    timeout = httpx.Timeout(
        min(max(float(timeout_s or DEFAULT_TIMEOUT_S), 1.0), MAX_TIMEOUT_S), connect=10.0
    )
    started = time.perf_counter()
    try:
        async with httpx.AsyncClient(
            timeout=timeout, follow_redirects=False, transport=transport
        ) as client:
            async with client.stream(
                method, target, headers=fwd, content=payload or None
            ) as resp:
                chunks: list[bytes] = []
                size = 0
                truncated = False
                async for chunk in resp.aiter_bytes():
                    size += len(chunk)
                    if size > MAX_RESPONSE_BYTES:
                        keep = MAX_RESPONSE_BYTES - (size - len(chunk))
                        if keep > 0:
                            chunks.append(chunk[:keep])
                        truncated = True
                        break
                    chunks.append(chunk)
                raw = b"".join(chunks)
                status = resp.status_code
                resp_headers = {
                    k: v
                    for k, v in resp.headers.items()
                    if k.lower() not in _STRIP_RESPONSE_HEADERS
                }
    except httpx.TimeoutException as exc:
        raise CustomTryError(f"upstream timed out ({type(exc).__name__})", 504) from exc
    except httpx.HTTPError as exc:
        raise CustomTryError(f"upstream unreachable: {exc or type(exc).__name__}", 502) from exc

    return {
        "ok": True,
        "status_code": status,
        "duration_ms": int((time.perf_counter() - started) * 1000),
        "size_bytes": len(raw),
        "truncated": truncated,
        "headers": resp_headers,
        "body": raw.decode("utf-8", errors="replace"),
        "upstream_url": target,
    }
