from __future__ import annotations

import json
import logging
import os
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import yaml

from specs.config import settings
from specs.catalog.openapi_import import (
    default_openapi_path,
    fetch_openapi_sync,
    openapi_to_apis,
    openapi_url,
)

logger = logging.getLogger(__name__)

# specs/catalog/*.py → specs/resources/catalog (YAML playbooks + baked apis)
_CATALOG_ROOT = Path(__file__).resolve().parents[1] / "resources" / "catalog"
_SERVICES_FILE = _CATALOG_ROOT / "services.yaml"


def _external_roots() -> list[Path]:
    """One or more catalog roots (os.pathsep / ';' / ',' separated)."""
    raw = (
        os.environ.get("SPT_CATALOG_EXTERNAL")
        or settings.catalog_external_dir
        or "/catalog-external"
    )
    parts: list[str] = []
    for chunk in str(raw).replace(",", os.pathsep).replace(";", os.pathsep).split(os.pathsep):
        c = chunk.strip()
        if c:
            parts.append(c)
    return [Path(p) for p in parts] or [Path("/catalog-external")]


def _external_root() -> Path:
    """Primary catalog-external root (first configured path)."""
    roots = _external_roots()
    return roots[0]


def _running_in_cluster() -> bool:
    return bool(os.environ.get("KUBERNETES_SERVICE_HOST"))


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return data if isinstance(data, dict) else {}


def _iso_mtime(path: Path) -> str | None:
    try:
        ts = path.stat().st_mtime
        return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
    except OSError:
        return None


def _git_line(repo: Path, *args: str) -> str | None:
    try:
        out = subprocess.check_output(
            ["git", "-C", str(repo), *args],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=8,
        )
        line = (out or "").strip().splitlines()
        return line[0].strip() if line else None
    except Exception:
        return None


def _git_provenance(path: Path) -> dict[str, Any]:
    """Best-effort created/updated from git history for the registration file."""
    if not path.is_file():
        return {}
    repo = None
    cur = path.resolve().parent
    for _ in range(8):
        if (cur / ".git").exists():
            repo = cur
            break
        if cur.parent == cur:
            break
        cur = cur.parent
    if not repo:
        return {}
    try:
        rel = str(path.resolve().relative_to(repo))
    except ValueError:
        rel = str(path)
    last = _git_line(
        repo,
        "log",
        "-1",
        "--format=%an <%ae>|%cI|%h|%s",
        "--",
        rel,
    )
    first = _git_line(
        repo,
        "log",
        "--diff-filter=A",
        "--follow",
        "--format=%an <%ae>|%cI|%h|%s",
        "--",
        rel,
    )
    # Fallback: oldest commit touching the file
    if not first:
        first = _git_line(
            repo,
            "log",
            "--reverse",
            "--format=%an <%ae>|%cI|%h|%s",
            "--",
            rel,
        )

    def _parse(row: str | None) -> dict[str, str]:
        if not row or "|" not in row:
            return {}
        parts = row.split("|", 3)
        return {
            "author": parts[0] if len(parts) > 0 else "",
            "date": parts[1] if len(parts) > 1 else "",
            "commit": parts[2] if len(parts) > 2 else "",
            "subject": parts[3] if len(parts) > 3 else "",
        }

    last_p = _parse(last)
    first_p = _parse(first)
    out: dict[str, Any] = {"repo_root": str(repo), "git_path": rel}
    if first_p:
        out["git_created_by"] = first_p.get("author")
        out["git_created_at"] = first_p.get("date")
        out["git_created_commit"] = first_p.get("commit")
        out["git_created_subject"] = first_p.get("subject")
    if last_p:
        out["git_updated_by"] = last_p.get("author")
        out["git_updated_at"] = last_p.get("date")
        out["git_updated_commit"] = last_p.get("commit")
        out["git_updated_subject"] = last_p.get("subject")
    return out


def registration_file_for(service: str) -> Path | None:
    root = _external_root()
    candidates = [
        root / service / "spt.yaml",
        root / f"{service}.yaml",
        root / f"{service}.spt.yaml",
    ]
    for path in candidates:
        if path.is_file():
            return path
    for path in list_registration_files():
        data = _read_yaml(path)
        sid = str(data.get("service") or "")
        if not sid and path.name == "spt.yaml":
            sid = path.parent.name
        if sid == service:
            return path
    return None


def build_registration_trace(service: str, reg: dict[str, Any] | None = None) -> dict[str, Any]:
    """Owners, source, git/file dates, traces — for Specs UI tractability."""
    reg = reg if reg is not None else (load_registration(service) or {})
    path = registration_file_for(service)
    meta = reg.get("metadata") if isinstance(reg.get("metadata"), dict) else {}
    source = reg.get("source") if isinstance(reg.get("source"), dict) else {}
    if not source and isinstance(meta.get("source"), dict):
        source = meta["source"]
    traces = reg.get("traces")
    if traces is None:
        traces = meta.get("traces")
    if isinstance(traces, dict):
        traces = [{"name": k, "ref": v} for k, v in traces.items()]
    if not isinstance(traces, list):
        traces = []

    owners = reg.get("owners") or meta.get("owners") or []
    if isinstance(owners, str):
        owners = [owners]

    git = _git_provenance(path) if path else {}
    file_mtime = _iso_mtime(path) if path else None

    created_by = (
        reg.get("createdBy")
        or meta.get("createdBy")
        or git.get("git_created_by")
        or (owners[0] if owners else None)
    )
    updated_by = (
        reg.get("updatedBy")
        or meta.get("updatedBy")
        or git.get("git_updated_by")
        or created_by
    )
    created_at = (
        reg.get("createdAt")
        or meta.get("createdAt")
        or git.get("git_created_at")
    )
    updated_at = (
        reg.get("updatedAt")
        or meta.get("updatedAt")
        or git.get("git_updated_at")
        or file_mtime
    )

    repo = source.get("repo") or None
    rel_path = source.get("path")
    if not rel_path and path:
        rel_path = git.get("git_path") or str(path)

    default_traces = [
        {"name": "configmap", "ref": f"spt-catalog-{service}"},
        {"name": "onboarding", "ref": "docs/spt-onboarding.md"},
        {"name": "namespace", "ref": "load-testing"},
    ]
    # YAML traces first, then defaults for missing names
    seen_names = {str(t.get("name")) for t in traces if isinstance(t, dict)}
    for t in default_traces:
        if t["name"] not in seen_names:
            traces.append(t)

    return {
        "service": service,
        "label": reg.get("label") or service,
        "owners": owners,
        "registered_by": created_by,
        "created_by": created_by,
        "updated_by": updated_by,
        "created_at": created_at,
        "updated_at": updated_at,
        "file_mtime": file_mtime,
        "file_path": str(path) if path else None,
        "file_bytes": path.stat().st_size if path and path.is_file() else None,
        "registration_source": "registration" if path else ("baked" if not reg else "unknown"),
        "source": {
            "repo": repo,
            "path": rel_path,
            "configmap": f"spt-catalog-{service}",
            "kind": reg.get("kind") or "ServiceLoadTest",
            "apiVersion": reg.get("apiVersion") or "am.spt/v1",
        },
        "traces": traces,
        "git": {k: v for k, v in git.items() if k != "repo_root"} if git else {},
        "runtime": reg.get("runtime"),
        "enabled": reg.get("enabled", True),
        "description": reg.get("description") or meta.get("description"),
        "tags": reg.get("tags") or meta.get("tags") or [],
    }


def list_registration_files() -> list[Path]:
    """spt.yaml files under all catalog-external roots (and flat *.yaml)."""
    found: list[Path] = []
    seen: set[str] = set()
    for root in _external_roots():
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("spt.yaml")):
            key = str(path.resolve()) if path.exists() else str(path)
            if key not in seen:
                seen.add(key)
                found.append(path)
        for path in sorted(root.glob("*.yaml")):
            if path.name == "spt.yaml":
                continue
            key = str(path.resolve()) if path.exists() else str(path)
            if key not in seen:
                seen.add(key)
                found.append(path)
    return found


def load_registration(service: str) -> dict[str, Any] | None:
    """Load ServiceLoadTest registration for a service id."""
    for root in _external_roots():
        candidates = [
            root / service / "spt.yaml",
            root / f"{service}.yaml",
            root / f"{service}.spt.yaml",
        ]
        for path in candidates:
            data = _read_yaml(path)
            if not data:
                continue
            if data.get("enabled") is False:
                return None
            data.setdefault("service", service)
            return data
    for path in list_registration_files():
        data = _read_yaml(path)
        if not data or data.get("enabled") is False:
            continue
        sid = str(data.get("service") or "")
        if not sid and path.name == "spt.yaml":
            sid = path.parent.name
        if sid == service:
            data.setdefault("service", service)
            return data
    return None


def _registration_to_service_row(reg: dict[str, Any]) -> dict[str, Any]:
    service = str(reg.get("service") or "")
    targets = reg.get("targets") or {}
    row: dict[str, Any] = {
        "id": service,
        "label": reg.get("label") or service,
        "runtime": reg.get("runtime") or "java",
        "targets": targets,
        "openapi": reg.get("openapi") or {},
        "source": "registration",
    }
    # Back-compat fields used by older default_target helpers
    if isinstance(targets, dict):
        if targets.get("dev"):
            row["default_target_url_dev"] = targets["dev"]
        if targets.get("preprod"):
            row["default_target_url_preprod"] = targets["preprod"]
        if targets.get("prod"):
            row["default_target_url_prod"] = targets["prod"]
        if targets.get("public_dev"):
            row["public_target_url_dev"] = targets["public_dev"]
    return row


def load_catalog() -> dict[str, Any]:
    baked = _read_yaml(_SERVICES_FILE) if _SERVICES_FILE.is_file() else {}
    services_by_id: dict[str, dict[str, Any]] = {}
    for row in baked.get("services") or []:
        if isinstance(row, dict) and row.get("id"):
            services_by_id[str(row["id"])] = dict(row)

    for path in list_registration_files():
        reg = _read_yaml(path)
        if not reg or reg.get("enabled") is False:
            continue
        sid = str(reg.get("service") or "")
        if not sid and path.name == "spt.yaml":
            sid = path.parent.name
        if not sid:
            continue
        reg.setdefault("service", sid)
        services_by_id[sid] = _registration_to_service_row(reg)

    environments = baked.get("environments") or ["dev", "preprod", "prod"]
    load_presets = baked.get("load_presets") or {"smoke": {"vus": 3, "duration": "30s"}}
    return {
        "services": list(services_by_id.values()),
        "environments": environments,
        "load_presets": load_presets,
    }


def service_apis_path(service: str) -> Path:
    return _CATALOG_ROOT / service / "apis.yaml"


def service_meta(service: str) -> dict[str, Any]:
    catalog = load_catalog()
    for row in catalog.get("services") or []:
        if row.get("id") == service:
            return row
    reg = load_registration(service)
    if reg:
        return _registration_to_service_row(reg)
    return {}


def default_target_for_service(service: str, environment: str = "dev") -> str:
    """Resolve base URL from registration / service meta / POC override."""
    env = (environment or "dev").lower()

    reg = load_registration(service) or {}
    targets = reg.get("targets") if isinstance(reg.get("targets"), dict) else {}
    meta = service_meta(service)
    meta_targets = meta.get("targets") if isinstance(meta.get("targets"), dict) else {}

    def _pick(*candidates: Any) -> str | None:
        for c in candidates:
            if isinstance(c, str) and c.startswith("http"):
                return c.rstrip("/")
        return None

    public = _pick(
        targets.get(f"public_{env}"),
        targets.get("public"),
        meta_targets.get(f"public_{env}"),
        meta.get(f"public_target_url_{env}"),
    )
    if public and ".svc.cluster.local" not in public:
        return public

    private = _pick(
        targets.get(env),
        meta_targets.get(env),
        meta.get(f"default_target_url_{env}"),
        meta.get("default_target_url_dev") if env == "dev" else None,
        meta.get("default_target_url"),
    )
    if private and ".svc.cluster.local" not in private:
        return private

    # Prefer explicit POC / public override; never hardcode a product service name.
    if settings.poc_target_url:
        poc = str(settings.poc_target_url).rstrip("/")
        if poc and ".svc.cluster.local" not in poc:
            return poc

    return (settings.poc_target_url or "").rstrip("/")


def reachable_target_for_service(service: str, environment: str, current: str | None = None) -> str:
    """Rewrite cluster-only targets to public_* when SPT runs outside Kubernetes."""
    env = (environment or "dev").lower()
    cur = (current or "").rstrip("/")
    if _running_in_cluster():
        return cur or default_target_for_service(service, env)
    if cur and ".svc.cluster.local" not in cur and cur.startswith("http"):
        return cur
    return default_target_for_service(service, env)


def _health_api() -> dict[str, Any]:
    return {
        "id": "actuator.health",
        "name": "GET /actuator/health",
        "method": "GET",
        "path": "/actuator/health",
        "headers": {"Accept": "application/json"},
        "query": {},
        "body": None,
        "checks": ["status_2xx"],
        "source": "convention",
    }


# identity_url → {"token": str, "at": float}
_token_cache: dict[str, dict[str, Any]] = {}
_TOKEN_TTL_SEC = 240.0
_openapi_doc_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_OPENAPI_DOC_TTL_SEC = 600.0  # docs change rarely; refresh=True / clear-cache bypass


def clear_platform_caches() -> dict[str, int]:
    """Drop in-memory OpenAPI docs + identity token (UI / recovery after stale payloads)."""
    openapi_n = len(_openapi_doc_cache)
    had_token = sum(1 for v in _token_cache.values() if v.get("token"))
    _openapi_doc_cache.clear()
    _token_cache.clear()
    return {"openapi_docs": openapi_n, "auth_token": had_token}


def _identity_url_for_platform_auth(environment: str | None = None) -> str:
    """Login host for OpenAPI/MCP auth — follow Specs env, not laptop SPT_IDENTITY_URL pin."""
    from specs import env_urls

    env = (environment or "").strip()
    if env and env_urls.normalize_env(env):
        return str(env_urls.identity_url_for_env(env) or "").rstrip("/")
    return str(
        settings.spt_identity_url or env_urls.identity_url_for_env("dev") or ""
    ).rstrip("/")


def _platform_openapi_headers(environment: str | None = None) -> dict[str, str]:
    """SPT owns auth — identity login matched to the target environment (dig/dev vs prod)."""
    username = settings.spt_auth_username
    password = settings.spt_auth_password
    if not username or not password:
        return {}
    identity_url = _identity_url_for_platform_auth(environment)
    if not identity_url:
        return {}
    now = time.time()
    entry = _token_cache.get(identity_url) or {}
    cached = entry.get("token")
    if cached and (now - float(entry.get("at") or 0)) < _TOKEN_TTL_SEC:
        return {"Authorization": f"Bearer {cached}", "Accept": "application/json"}
    try:
        url = f"{identity_url}/auth/login"
        with httpx.Client(timeout=12.0) as client:
            resp = client.post(url, json={"username": username, "password": password})
            resp.raise_for_status()
            token = (resp.json() or {}).get("access_token")
        if not token:
            return {}
        _token_cache[identity_url] = {"token": token, "at": now}
        return {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    except Exception as exc:
        logger.warning("OpenAPI auth login failed (%s): %s", identity_url, exc)
        return {}


def platform_bearer_token(environment: str | None = None) -> str | None:
    """Access token from platform identity (for Swagger Try it out)."""
    headers = _platform_openapi_headers(environment=environment)
    auth = headers.get("Authorization") or ""
    if auth.lower().startswith("bearer "):
        return auth.split(" ", 1)[1].strip()
    return None


_BROWSER_ONLY = {"origin", "referer", "cookie"}

_HOP_BY_HOP = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
    "host",
    "content-length",
    # Do not forward browser Accept-Encoding: upstream may return gzip/br while we
    # drop Content-Encoding on the way back → UI shows binary garbage.
    "accept-encoding",
    "content-encoding",
}


def _decode_proxied_body(raw: bytes, content_encoding: str | None = None) -> bytes:
    """Ensure try-proxy returns plain bytes (JSON/text), not gzip/br."""
    if not raw:
        return raw
    import gzip
    import io
    import zlib

    enc = (content_encoding or "").lower().strip()
    encodings = [e.strip() for e in enc.split(",") if e.strip()] if enc else []
    data = raw

    def try_gzip(buf: bytes) -> bytes | None:
        try:
            return gzip.GzipFile(fileobj=io.BytesIO(buf)).read()
        except Exception:
            return None

    def try_deflate(buf: bytes) -> bytes | None:
        try:
            return zlib.decompress(buf)
        except Exception:
            try:
                return zlib.decompress(buf, -zlib.MAX_WBITS)
            except Exception:
                return None

    def try_brotli(buf: bytes) -> bytes | None:
        try:
            import brotli  # type: ignore

            return brotli.decompress(buf)
        except Exception:
            return None

    for e in encodings:
        if e in ("gzip", "x-gzip"):
            out = try_gzip(data)
            if out is not None:
                data = out
        elif e == "deflate":
            out = try_deflate(data)
            if out is not None:
                data = out
        elif e in ("br", "brotli"):
            out = try_brotli(data)
            if out is not None:
                data = out

    # Magic-byte fallback when Content-Encoding was dropped by an edge
    if len(data) >= 2 and data[0] == 0x1F and data[1] == 0x8B:
        out = try_gzip(data)
        if out is not None:
            data = out
    elif len(data) >= 2 and data[0:2] in (b"\x78\x01", b"\x78\x9c", b"\x78\xda"):
        out = try_deflate(data)
        if out is not None:
            data = out

    return data


def _strip_dup_prefix(base: str, rel: str) -> str:
    """Drop a leading path prefix that ``rel`` repeats from ``base``.

    Many services publish OpenAPI paths that already include the ingress prefix
    (``/subscriptions/plans``) while the registered target also ends with it
    (``https://host/subscriptions``); naive joining gives
    ``/subscriptions/subscriptions/plans``.
    """
    from urllib.parse import urlparse

    bp = urlparse(base).path.rstrip("/")
    if bp and (rel == bp or rel.startswith(bp + "/")):
        return rel[len(bp) :]
    return rel


async def proxy_try_request(
    service: str,
    environment: str,
    method: str,
    path: str,
    *,
    query: str = "",
    headers: dict[str, str] | None = None,
    body: bytes | None = None,
) -> dict[str, Any]:
    """Forward a Swagger Try-it-out call to a registered service target (avoids browser CORS)."""
    env = (environment or settings.default_environment or "dev").lower()
    reg = load_registration(service) or {}
    bases = _try_base_candidates(service, env, reg)
    if not bases:
        return {
            "ok": False,
            "status_code": 502,
            "error": f"No try targets for {service}/{env}",
            "upstream_url": None,
            "headers": {"content-type": "application/json"},
            "body": b'{"detail":"No try targets configured"}',
        }

    fwd: dict[str, str] = {}
    for k, v in (headers or {}).items():
        lk = str(k).lower()
        # Browser-only headers: forwarding Origin makes Spring services answer
        # "403 Invalid CORS request" for a server-to-server call.
        if (lk in _HOP_BY_HOP or lk in _BROWSER_ONLY or lk.startswith("x-forwarded")
                or lk.startswith(("sec-fetch-", "sec-ch-"))):
            continue
        fwd[k] = v
    # Prefer plain responses so Overview/Swagger can display JSON
    fwd["Accept-Encoding"] = "identity"
    if "Authorization" not in fwd and "authorization" not in {x.lower() for x in fwd}:
        auth = _platform_openapi_headers().get("Authorization")
        if auth:
            fwd["Authorization"] = auth
    if "Accept" not in fwd and "accept" not in {x.lower() for x in fwd}:
        fwd["Accept"] = "*/*"

    rel = "/" + str(path or "").lstrip("/")
    if rel == "/":
        rel = ""
    q = ("?" + query) if query else ""
    last_err = "no bases"
    last_url = ""
    # Generous but bounded — Cloudflare often 524s around 100s; keep UI usable
    timeout = httpx.Timeout(45.0, connect=10.0)

    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
        for base in bases:
            url = f"{base.rstrip('/')}{_strip_dup_prefix(base, rel)}{q}"
            last_url = url
            try:
                resp = await client.request(method.upper(), url, headers=fwd, content=body)
                ctype = resp.headers.get("content-type") or "application/octet-stream"
                raw = _decode_proxied_body(
                    resp.content,
                    resp.headers.get("content-encoding"),
                )
                out_headers = {
                    "content-type": ctype,
                    "x-spt-upstream": url,
                    "x-spt-try-base": base,
                }
                corr = resp.headers.get("x-correlation-id")
                if corr:
                    out_headers["x-correlation-id"] = corr
                return {
                    "ok": True,
                    "status_code": resp.status_code,
                    "upstream_url": url,
                    "headers": out_headers,
                    "body": raw,
                }
            except httpx.TimeoutException as exc:
                last_err = f"timeout after 45s ({type(exc).__name__})"
                logger.info("Try proxy timeout %s %s: %s", service, url, exc)
            except Exception as exc:
                last_err = str(exc) or type(exc).__name__
                logger.info("Try proxy failed %s %s: %s", service, url, exc)

    status = 504 if "timeout" in last_err else 502
    detail = {
        "detail": f"Upstream unreachable: {last_err}",
        "tried": bases,
        "last_url": last_url,
        "hint": "Browser hits localhost SPT proxy; SPT forwards to public_*/cluster target for the selected env.",
    }
    return {
        "ok": False,
        "status_code": status,
        "error": last_err,
        "upstream_url": last_url,
        "headers": {
            "content-type": "application/json",
            "x-spt-upstream": last_url or "",
            "x-spt-try-base": (bases[0] if bases else ""),
        },
        "body": json.dumps(detail).encode("utf-8"),
    }


def _try_base_candidates(service: str, environment: str, reg: dict[str, Any]) -> list[str]:
    """Bases for browser Try-it-out. Prefer public_* path prefix from specs.yaml (e.g. …/analysis)."""
    env = (environment or "dev").lower()
    targets = reg.get("targets") if isinstance(reg.get("targets"), dict) else {}
    bases: list[str] = []

    def add(url: str | None) -> None:
        if not isinstance(url, str) or not url.startswith("http"):
            return
        u = url.rstrip("/")
        if u.startswith("http://") and ("asrax.in" in u or "localhost" not in u):
            u = "https://" + u[len("http://") :]
        # Local SPT cannot resolve in-cluster DNS
        if (not _running_in_cluster()) and ".svc.cluster.local" in u:
            return
        if u not in bases:
            bases.append(u)

    if _running_in_cluster():
        add(default_target_for_service(service, env))

    # Prefer this env's public_* only (no public_dev fallback for other envs)
    add(targets.get(f"public_{env}"))
    add(targets.get("public"))

    # Do not add poc_target_url — it is analysis-only and poisons Try/OpenAPI for others.

    if not _running_in_cluster():
        add(default_target_for_service(service, env))

    return bases


def _openapi_url_belongs(service: str, bases: list[str], openapi_url: str) -> bool:
    """True when openapi_url was pulled from this service's target base (not another app)."""
    url = (openapi_url or "").split("?", 1)[0].rstrip("/")
    if not url:
        return False
    for base in bases:
        b = (base or "").rstrip("/")
        if not b:
            continue
        if url == b or url.startswith(b + "/"):
            return True
    # Soft allow only when service itself is the analysis POC target
    poc = (settings.poc_target_url or "").rstrip("/")
    if poc and service in {"am-analysis"} and (url == poc or url.startswith(poc + "/")):
        return True
    return False


def _apis_from_synced_cache(
    service: str,
    environment: str,
    *,
    runtime: str,
    bases: list[str],
) -> dict[str, Any] | None:
    """Fast path: use on-disk synced OpenAPI when present (skip live multi-path fetch)."""
    try:
        from specs.catalog.openapi_sync import delete_synced_openapi, load_synced_openapi

        synced = load_synced_openapi(service, environment)
        if not synced or not isinstance(synced.get("document"), dict):
            return None
        if bases and not _openapi_url_belongs(
            service, bases, str(synced.get("openapi_url") or "")
        ):
            logger.warning(
                "Dropping poisoned OpenAPI sync for %s: %s",
                service,
                synced.get("openapi_url"),
            )
            delete_synced_openapi(service, environment)
            return None
        doc = synced["document"]
        try:
            from specs.catalog.openapi_overlay import merge_effective_document

            doc, _ov = merge_effective_document(doc, service, environment)
        except Exception:
            pass
        apis = openapi_to_apis(doc, include_mutating=True)
        if runtime in ("java", "spring"):
            ids = {a.get("id") for a in apis}
            if "actuator.health" not in ids and not any(
                str(a.get("path") or "").endswith("/actuator/health") for a in apis
            ):
                apis.insert(0, _health_api())
        return {
            "base_url": "{{target_url}}",
            "apis": apis,
            "source": "synced-cache",
            "openapi_url": synced.get("openapi_url") or "",
            "openapi_version": synced.get("version"),
            "openapi_title": synced.get("title"),
            "runtime": runtime,
            "count": len(apis),
            "synced_at": synced.get("synced_at"),
            "resolved_target": synced.get("target_url") or (bases[0] if bases else ""),
        }
    except Exception as exc:
        logger.info("Synced OpenAPI fast-path skipped for %s: %s", service, exc)
        return None


def _apis_from_openapi_registration(
    reg: dict[str, Any],
    *,
    environment: str,
    refresh: bool = False,
) -> dict[str, Any]:
    service = str(reg.get("service") or "")
    runtime = str(reg.get("runtime") or "java").lower()
    oas = reg.get("openapi") if isinstance(reg.get("openapi"), dict) else {}
    preferred = str(oas.get("path") or default_openapi_path(runtime))
    path_candidates: list[str] = []
    for p in (preferred, default_openapi_path(runtime), "/v3/api-docs", "/api-docs", "/openapi.json"):
        if p and p not in path_candidates:
            path_candidates.append(p)

    bases = _openapi_base_candidates(service, environment, reg)
    if not bases:
        return {
            "base_url": "{{target_url}}",
            "apis": [_health_api()],
            "source": "registration",
            "openapi_error": "no target",
            "openapi_version": None,
        }

    # Prefer synced document so Specs /apis is sub-second; live only on miss or refresh.
    if not refresh:
        cached = _apis_from_synced_cache(
            service, environment, runtime=runtime, bases=bases
        )
        if cached is not None:
            return cached

    headers = _platform_openapi_headers()
    last_err: Exception | None = None
    last_url = ""
    primary = bases[0]
    for target in bases:
        for path in path_candidates:
            url = openapi_url(target, path)
            last_url = url
            try:
                doc = fetch_openapi_sync(url, headers=headers, timeout=12.0)
                if not _openapi_url_belongs(service, bases, url):
                    last_err = ValueError(f"openapi url not for {service}: {url}")
                    logger.warning("Rejecting foreign OpenAPI for %s: %s", service, url)
                    continue
                try:
                    from specs.catalog.openapi_overlay import merge_effective_document

                    doc, _ov = merge_effective_document(doc, service, environment)
                except Exception:
                    pass
                apis = openapi_to_apis(doc, include_mutating=True)
                # Java convention health only — FastAPI/python docs already expose /health.
                if runtime in ("java", "spring"):
                    ids = {a.get("id") for a in apis}
                    if "actuator.health" not in ids and not any(
                        str(a.get("path") or "").endswith("/actuator/health") for a in apis
                    ):
                        apis.insert(0, _health_api())
                info = doc.get("info") if isinstance(doc.get("info"), dict) else {}
                try:
                    from specs.catalog.openapi_sync import save_synced_openapi

                    save_synced_openapi(
                        service,
                        environment,
                        document=doc,
                        openapi_url=url,
                        target_url=target,
                        apis=apis,
                    )
                except Exception as sync_exc:
                    logger.info("OpenAPI sync persist skipped for %s: %s", service, sync_exc)
                return {
                    "base_url": "{{target_url}}",
                    "apis": apis,
                    "source": "openapi",
                    "openapi_url": url,
                    "openapi_version": info.get("version"),
                    "openapi_title": info.get("title"),
                    "runtime": runtime,
                    "count": len(apis),
                    "resolved_target": target,
                    "cluster_target": primary,
                }
            except Exception as exc:
                last_err = exc
                logger.info("OpenAPI try failed for %s (%s): %s", service, url, exc)

    logger.warning("OpenAPI fetch failed for %s after %s: %s", service, path_candidates, last_err)
    try:
        from specs.catalog.openapi_sync import delete_synced_openapi, load_synced_openapi

        synced = load_synced_openapi(service, environment)
        if synced and not _openapi_url_belongs(
            service, bases, str(synced.get("openapi_url") or "")
        ):
            logger.warning(
                "Dropping poisoned OpenAPI sync for %s: %s",
                service,
                synced.get("openapi_url"),
            )
            delete_synced_openapi(service, environment)
            synced = None
    except Exception:
        synced = None
    if synced and isinstance(synced.get("document"), dict):
        # Always rebuild from document so Specs matches Swagger (ignore stale GET-only cache).
        apis = openapi_to_apis(synced["document"], include_mutating=True)
        return {
            "base_url": "{{target_url}}",
            "apis": apis,
            "source": "synced-cache",
            "openapi_url": synced.get("openapi_url") or last_url,
            "openapi_error": str(last_err),
            "openapi_version": synced.get("version"),
            "openapi_title": synced.get("title"),
            "runtime": runtime,
            "count": len(apis),
            "synced_at": synced.get("synced_at"),
        }
    # Payload-set synthesis when live OpenAPI is down (market /v3/api-docs 500).
    try:
        from specs.catalog.openapi_sync import seed_openapi_from_payload_set

        seeded = seed_openapi_from_payload_set(service, environment)
        if seeded.get("ok"):
            from specs.catalog.openapi_sync import load_synced_openapi

            synced_ps = load_synced_openapi(service, environment)
            if synced_ps and isinstance(synced_ps.get("document"), dict):
                apis = openapi_to_apis(synced_ps["document"], include_mutating=True)
                return {
                    "base_url": "{{target_url}}",
                    "apis": apis,
                    "source": "payload-set",
                    "openapi_url": synced_ps.get("openapi_url") or last_url,
                    "openapi_error": str(last_err),
                    "openapi_version": synced_ps.get("version"),
                    "openapi_title": synced_ps.get("title"),
                    "runtime": runtime,
                    "count": len(apis),
                    "synced_at": synced_ps.get("synced_at"),
                }
    except Exception as seed_exc:
        logger.info("API list payload-set seed skipped for %s: %s", service, seed_exc)

    # Legacy escape hatch only — do not add new per-service files under resources/.
    baked = _load_baked_apis(service)
    if baked.get("apis"):
        baked["source"] = "baked-fallback"
        baked["openapi_error"] = str(last_err)
        baked["openapi_url"] = last_url
        baked["openapi_version"] = None
        baked["runtime"] = runtime
        return baked
    # Another environment's synced spec describes the same service contract; use it
    # rather than collapsing to a single health probe.
    try:
        from specs.catalog.openapi_sync import load_synced_openapi

        for other_env in ("dev", "preprod", "prod"):
            if other_env == (environment or "").lower():
                continue
            other = load_synced_openapi(service, other_env)
            if other and isinstance(other.get("document"), dict):
                apis = openapi_to_apis(other["document"], include_mutating=True)
                if apis:
                    return {
                        "base_url": "{{target_url}}",
                        "apis": apis,
                        "source": f"synced-{other_env}-fallback",
                        "degraded": True,
                        "openapi_url": other.get("openapi_url") or last_url,
                        "openapi_error": str(last_err),
                        "openapi_version": other.get("version"),
                        "runtime": runtime,
                        "count": len(apis),
                    }
    except Exception as other_exc:  # noqa: BLE001
        logger.info("cross-env OpenAPI fallback skipped for %s: %s", service, other_exc)
    return {
        "base_url": "{{target_url}}",
        "apis": [_health_api()],
        "source": "health-fallback",
        # Health-only is NOT a real API surface; callers must not treat it as one.
        "degraded": True,
        "openapi_url": last_url,
        "openapi_error": str(last_err),
        "openapi_version": None,
        "runtime": runtime,
    }


def _openapi_base_candidates(service: str, environment: str, reg: dict[str, Any]) -> list[str]:
    """Prefer browser-reachable public_* when outside the cluster (avoid slow .svc DNS fail)."""
    env = (environment or "dev").lower()
    bases: list[str] = []
    primary = default_target_for_service(service, env)
    targets = reg.get("targets") if isinstance(reg.get("targets"), dict) else {}

    def add(url: str | None) -> None:
        if not isinstance(url, str) or not url.startswith("http"):
            return
        u = url.rstrip("/")
        if (not _running_in_cluster()) and ".svc.cluster.local" in u:
            return
        if u not in bases:
            bases.append(u)

    if _running_in_cluster():
        # Prefer in-cluster dig target first (public CF often 403 / springdoc SOE).
        add(targets.get("dig"))
        add(targets.get(f"cluster_{env}"))
        add(targets.get("cluster"))
        add(targets.get(env) if ".svc.cluster.local" in str(targets.get(env) or "") else None)
        add(primary)
    # Only this env's public_* (do not fall back to public_dev for preprod/prod)
    add(targets.get(f"public_{env}"))
    add(targets.get("public"))
    # Never fall back to poc_target_url (defaults to am-analysis). That made
    # market/trade/corp Specs + MCP tools show the analysis OpenAPI.
    if not _running_in_cluster():
        add(primary)
    return bases


def _registration_payload(service: str, reg: dict[str, Any], oas: dict[str, Any], runtime: str) -> dict[str, Any]:
    return {
        "apiVersion": reg.get("apiVersion"),
        "kind": reg.get("kind"),
        "service": reg.get("service") or service,
        "label": reg.get("label") or service,
        "enabled": reg.get("enabled", True),
        "runtime": runtime,
        "owners": reg.get("owners"),
        "targets": reg.get("targets") or {},
        "openapi": oas,
        "description": reg.get("description"),
        "tags": reg.get("tags") or [],
        "createdBy": reg.get("createdBy"),
        "updatedBy": reg.get("updatedBy"),
        "createdAt": reg.get("createdAt"),
        "updatedAt": reg.get("updatedAt"),
        "source": reg.get("source"),
        "traces": reg.get("traces"),
        "metadata": reg.get("metadata"),
        "trace": build_registration_trace(service, reg),
    }


def load_openapi_document(
    service: str,
    environment: str | None = None,
    *,
    refresh: bool = False,
) -> dict[str, Any]:
    """OpenAPI JSON for UI (Swagger-style viewer) + registration metadata.

    Uses synced cache first (unless refresh=True) to avoid live multi-path timeouts.
    """
    env = environment or settings.default_environment
    cache_key = f"{service}|{env}"
    if not refresh:
        hit = _openapi_doc_cache.get(cache_key)
        if hit and (time.time() - hit[0]) < _OPENAPI_DOC_TTL_SEC:
            return hit[1]

    reg = load_registration(service) or {}
    runtime = str(reg.get("runtime") or "java").lower()
    oas = reg.get("openapi") if isinstance(reg.get("openapi"), dict) else {}
    preferred = str(oas.get("path") or default_openapi_path(runtime))
    path_candidates: list[str] = []
    for p in (preferred, default_openapi_path(runtime), "/v3/api-docs", "/api-docs", "/openapi.json"):
        if p and p not in path_candidates:
            path_candidates.append(p)

    bases = _openapi_base_candidates(service, env, reg)
    headers = _platform_openapi_headers()
    last_err: str | None = None
    last_url = ""
    primary_target = bases[0] if bases else default_target_for_service(service, env)

    # Synced-disk fast path before live fan-out.
    if not refresh:
        try:
            from specs.catalog.openapi_sync import delete_synced_openapi, load_synced_openapi

            synced_fast = load_synced_openapi(service, env)
            if synced_fast and isinstance(synced_fast.get("document"), dict):
                if bases and not _openapi_url_belongs(
                    service,
                    bases or ([primary_target] if primary_target else []),
                    str(synced_fast.get("openapi_url") or ""),
                ):
                    delete_synced_openapi(service, env)
                    synced_fast = None
            if synced_fast and isinstance(synced_fast.get("document"), dict):
                doc = synced_fast["document"]
                info = doc.get("info") if isinstance(doc.get("info"), dict) else {}
                paths = doc.get("paths") if isinstance(doc.get("paths"), dict) else {}
                result = {
                    "service": service,
                    "environment": env,
                    "runtime": runtime,
                    "target_url": synced_fast.get("target_url") or primary_target,
                    "openapi_url": synced_fast.get("openapi_url") or "",
                    "openapi_url_cluster": synced_fast.get("openapi_url") or "",
                    "openapi_path": preferred,
                    "ok": True,
                    "openapi": str(doc.get("openapi") or doc.get("swagger") or ""),
                    "title": info.get("title") or synced_fast.get("title"),
                    "version": info.get("version") or synced_fast.get("version"),
                    "description": info.get("description"),
                    "servers": doc.get("servers") or [],
                    "path_count": len(paths),
                    "operation_count": sum(
                        1
                        for item in paths.values()
                        if isinstance(item, dict)
                        for m in ("get", "post", "put", "patch", "delete", "head", "options")
                        if m in item
                    ),
                    "document": doc,
                    "source": synced_fast.get("source") or "synced-cache",
                    "synced_at": synced_fast.get("synced_at"),
                    "registration": _registration_payload(service, reg, oas, runtime),
                }
                _openapi_doc_cache[cache_key] = (time.time(), result)
                return result
        except Exception as exc:
            logger.info("OpenAPI synced fast-path skipped for %s: %s", service, exc)

    for target in bases:
        for path in path_candidates:
            if not target:
                break
            url = openapi_url(target, path)
            last_url = url
            try:
                doc = fetch_openapi_sync(url, headers=headers, timeout=12.0)
                if not _openapi_url_belongs(service, bases, url):
                    last_err = f"openapi url not for {service}: {url}"
                    logger.warning("Rejecting foreign OpenAPI for %s: %s", service, url)
                    continue
                info = doc.get("info") if isinstance(doc.get("info"), dict) else {}
                paths = doc.get("paths") if isinstance(doc.get("paths"), dict) else {}
                result = {
                    "service": service,
                    "environment": env,
                    "runtime": runtime,
                    "target_url": target,
                    "openapi_url": url,
                    "openapi_url_cluster": openapi_url(primary_target, path) if primary_target else url,
                    "openapi_path": path,
                    "ok": True,
                    "openapi": str(doc.get("openapi") or doc.get("swagger") or ""),
                    "title": info.get("title"),
                    "version": info.get("version"),
                    "description": info.get("description"),
                    "servers": doc.get("servers") or [],
                    "path_count": len(paths),
                    "operation_count": sum(
                        1
                        for item in paths.values()
                        if isinstance(item, dict)
                        for m in ("get", "post", "put", "patch", "delete", "head", "options")
                        if m in item
                    ),
                    "document": doc,
                    "source": "openapi",
                    "registration": _registration_payload(service, reg, oas, runtime),
                }
                try:
                    from specs.catalog.openapi_sync import save_synced_openapi

                    saved = save_synced_openapi(
                        service,
                        env,
                        document=doc,
                        openapi_url=url,
                        target_url=target,
                        apis=openapi_to_apis(doc, include_mutating=True),
                    )
                    result["synced_at"] = saved.get("synced_at")
                except Exception as sync_exc:
                    logger.info("OpenAPI sync persist skipped for %s: %s", service, sync_exc)
                _openapi_doc_cache[cache_key] = (time.time(), result)
                return result
            except Exception as exc:
                last_err = str(exc)
                logger.info("OpenAPI document fetch failed %s %s: %s", service, url, exc)

    try:
        from specs.catalog.openapi_sync import delete_synced_openapi, load_synced_openapi

        synced = load_synced_openapi(service, env)
        if synced and not _openapi_url_belongs(
            service, bases or ([primary_target] if primary_target else []), str(synced.get("openapi_url") or "")
        ):
            logger.warning(
                "Dropping poisoned OpenAPI sync for %s: %s",
                service,
                synced.get("openapi_url"),
            )
            delete_synced_openapi(service, env)
            synced = None
    except Exception:
        synced = None
    if synced and isinstance(synced.get("document"), dict):
        doc = synced["document"]
        info = doc.get("info") if isinstance(doc.get("info"), dict) else {}
        paths = doc.get("paths") if isinstance(doc.get("paths"), dict) else {}
        result = {
            "service": service,
            "environment": env,
            "runtime": runtime,
            "target_url": synced.get("target_url") or primary_target,
            "openapi_url": synced.get("openapi_url") or last_url,
            "openapi_url_cluster": last_url or synced.get("openapi_url"),
            "openapi_path": preferred,
            "ok": True,
            "openapi": str(doc.get("openapi") or doc.get("swagger") or ""),
            "title": info.get("title") or synced.get("title"),
            "version": info.get("version") or synced.get("version"),
            "description": info.get("description"),
            "servers": doc.get("servers") or [],
            "path_count": len(paths),
            "operation_count": sum(
                1
                for item in paths.values()
                if isinstance(item, dict)
                for m in ("get", "post", "put", "patch", "delete", "head", "options")
                if m in item
            ),
            "document": doc,
            "source": synced.get("source") or "synced-cache",
            "synced_at": synced.get("synced_at"),
            "live_error": last_err,
            "registration": _registration_payload(service, reg, oas, runtime),
        }
        _openapi_doc_cache[cache_key] = (time.time(), result)
        return result

    # Live docs down (e.g. Spring StackOverflow) — synthesize from payload set.
    try:
        from specs.catalog.openapi_sync import seed_openapi_from_payload_set

        seeded = seed_openapi_from_payload_set(service, env)
        if seeded.get("ok"):
            from specs.catalog.openapi_sync import load_synced_openapi as _load_sync

            synced2 = _load_sync(service, env)
            if synced2 and isinstance(synced2.get("document"), dict):
                doc = synced2["document"]
                info = doc.get("info") if isinstance(doc.get("info"), dict) else {}
                paths = doc.get("paths") if isinstance(doc.get("paths"), dict) else {}
                result = {
                    "service": service,
                    "environment": env,
                    "runtime": runtime,
                    "target_url": synced2.get("target_url") or primary_target,
                    "openapi_url": synced2.get("openapi_url") or last_url,
                    "openapi_url_cluster": last_url or synced2.get("openapi_url"),
                    "openapi_path": preferred,
                    "ok": True,
                    "openapi": str(doc.get("openapi") or ""),
                    "title": info.get("title") or synced2.get("title"),
                    "version": info.get("version") or synced2.get("version"),
                    "description": info.get("description"),
                    "servers": doc.get("servers") or [],
                    "path_count": len(paths),
                    "operation_count": seeded.get("operation_count")
                    or sum(
                        1
                        for item in paths.values()
                        if isinstance(item, dict)
                        for m in ("get", "post", "put", "patch", "delete", "head", "options")
                        if m in item
                    ),
                    "document": doc,
                    "source": "payload-set",
                    "synced_at": synced2.get("synced_at"),
                    "live_error": last_err,
                    "registration": _registration_payload(service, reg, oas, runtime),
                }
                _openapi_doc_cache[cache_key] = (time.time(), result)
                return result
    except Exception as seed_exc:
        logger.info("OpenAPI payload-set seed skipped for %s: %s", service, seed_exc)

    result = {
        "service": service,
        "environment": env,
        "runtime": runtime,
        "target_url": primary_target,
        "openapi_url": last_url,
        "openapi_url_cluster": last_url,
        "ok": False,
        "error": last_err or "no target or OpenAPI unavailable",
        "document": None,
        "registration": _registration_payload(service, reg, oas, runtime),
    }
    _openapi_doc_cache[cache_key] = (time.time() - (_OPENAPI_DOC_TTL_SEC - 15), result)
    return result


def list_registered_services() -> list[dict[str, Any]]:
    """Summary rows for Specs UI sidebar (configured registrations)."""
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for path in list_registration_files():
        reg = _read_yaml(path)
        if not reg or reg.get("enabled") is False:
            continue
        sid = str(reg.get("service") or "")
        if not sid and path.name == "spt.yaml":
            sid = path.parent.name
        if not sid or sid in seen:
            continue
        seen.add(sid)
        runtime = str(reg.get("runtime") or "java")
        oas = reg.get("openapi") if isinstance(reg.get("openapi"), dict) else {}
        targets = reg.get("targets") if isinstance(reg.get("targets"), dict) else {}
        rows.append(
            {
                "id": sid,
                "label": reg.get("label") or sid,
                "runtime": runtime,
                "openapi_path": oas.get("path") or default_openapi_path(runtime),
                "targets": targets,
                "owners": reg.get("owners"),
                "apiVersion": reg.get("apiVersion") or "am.spt/v1",
                "source": "registration",
                "trace": build_registration_trace(sid, reg),
            }
        )
    # Also surface catalog services that have baked apis but no registration
    for svc in load_catalog().get("services") or []:
        sid = str(svc.get("id") or "")
        if not sid or sid in seen:
            continue
        baked = _load_baked_apis(sid)
        if not baked.get("apis"):
            continue
        seen.add(sid)
        rows.append(
            {
                "id": sid,
                "label": svc.get("label") or sid,
                "runtime": svc.get("runtime") or "unknown",
                "openapi_path": None,
                "targets": svc.get("targets") or {},
                "owners": None,
                "apiVersion": None,
                "source": "baked",
                "trace": build_registration_trace(sid, {}),
            }
        )
    return rows


def openapi_versions_by_env(service: str) -> list[dict[str, Any]]:
    """Probe each configured env for OpenAPI info.version (quick metadata, no full doc)."""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    reg = load_registration(service) or {}
    targets = reg.get("targets") if isinstance(reg.get("targets"), dict) else {}
    envs = [e for e in ("dev", "preprod", "prod") if targets.get(e) or targets.get(f"public_{e}")]
    if not envs:
        envs = [settings.default_environment]
    out_map: dict[str, dict[str, Any]] = {}

    def _one(env: str) -> tuple[str, dict[str, Any]]:
        bases = _openapi_base_candidates(service, env, reg)
        if not bases:
            return env, {
                "id": f"{env}|unknown",
                "environment": env,
                "ok": False,
                "target_url": None,
                "openapi_url": None,
                "openapi": None,
                "title": None,
                "version": None,
                "path_count": None,
                "operation_count": None,
                "error": "No public target for this env (set public_"+env+" in spt.yaml)",
                "label": f"{env} - no public target",
            }
        meta = load_openapi_document(service, env)
        ver = meta.get("version")
        return env, {
            "id": f"{env}|{ver or 'unknown'}",
            "environment": env,
            "ok": bool(meta.get("ok")),
            "target_url": meta.get("target_url"),
            "openapi_url": meta.get("openapi_url"),
            "openapi": meta.get("openapi"),
            "title": meta.get("title"),
            "version": ver,
            "path_count": meta.get("path_count"),
            "operation_count": meta.get("operation_count"),
            "error": meta.get("error"),
            "label": (
                f"{env} - API {ver} - {meta.get('operation_count') or 0} ops"
                if meta.get("ok")
                else f"{env} - unreachable"
            ),
        }

    with ThreadPoolExecutor(max_workers=min(3, len(envs))) as pool:
        futs = [pool.submit(_one, env) for env in envs]
        for fut in as_completed(futs):
            env, row = fut.result()
            out_map[env] = row
    return [out_map[e] for e in envs if e in out_map]


def _load_baked_apis(service: str) -> dict[str, Any]:
    path = service_apis_path(service)
    if not path.is_file():
        return {"base_url": None, "apis": []}
    data = _read_yaml(path)
    apis = data.get("apis") or []
    if not isinstance(apis, list):
        apis = []
    return {"base_url": data.get("base_url"), "apis": apis, "source": "baked"}


def load_service_apis(
    service: str,
    environment: str | None = None,
    *,
    refresh: bool = False,
) -> dict[str, Any]:
    """
    Prefer synced OpenAPI cache, then live fetch, then baked catalog/<service>/apis.yaml.
    Pass refresh=True (or ?refresh=1 on HTTP) to force live OpenAPI re-fetch.
    """
    env = environment or settings.default_environment
    reg = load_registration(service)
    if reg and (reg.get("openapi") is not None or reg.get("runtime")):
        return _apis_from_openapi_registration(
            reg, environment=env, refresh=refresh
        )
    # Registration with explicit apis (escape hatch) — still no auth block required
    if reg and isinstance(reg.get("apis"), list) and reg["apis"]:
        return {
            "base_url": "{{target_url}}",
            "apis": reg["apis"],
            "source": "registration-apis",
            "runtime": reg.get("runtime"),
        }
    return _load_baked_apis(service)


def list_service_api_ids(service: str, environment: str | None = None) -> list[str]:
    return [
        str(a.get("id"))
        for a in load_service_apis(service, environment).get("apis", [])
        if a.get("id")
    ]


def _substitute(value: str, ctx: dict[str, Any], env_ctx: dict[str, Any] | None = None) -> str:
    out = value
    for key, val in (env_ctx or {}).items():
        out = out.replace(f"{{{{env.{key}}}}}", str(val))
    for key, val in ctx.items():
        out = out.replace(f"{{{{{key}}}}}", str(val))
    return out


def _substitute_value(value: Any, ctx: dict[str, Any], env_ctx: dict[str, Any] | None = None) -> Any:
    """Resolve placeholders recursively without converting JSON values to Python text."""
    if isinstance(value, dict):
        return {str(k): _substitute_value(v, ctx, env_ctx) for k, v in value.items()}
    if isinstance(value, list):
        return [_substitute_value(v, ctx, env_ctx) for v in value]
    if not isinstance(value, str):
        return value
    # Preserve the original type when a value consists of exactly one placeholder.
    import re
    match = re.fullmatch(r"\{\{(?:env\.)?([^{}]+)}}", value)
    if match:
        key = match.group(1)
        source = env_ctx or {} if value.startswith("{{env.") else ctx
        if key in source:
            return source[key]
    return _substitute(value, ctx, env_ctx)


def build_env_ctx(config: dict[str, Any]) -> dict[str, str]:
    payloads = config.get("payloads") or {}
    auth = payloads.get("auth_env") or {}
    token = str(auth.get("token") or os.environ.get("SPT_AUTH_TOKEN") or "")
    if token and not token.lower().startswith("bearer "):
        token = f"Bearer {token}"
    return {
        "SPT_AUTH_TOKEN": token,
        "SPT_USER_ID": str(auth.get("user_id") or os.environ.get("SPT_USER_ID") or settings.spt_user_id),
    }


def resolve_api(api: dict[str, Any], ctx: dict[str, str], env_ctx: dict[str, str]) -> dict[str, Any]:
    resolved = dict(api)
    resolved["name"] = _substitute(str(api.get("name", api.get("id", ""))), ctx, env_ctx)
    path = _norm_api_path(_substitute(str(api.get("path", "/")), ctx, env_ctx))
    # Some service OpenAPI documents publish a server URL with the ingress
    # prefix and repeat that same prefix on every operation path. The runner
    # joins BASE_URL + path, so remove only the duplicated leading prefix.
    from urllib.parse import urlparse

    base_path = urlparse(str(ctx.get("target_url") or "")).path.rstrip("/")
    if base_path and (path == base_path or path.startswith(base_path + "/")):
        path = path[len(base_path) :] or "/"
        path = _norm_api_path(path)
    resolved["path"] = path
    path_params = _substitute_value(api.get("path_params") or {}, ctx, env_ctx)
    resolved["path_params"] = path_params
    resolved_path = resolved["path"]
    for key, val in (path_params.items() if isinstance(path_params, dict) else []):
        resolved_path = resolved_path.replace("{" + str(key) + "}", str(val))
    resolved["resolved_path"] = resolved_path
    headers = {}
    for k, v in (api.get("headers") or {}).items():
        val = _substitute(str(v), ctx, env_ctx)
        if val:
            headers[str(k)] = val
    # Platform OpenAPI often omits securitySchemes; still inject JWT when we have one
    token = str(env_ctx.get("SPT_AUTH_TOKEN") or "").strip()
    if token and not any(str(k).lower() == "authorization" for k in headers):
        headers["Authorization"] = token
    resolved["headers"] = headers
    query: dict[str, Any] = {}
    for k, v in (api.get("query") or {}).items():
        val = _substitute_value(v, ctx, env_ctx)
        if val is not None and val != "":
            query[str(k)] = val
    resolved["query"] = query
    if api.get("body") is not None:
        resolved["body"] = _substitute_value(api["body"], ctx, env_ctx)
    else:
        resolved["body"] = None
    resolved["method"] = str(api.get("method", "GET")).upper()
    if resolved["body"] is not None and resolved["method"] not in ("GET", "HEAD"):
        if not any(str(k).lower() == "content-type" for k in headers):
            headers["Content-Type"] = "application/json"
    resolved["checks"] = list(api.get("checks") or ["status_2xx"])
    return resolved


def _norm_api_path(path: str) -> str:
    p = (path or "").strip() or "/"
    if not p.startswith("/"):
        p = f"/{p}"
    if len(p) > 1 and p.endswith("/"):
        p = p.rstrip("/")
    return p


def _api_method_path_key(method: Any, path: Any) -> str:
    return f"{str(method or '').upper()} {_norm_api_path(str(path or ''))}"


def _apply_api_override_patch(api: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    row = dict(api)
    for k, v in patch.items():
        if v is None:
            continue
        if k == "id":
            # Keep catalog/OpenAPI id as the stable run key.
            continue
        if k == "headers" and isinstance(v, dict):
            # Empty override headers must not wipe catalog Authorization
            base_h = dict(api.get("headers") or {})
            if v:
                base_h.update(
                    {str(hk): hv for hk, hv in v.items() if hv is not None and hv != ""}
                )
            row["headers"] = base_h
        elif k == "query" and isinstance(v, dict):
            base_q = dict(api.get("query") or {})
            base_q.update({str(qk): qv for qk, qv in v.items() if qv is not None})
            row["query"] = base_q
        elif k == "path_params" and isinstance(v, dict):
            base_pp = dict(api.get("path_params") or {})
            base_pp.update({str(pk): pv for pk, pv in v.items() if pv is not None})
            row["path_params"] = base_pp
        else:
            row[k] = v
    return row


def merge_api_overrides(
    apis: list[dict[str, Any]],
    overrides: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    """Merge payload-set / Postman rows onto OpenAPI catalog ops.

    Match by api id first, then by method+path (Postman import ids often differ
    from OpenAPI operation ids). Catalog order and ids are preserved so
    APIs:all still runs the full OpenAPI surface.
    """
    if not overrides:
        return apis
    by_id = {str(o.get("id")): o for o in overrides if o.get("id")}
    by_mp: dict[str, dict[str, Any]] = {}
    for o in overrides:
        if not isinstance(o, dict):
            continue
        key = _api_method_path_key(o.get("method"), o.get("path"))
        if key.strip():
            by_mp.setdefault(key, o)
    merged: list[dict[str, Any]] = []
    for api in apis:
        aid = str(api.get("id", ""))
        patch = by_id.get(aid)
        if patch is None:
            patch = by_mp.get(_api_method_path_key(api.get("method"), api.get("path")))
        if patch is not None:
            merged.append(_apply_api_override_patch(api, patch))
        else:
            merged.append(api)
    return merged


def resolve_base_url(config: dict[str, Any], catalog_base: str | None, ctx: dict[str, str]) -> str:
    raw = _substitute(str(catalog_base or "{{target_url}}"), ctx).rstrip("/")
    if raw:
        return raw
    target = (ctx.get("target_url") or settings.poc_target_url or "").rstrip("/")
    return target


def apis_for_config(
    config: dict[str, Any],
    *,
    run_id: str = "",
    api_ids: list[str] | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    service = config.get("service") or settings.default_service or ""
    environment = config.get("environment") or settings.default_environment
    catalog = load_service_apis(service, environment)
    payloads = config.get("payloads") or {}
    api_overrides = payloads.get("api_overrides") or []
    env_ctx = build_env_ctx(config)
    target = reachable_target_for_service(
        service,
        environment,
        config.get("target_url") or default_target_for_service(service, environment),
    )
    # Keep config aligned so run records show the URL k6 actually hits
    config["target_url"] = target
    ctx = {
        "target_url": target,
        "run_id": run_id,
        "service": service,
    }
    base_url = resolve_base_url(config, catalog.get("base_url"), ctx)
    apis = merge_api_overrides(catalog.get("apis") or [], api_overrides)
    selected = api_ids if api_ids is not None else config.get("selected_api_ids")
    if selected:
        want = {str(x) for x in selected if x}
        # Profiles / data-gen often store OpenAPI operationId (e.g. get_v1_market-data_ipo)
        # while catalog `id` is dotted (get.v1.market.data.ipo). Accept either.
        matched: list[dict[str, Any]] = []
        found: set[str] = set()
        for a in apis:
            aid = str(a.get("id") or "")
            oid = str(a.get("operation_id") or "")
            hit = (aid and aid in want) or (oid and oid in want)
            if not hit:
                continue
            matched.append(a)
            if aid and aid in want:
                found.add(aid)
            if oid and oid in want:
                found.add(oid)
        # The same operation can be selected twice (dotted id + operationId, or two
        # catalog rows for one method+path). Run each operation once.
        deduped: list[dict[str, Any]] = []
        seen_ops: set[str] = set()
        duplicate_ids: list[str] = []
        for a in matched:
            key = _api_method_path_key(a.get("method"), a.get("path"))
            if key in seen_ops:
                duplicate_ids.append(str(a.get("id") or ""))
                continue
            seen_ops.add(key)
            deduped.append(a)
        matched = deduped
        apis = matched
        missing = sorted(want - found)
        # Surface what was asked vs executed so a silent drop is visible per run.
        config["_selection_report"] = {
            "requested": len(want),
            "executed": len(matched),
            "unmatched_api_ids": missing,
            "duplicate_operations_skipped": duplicate_ids,
        }
        if missing and not matched:
            raise ValueError(f"Unknown api_id(s) for service {service}: {', '.join(missing)}")
        if missing and matched:
            # Degraded OpenAPI (e.g. springdoc SOE) — keep known APIs, drop stale profile ids.
            logger.warning(
                "Dropping unknown api_id(s) for %s (kept %s): %s",
                service,
                len(matched),
                ", ".join(missing[:12]) + ("…" if len(missing) > 12 else ""),
            )
    return base_url, [resolve_api(a, ctx, env_ctx) for a in apis if a.get("id")]


def apply_preset(config: dict[str, Any], preset: str | None) -> dict[str, Any]:
    if not preset:
        return config
    catalog = load_catalog()
    presets = catalog.get("load_presets") or {}
    p = presets.get(preset)
    if not p:
        return config
    cfg = dict(config)
    payloads = dict(cfg.get("payloads") or {})
    bench = dict(payloads.get("bench_run") or {})
    bench.update(p)
    if "iterations" in p:
        bench.pop("duration", None)
    elif "duration" in p:
        bench.pop("iterations", None)
    payloads["bench_run"] = bench
    cfg["payloads"] = payloads
    cfg["run_profile"] = "load"
    return cfg


def apply_run_profile(config: dict[str, Any], profile: str | None) -> dict[str, Any]:
    cfg = dict(config)
    prof = (profile or cfg.get("run_profile") or "load").lower()
    if prof not in ("debug", "load"):
        prof = "load"
    cfg["run_profile"] = prof
    payloads = dict(cfg.get("payloads") or {})
    bench = dict(payloads.get("bench_run") or {})
    if prof == "debug":
        bench["vus"] = 1
        bench["duration"] = "1s"
        bench["iterations"] = 1
    payloads["bench_run"] = bench
    cfg["payloads"] = payloads
    return cfg
