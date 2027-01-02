from __future__ import annotations

import asyncio
import json
import urllib.error
import urllib.request
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from specs.security.acl import AclMiddleware, Caller, seed_bootstrap_keys
from specs.api.platform import router as platform_router
from specs.api.flows_api import router as flows_router
from specs.api.data_gen_api import router as data_gen_router
from specs.config import settings
from specs.load.config_builder import config_from_request, ensure_default_config
from specs.portal.dashboard import render_portal
from specs.persistence.db.engine import init_db, store_mode
from specs.observability.grafana_links import grafana_embed_url, grafana_run_url
from specs.load import load_ops
from specs.load.load_runner import (
    get_run_api_index,
    get_run_trace,
    get_run_trace_at,
    list_run_traces,
)
from specs.mcp.control import mcp as control_mcp
from specs.mcp.control import mount_mcp
from specs.payloads.payload_store import (
    create_payload_set,
    delete_payload,
    delete_payload_set,
    ensure_payload_set,
    get_payload,
    get_payload_set,
    list_payload_sets,
    list_payloads,
    remove_apis_from_payload_set,
    save_from_trace,
    save_payload,
    set_active_payload_set,
    upsert_api_in_payload_set,
)
from specs.portal.portal_paths import (
    desktop_release_path,
    flutter_portal_available,
    portal_download_dir,
    portal_flutter_web_dir,
    portal_static_dir,
)
from specs.load.runners import process_registry
from specs.persistence.run_store import (
    delete_config,
    get_config,
    get_run,
    increment_run_progress,
    list_configs,
    list_runs,
    save_config,
    save_run,
    slim_run_for_list,
    update_run,
)
from specs.schemas import (
    PayloadCreateRequest,
    PayloadSetCreateRequest,
    PayloadSetRemoveApisRequest,
    PayloadSetUpsertApiRequest,
    RunExecuteRequest,
    SavePayloadRequest,
    TestConfigIn,
    TestConfigUpdate,
    UiFlowIn,
    UiFlowUpdate,
    UiSuiteIn,
    UiSuiteUpdate,
)
from specs.services import compare_runs, previous_for_profile
from specs.services import execute_svc
from specs.persistence.trace_store import filter_api_index


async def _startup_db_and_seed() -> None:
    """Create SPT tables + seed. Must run from lifespan (on_event is skipped when lifespan is set)."""
    if store_mode() != "json":
        init_db()
        try:
            from specs.persistence.db.migrate_json import migrate_all

            migrate_all()
        except Exception:
            pass
        seed_bootstrap_keys()
        try:
            from specs.security.credential_store import seed_from_spt_env

            seed_from_spt_env()
        except Exception:
            pass
        # Orphaned "running" rows from crashed processes / JSON migration
        try:
            from specs.persistence.run_store import list_runs, update_run

            rows, _ = list_runs(limit=200, status="running")
            for row in rows:
                update_run(
                    str(row["id"]),
                    {
                        "status": "failed",
                        "passed": False,
                        "error": row.get("error")
                        or "stale running state cleared on startup",
                        "finished_at": datetime.now(timezone.utc).isoformat(),
                        "live": {"phase": "error", "message": "cleared on startup"},
                    },
                )
        except Exception:
            pass
    ensure_default_config()


@asynccontextmanager
async def _app_lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """DB seed + FastMCP streamable HTTP session manager (required for /mcp)."""
    await _startup_db_and_seed()
    try:
        from specs.flows.scheduler import start_local_ticker

        start_local_ticker()
    except Exception:  # noqa: BLE001
        pass
    async with control_mcp.session_manager.run():
        yield


app = FastAPI(
    title="AM Test Agent",
    version="1.0.0",
    description="Unified test agent — API load (k6), UI (Playwright), mixed suites, OpenAPI, Grafana, MCP control",
    root_path=settings.root_path.rstrip("/") if settings.root_path else "",
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
    lifespan=_app_lifespan,
    # Mount("/mcp") would 307 → /mcp/ and drop ROOT_PATH (/qa), stealing traffic to am-mcp-server.
    redirect_slashes=False,
)

_STATIC_DIR = portal_static_dir()
if _STATIC_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")
app.include_router(platform_router)
app.include_router(flows_router)
app.include_router(data_gen_router)
# Flutter web on another origin (e.g. localhost:8151 → :8150) needs CORS.
# Cluster traffic is same-origin via Traefik; local allow-list is for portal dev.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:8151",
        "http://127.0.0.1:8151",
        "http://localhost:8152",
        "http://127.0.0.1:8152",
        "http://localhost:8150",
        "http://127.0.0.1:8150",
    ],
    allow_origin_regex=r"https?://(localhost|127\.0\.0\.1)(:\d+)?",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(AclMiddleware)
mount_mcp(app)


class _FlutterNoCacheMiddleware:
    """Avoid CDN/browser serving stale Flutter SPA shells after deploys."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path") or ""
        # Traefik may forward /spt-poc/ui/... (full path) or /ui/... (stripped).
        no_cache = "/ui" in path and (
            path.endswith(".js")
            or path.endswith(".html")
            or path.rstrip("/").endswith("/ui")
            or path.endswith("/")
        )

        async def send_wrapper(message: Any) -> None:
            if no_cache and message["type"] == "http.response.start":
                headers = [
                    (k, v)
                    for k, v in message.get("headers", [])
                    if k.lower() not in (b"cache-control", b"expires", b"pragma")
                ]
                headers.append(
                    (b"cache-control", b"no-cache, no-store, must-revalidate")
                )
                headers.append((b"pragma", b"no-cache"))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_wrapper if no_cache else send)


class _FlutterSpaFallbackMiddleware:
    """Serve index.html for Flutter deep links (/ui/callback, /ui/login, …).

    Starlette StaticFiles(html=True) only indexes directories; OIDC callbacks
    otherwise fall through as JSON {"detail":"Not Found"}.
    """

    _ASSET_SUFFIXES = (
        ".js",
        ".css",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".svg",
        ".ico",
        ".woff",
        ".woff2",
        ".ttf",
        ".map",
        ".json",
        ".txt",
        ".wasm",
    )

    def __init__(self, app: Any, flutter_dir: Any) -> None:
        self.app = app
        self.index_path = Path(flutter_dir) / "index.html"

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http" or not self.index_path.is_file():
            await self.app(scope, receive, send)
            return

        path = scope.get("path") or ""
        under_ui = path == "/ui" or path.startswith("/ui/")
        if not under_ui or path.endswith(self._ASSET_SUFFIXES):
            await self.app(scope, receive, send)
            return

        status_holder: dict[str, int | None] = {"code": None}
        start_message: dict[str, Any] | None = None
        body_messages: list[dict[str, Any]] = []

        async def send_wrapper(message: Any) -> None:
            nonlocal start_message
            if message["type"] == "http.response.start":
                status_holder["code"] = int(message.get("status") or 0)
                if status_holder["code"] == 404:
                    start_message = message
                    return
                await send(message)
                return
            if status_holder["code"] == 404:
                body_messages.append(message)
                if message.get("more_body"):
                    return
                from starlette.responses import FileResponse

                response = FileResponse(self.index_path)
                await response(scope, receive, send)
                return
            await send(message)

        await self.app(scope, receive, send_wrapper)


_FLUTTER_DIR = portal_flutter_web_dir() if settings.spt_portal_flutter else None
if _FLUTTER_DIR is not None:
    # Outer → inner: no-cache wraps SPA fallback wraps StaticFiles.
    app.add_middleware(_FlutterSpaFallbackMiddleware, flutter_dir=_FLUTTER_DIR)
    app.add_middleware(_FlutterNoCacheMiddleware)
    app.mount(
        "/ui",
        StaticFiles(directory=str(_FLUTTER_DIR), html=True),
        name="flutter_ui",
    )

_DOWNLOAD_DIR = portal_download_dir()
if _DOWNLOAD_DIR is not None:
    app.mount(
        "/download",
        StaticFiles(directory=str(_DOWNLOAD_DIR), html=True),
        name="portal_download",
    )


@app.get("/", include_in_schema=False)
async def root() -> RedirectResponse:
    prefix = settings.root_path.rstrip("/") if settings.root_path else ""
    return RedirectResponse(url=f"{prefix}/ui")


@app.get("/download", include_in_schema=False)
async def download_landing():
    """Get QA Portal — version + Windows Setup + open web."""
    if _DOWNLOAD_DIR is not None:
        prefix = settings.root_path.rstrip("/") if settings.root_path else ""
        return RedirectResponse(url=f"{prefix}/download/")
    return HTMLResponse(
        "<!doctype html><html><head><meta charset=utf-8><title>Download unavailable</title></head>"
        "<body style='font-family:system-ui;margin:2rem'>"
        "<h1>Download page missing</h1>"
        "<p><code>qa-portal-ui/download/index.html</code> is not in this image.</p>"
        "</body></html>",
        status_code=503,
    )


@app.get("/ui", include_in_schema=False)
async def dashboard_ui():
    # Flutter StaticFiles is mounted at /ui when enabled + build present.
    if settings.spt_portal_flutter:
        if flutter_portal_available():
            prefix = settings.root_path.rstrip("/") if settings.root_path else ""
            return RedirectResponse(url=f"{prefix}/ui/")
        # Cluster/flag on: never fall back to legacy HTML — surface a clear error.
        return HTMLResponse(
            "<!doctype html><html><head><meta charset=utf-8><title>Portal unavailable</title></head>"
            "<body style='font-family:system-ui;margin:2rem'>"
            "<h1>Flutter portal not baked</h1>"
            "<p>SPT_PORTAL_FLUTTER is enabled but <code>qa-portal-ui/build/web</code> "
            "(or SPT_PORTAL_FLUTTER_DIR) is missing from this image.</p>"
            "<p>Rebuild am-qa-agents with a successful Flutter portal bake.</p>"
            "<p><a href='../api/portal/mode'>/api/portal/mode</a></p>"
            "</body></html>",
            status_code=503,
        )
    return HTMLResponse(render_portal())


@app.get("/api/portal/mode", include_in_schema=False)
async def portal_mode() -> dict[str, Any]:
    available = flutter_portal_available()
    dl = portal_download_dir()
    setup = None
    if dl is not None:
        cand = dl / "desktop" / "QAPortal-win-Setup.exe"
        if cand.is_file():
            setup = str(cand)
    return {
        "flutter_enabled": bool(settings.spt_portal_flutter),
        "flutter_available": available,
        "flutter_dir": str(portal_flutter_web_dir() or ""),
        "legacy_fallback": bool(not settings.spt_portal_flutter),
        "download_available": dl is not None,
        "download_dir": str(dl or ""),
        "windows_setup_available": setup is not None,
        "ok": bool(available) if settings.spt_portal_flutter else True,
    }


@app.get("/api/portal/desktop-release", include_in_schema=False)
async def portal_desktop_release() -> dict[str, Any]:
    path = desktop_release_path()
    if path is None:
        raise HTTPException(status_code=404, detail="desktop-release.json not found")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=500, detail=f"invalid desktop-release.json: {exc}") from exc
    if not isinstance(data, dict):
        raise HTTPException(status_code=500, detail="desktop-release.json must be an object")
    dl = portal_download_dir()
    setup_ok = False
    if dl is not None:
        setup_ok = (dl / "desktop" / "QAPortal-win-Setup.exe").is_file()
    data = {**data, "windowsSetupAvailable": setup_ok}
    return data


# ---------------------------------------------------------------------------
# QA Portal OIDC authorization-code exchange (public client + PKCE)
# ---------------------------------------------------------------------------
import os as _os


@app.post("/api/v1/auth/callback")
async def qa_portal_auth_callback(request: Request) -> dict:
    """Exchange a one-time Keycloak code using its browser PKCE verifier."""
    import httpx as _httpx
    from specs.security.identity_client import jwt_claims as _jwt_claims

    body = await request.json()
    code: str = body.get("code", "")
    code_verifier: str = body.get("code_verifier", "")
    raw_state: str = body.get("state", "/ui-flows")
    state = (
        raw_state
        if isinstance(raw_state, str)
        and raw_state.startswith("/")
        and not raw_state.startswith("//")
        else "/ui-flows"
    )

    if not code:
        raise HTTPException(status_code=400, detail="Missing authorization code")
    if not isinstance(code_verifier, str) or not 43 <= len(code_verifier) <= 128:
        raise HTTPException(status_code=400, detail="Invalid PKCE verifier")

    keycloak_url = _os.environ.get("KEYCLOAK_URL", "https://auth.asrax.in")
    realm = _os.environ.get("KEYCLOAK_REALM", "am-qa-agents-dev")
    client_id = _os.environ.get("KEYCLOAK_QA_CLIENT_ID", "am-qa-portal-client")
    configured_redirect = _os.environ.get(
        "KEYCLOAK_QA_REDIRECT_URI", "https://am-dev.asrax.in/qa/ui/callback"
    )
    # Must match the redirect_uri used in the browser authorize request.
    allowed_redirects = {
        configured_redirect,
        "http://localhost:8151/callback",
        "http://127.0.0.1:8151/callback",
        "https://am-dev.asrax.in/qa/ui/callback",
    }
    requested_redirect = body.get("redirect_uri")
    redirect_uri = (
        requested_redirect
        if isinstance(requested_redirect, str)
        and requested_redirect in allowed_redirects
        else configured_redirect
    )

    token_url = (
        f"{keycloak_url.rstrip('/')}/realms/{realm}/protocol/openid-connect/token"
    )

    try:
        async with _httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                token_url,
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": redirect_uri,
                    "client_id": client_id,
                    "code_verifier": code_verifier,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            if resp.status_code >= 400:
                raise HTTPException(
                    status_code=401,
                    detail="Keycloak authorization-code exchange failed",
                )
            token_data: dict = resp.json()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=502, detail=f"Identity provider unreachable: {exc}"
        ) from exc

    access_token: str = token_data.get("access_token", "")
    claims = _jwt_claims(access_token) if access_token else {}

    from ui_evidence.api.portal_access import (
        QA_PORTAL_ACCESS_ROLES,
        authorize_portal_access,
        parse_email_allowlist,
    )

    raw_roles = list(claims.get("realm_access", {}).get("roles", []) or []) + [
        r
        for res in claims.get("resource_access", {}).values()
        for r in res.get("roles", [])
    ]
    try:
        roles = authorize_portal_access(
            email=claims.get("email"),
            token_roles=raw_roles,
            required_roles=QA_PORTAL_ACCESS_ROLES,
            email_allowlist=parse_email_allowlist(
                _os.environ.get(
                    "QA_PORTAL_ALLOWED_EMAILS",
                    "",
                )
            ),
            session_roles_on_allowlist=["access-qa-portal", "qa_operator"],
        )
    except ValueError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    email_val = claims.get("email")
    user = {
        "username": claims.get("preferred_username")
        or claims.get("name")
        or (email_val.split("@")[0] if email_val else claims.get("sub", "qa-operator")),
        "email": email_val,
        "roles": roles,
    }

    return {
        "access_token": access_token,
        "token_type": token_data.get("token_type", "Bearer"),
        "expires_in": token_data.get("expires_in", 3600),
        "state": state,
        "user": user,
    }


# One-time AM→QA handoff codes (Modern UI mints, portal redeems). In-process only.
_CENTRAL_HANDOFFS: dict[str, tuple[str, float]] = {}


def _validated_dev_identity(access_token: str) -> dict[str, Any]:
    """Validate an AM Dev bearer with its issuer before accepting a handoff."""
    import time as _time
    from specs.security.identity_client import jwt_claims as _jwt_claims

    claims = _jwt_claims(access_token)
    issuer = _os.environ.get(
        "KEYCLOAK_CENTRAL_ISSUER", "https://auth.asrax.in/realms/am-dev-realm"
    )
    if claims.get("iss") != issuer or not isinstance(claims.get("exp"), (int, float)) or claims["exp"] <= _time.time():
        raise HTTPException(status_code=401, detail="Invalid AM Dev access token")
    return _verify_central_token_with_keycloak(access_token, issuer, claims)


def _purge_expired_handoffs(now: float) -> None:
    expired = [k for k, (_, exp) in _CENTRAL_HANDOFFS.items() if exp <= now]
    for key in expired:
        _CENTRAL_HANDOFFS.pop(key, None)


def _verify_central_token_with_keycloak(
    access_token: str, issuer: str, token_claims: dict[str, Any]
) -> dict[str, Any]:
    """Ask the trusted issuer to validate a bearer token before open dev access."""
    request = urllib.request.Request(
        f"{issuer.rstrip('/')}/protocol/openid-connect/userinfo",
        headers={
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/json",
            # Keycloak's WAF blocks urllib's default Python User-Agent.
            "User-Agent": "am-platform-security/1.0",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            identity = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        raise HTTPException(
            status_code=401,
            detail="AM access token could not be validated by Keycloak",
        ) from exc

    if not isinstance(identity, dict) or not identity.get("sub"):
        raise HTTPException(status_code=401, detail="Invalid AM access token")
    if identity["sub"] != token_claims.get("sub"):
        raise HTTPException(status_code=401, detail="AM token identity mismatch")
    return identity


def _build_central_session(access_token: str, state: str) -> dict:
    import time as _time

    from specs.security.identity_client import jwt_claims as _jwt_claims
    from ui_evidence.api.portal_access import (
        QA_PORTAL_ACCESS_ROLES,
        authorize_portal_access,
        parse_email_allowlist,
    )

    claims = _jwt_claims(access_token)
    if not claims:
        raise HTTPException(status_code=401, detail="Invalid AM access token")

    trusted_issuers = {
        _os.environ.get(
            "KEYCLOAK_CENTRAL_ISSUER",
            "https://auth.asrax.in/realms/am-dev-realm",
        ),
        _os.environ.get(
            "KEYCLOAK_ISSUER",
            "https://auth.asrax.in/realms/am-qa-agents-dev",
        ),
        "https://auth.asrax.in/realms/am-dev-realm",
        "https://auth.asrax.in/realms/am-qa-agents-dev",
    }
    if claims.get("iss") not in trusted_issuers:
        raise HTTPException(status_code=401, detail="Untrusted token issuer")

    exp = claims.get("exp")
    if isinstance(exp, (int, float)) and exp < _time.time():
        raise HTTPException(status_code=401, detail="AM access token expired")

    raw_roles = list(claims.get("realm_access", {}).get("roles", []) or []) + [
        r
        for res in claims.get("resource_access", {}).values()
        for r in res.get("roles", [])
    ]
    allow_any_central_user = _os.environ.get(
        "QA_PORTAL_ALLOW_ANY_CENTRAL_USER", ""
    ).strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    verified_identity: dict[str, Any] = {}
    if allow_any_central_user:
        verified_identity = _verify_central_token_with_keycloak(
            access_token, str(claims["iss"]), claims
        )
        # Dev QA portal access is open to any authenticated user from a trusted
        # AM issuer. Keep the frontend's operator gate consistent with the API.
        roles = list(dict.fromkeys([*raw_roles, "access-qa-portal", "qa_operator"]))
    else:
        try:
            roles = authorize_portal_access(
                email=claims.get("email"),
                token_roles=raw_roles,
                required_roles=QA_PORTAL_ACCESS_ROLES,
                email_allowlist=parse_email_allowlist(
                    _os.environ.get("QA_PORTAL_ALLOWED_EMAILS", "")
                ),
                session_roles_on_allowlist=["access-qa-portal", "qa_operator"],
            )
        except ValueError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    email_val = verified_identity.get("email") or claims.get("email")
    user = {
        "username": verified_identity.get("preferred_username")
        or claims.get("preferred_username")
        or claims.get("name")
        or (email_val.split("@")[0] if email_val else claims.get("sub", "qa-operator")),
        "email": email_val,
        "roles": roles,
    }
    return {
        "access_token": access_token,
        "token_type": "Bearer",
        "expires_in": max(0, int(exp - _time.time()))
        if isinstance(exp, (int, float))
        else 3600,
        "state": state,
        "user": user,
    }


async def _build_provisioned_central_session(access_token: str, state: str) -> dict:
    """Open a portal session only after the AM user exists in the QA realm."""
    import time as _time

    from specs.security.identity_client import jwt_claims as _jwt_claims
    import httpx

    from specs.security.qa_realm_provisioner import (
        QARealmIdentityConflict,
        QARealmProvisioningError,
        ensure_qa_realm_user,
    )

    identity = _validated_dev_identity(access_token)
    try:
        qa_user = await ensure_qa_realm_user(identity)
    except QARealmIdentityConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except QARealmProvisioningError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except httpx.RequestError as exc:
        raise HTTPException(
            status_code=503, detail="QA realm is temporarily unavailable"
        ) from exc

    claims = _jwt_claims(access_token)
    import logging

    logging.getLogger(__name__).info(
        "qa_portal_login qa_user_id=%s am_dev_subject=%s email=%s",
        qa_user.user_id,
        identity["sub"],
        qa_user.email,
    )
    return {
        "access_token": access_token,
        "token_type": "Bearer",
        "expires_in": max(0, int(claims["exp"] - _time.time())),
        "state": state,
        "user": {
            "username": identity.get("preferred_username") or qa_user.email,
            "email": qa_user.email,
            "roles": qa_user.roles,
        },
    }


@app.post("/api/v1/auth/central-handoff-mint")
async def qa_portal_central_handoff_mint(request: Request) -> dict:
    """Mint a short-lived one-time code for cross-origin AM→QA handoff."""
    import secrets as _secrets
    import time as _time

    body = await request.json()
    access_token = body.get("access_token") or body.get("token") or ""
    if not isinstance(access_token, str) or not access_token.strip():
        raise HTTPException(status_code=400, detail="Missing AM access token")
    access_token = access_token.strip()
    # Portal roles are verified against the QA realm when this code is redeemed.
    _validated_dev_identity(access_token)

    now = _time.time()
    _purge_expired_handoffs(now)
    code = _secrets.token_urlsafe(24)
    _CENTRAL_HANDOFFS[code] = (access_token, now + 120.0)
    return {"handoff": code, "expires_in": 120}


@app.post("/api/v1/auth/linked-session")
async def qa_portal_linked_session(request: Request) -> dict:
    """Complete AM Apps login for the same user already brokered into QA."""
    import time as _time
    from specs.security.identity_client import jwt_claims as _jwt_claims
    from ui_evidence.api.portal_access import QA_PORTAL_ACCESS_ROLES, authorize_portal_access

    body = await request.json()
    qa_token = body.get("qa_access_token") or ""
    if not isinstance(qa_token, str) or not qa_token:
        raise HTTPException(status_code=400, detail="Missing QA realm session")
    qa_claims = _jwt_claims(qa_token)
    qa_issuer = _os.environ.get(
        "KEYCLOAK_ISSUER", "https://auth.asrax.in/realms/am-qa-agents-dev"
    )
    if qa_claims.get("iss") != qa_issuer or not isinstance(qa_claims.get("exp"), (int, float)) or qa_claims["exp"] <= _time.time():
        raise HTTPException(status_code=401, detail="Invalid QA realm session")
    qa_identity = _verify_central_token_with_keycloak(qa_token, qa_issuer, qa_claims)

    handoff = body.get("handoff")
    if isinstance(handoff, str) and handoff:
        _purge_expired_handoffs(_time.time())
        entry = _CENTRAL_HANDOFFS.pop(handoff, None)
        if entry is None:
            raise HTTPException(status_code=401, detail="Invalid or expired AM handoff")
        am_token = entry[0]
    else:
        am_token = body.get("access_token") or ""
    if not isinstance(am_token, str) or not am_token:
        raise HTTPException(status_code=400, detail="Missing AM Apps session")
    am_identity = _validated_dev_identity(am_token)

    qa_email = str(qa_identity.get("email") or "").strip().casefold()
    am_email = str(am_identity.get("email") or "").strip().casefold()
    if not qa_email or qa_email != am_email or am_identity.get("email_verified") is False or qa_identity.get("email_verified") is False:
        raise HTTPException(status_code=403, detail="AM Apps and QA realm accounts do not match")

    raw_roles = list(qa_claims.get("realm_access", {}).get("roles", []) or []) + [
        role
        for resource in qa_claims.get("resource_access", {}).values()
        for role in resource.get("roles", [])
    ]
    try:
        roles = authorize_portal_access(
            email=qa_email,
            token_roles=raw_roles,
            required_roles=QA_PORTAL_ACCESS_ROLES,
            email_allowlist=(),
            session_roles_on_allowlist=(),
        )
    except ValueError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return {
        "access_token": qa_token,
        "token_type": "Bearer",
        "expires_in": max(0, int(qa_claims["exp"] - _time.time())),
        "state": "/ui-flows",
        "user": {
            "username": qa_identity.get("preferred_username") or qa_email,
            "email": qa_email,
            "roles": roles,
        },
    }


async def _exchange_identity_handoff(code: str) -> str:
    """Exchange a handoff code minted by am-identity when not present locally."""
    import httpx as _httpx
    from urllib.parse import urlsplit as _urlsplit

    identity_base = _os.environ.get("AM_IDENTITY_URL", "").strip().rstrip("/")
    if not identity_base:
        central_login = _os.environ.get("CENTRAL_LOGIN_URL", "").strip()
        if central_login:
            parts = _urlsplit(central_login)
            if parts.scheme and parts.netloc:
                identity_base = f"{parts.scheme}://{parts.netloc}/identity"
    if not identity_base:
        return ""
    try:
        async with _httpx.AsyncClient(
            timeout=10,
            headers={
                "User-Agent": "Mozilla/5.0 (compatible; am-qa-portal/1.0; +https://asrax.in)"
            },
        ) as http:
            resp = await http.post(
                f"{identity_base}/auth/handoff/exchange",
                json={"code": code},
            )
        if resp.status_code != 200:
            return ""
        token = resp.json().get("access_token")
        return token.strip() if isinstance(token, str) else ""
    except Exception:
        return ""


@app.post("/api/v1/auth/central-session")
async def qa_portal_central_session(request: Request) -> dict:
    """Accept an AM Central token (or one-time handoff code) and open a QA session."""
    import time as _time

    body = await request.json()
    raw_state: str = body.get("state", "/ui-flows")
    state = (
        raw_state
        if isinstance(raw_state, str)
        and raw_state.startswith("/")
        and not raw_state.startswith("//")
        else "/ui-flows"
    )

    handoff = body.get("handoff")
    access_token = body.get("access_token") or body.get("token") or ""
    if isinstance(handoff, str) and handoff.strip():
        code = handoff.strip()
        now = _time.time()
        _purge_expired_handoffs(now)
        entry = _CENTRAL_HANDOFFS.pop(code, None)
        if entry is not None:
            access_token, _ = entry
        else:
            access_token = await _exchange_identity_handoff(code)
            if not access_token:
                raise HTTPException(
                    status_code=401, detail="Invalid or expired AM handoff code"
                )
    elif isinstance(access_token, str) and access_token.strip():
        access_token = access_token.strip()
    else:
        raise HTTPException(status_code=400, detail="Missing AM access token")

    if _os.environ.get("QA_PORTAL_PROVISIONING_ENABLED", "").strip().lower() in {
        "1", "true", "yes", "on"
    }:
        return await _build_provisioned_central_session(access_token, state)
    return _build_central_session(access_token, state)


@app.get("/api/runs")
async def api_list_runs(
    service: str | None = None,
    environment: str | None = None,
    status: str | None = None,
    config_name: str | None = None,
    config_id: str | None = None,
    run_id: str | None = None,
    test_type: str | None = None,
    triggered_by: str | None = None,
    suite: str | None = None,
    api_pack: str | None = None,
    q: str | None = None,
    started_from: str | None = Query(None, alias="from"),
    started_to: str | None = Query(None, alias="to"),
    limit: int = Query(10, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> dict:
    runs, total = await asyncio.to_thread(
        list_runs,
        limit=limit,
        offset=offset,
        service=service,
        environment=environment,
        status=status,
        config_name=config_name,
        config_id=config_id,
        run_id=run_id,
        test_type=test_type,
        triggered_by=triggered_by,
        suite=suite,
        api_pack=api_pack,
        q=q,
        started_from=started_from,
        started_to=started_to,
    )
    return {
        "runs": [slim_run_for_list(r) for r in runs],
        "count": len(runs),
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@app.get("/api/runs/compare")
async def api_compare_runs(
    a: str = Query(..., description="Baseline run id"),
    b: str = Query(..., description="Compare run id"),
) -> dict:
    result = compare_runs(a, b)
    if not result.get("ok"):
        raise HTTPException(status_code=404, detail=result)
    return result


@app.get("/api/runs/{run_id}")
async def api_get_run(run_id: str) -> dict:
    row = await asyncio.to_thread(get_run, run_id)
    if not row:
        raise HTTPException(status_code=404, detail="Run not found")
    # Always rebuild so UID/vars track current GRAFANA_* settings (old runs
    # may still point at legacy k6-load-testing).
    row["grafana_url"] = grafana_run_url(
        service=row.get("service"),
        environment=row.get("environment"),
        started_at=row.get("started_at"),
        finished_at=row.get("finished_at"),
        run_id=run_id,
    )
    row["grafana_embed_url"] = grafana_embed_url(
        service=row.get("service"),
        environment=row.get("environment"),
        started_at=row.get("started_at"),
        finished_at=row.get("finished_at"),
        run_id=run_id,
    )
    try:
        from specs.observability.run_correlation import attach_obs_to_row

        attach_obs_to_row(row)
    except Exception:  # noqa: BLE001
        pass
    try:
        from specs.observability.grafana_direct import ensure_run_evidence

        await ensure_run_evidence(row)
    except Exception:  # noqa: BLE001
        pass
    if row.get("api_pass_count") is None or row.get("api_fail_count") is None:
        counts = api_outcome_counts(row.get("api_summary"))
        row.setdefault("api_pass_count", counts["api_pass_count"])
        row.setdefault("api_fail_count", counts["api_fail_count"])
        if not row.get("api_count"):
            row["api_count"] = counts["api_count"]
    return row


@app.post("/api/runs/{run_id}/progress")
async def api_run_progress(
    run_id: str, body: dict[str, Any] = Body(default_factory=dict)
) -> dict:
    """Lightweight callback from k6 for live UI progress (file-backed, reload-safe)."""
    body = body or {}
    result = await asyncio.to_thread(
        increment_run_progress,
        run_id,
        event=str(body.get("event") or "tick"),
        total=body.get("total"),
        api_count=body.get("api_count"),
        vu=body.get("vu"),
        api_id=body.get("api_id"),
    )
    if not result:
        return {"ok": False, "reason": "missing"}
    return result


_sample_locks: dict[str, asyncio.Lock] = {}


def _sample_lock(run_id: str) -> asyncio.Lock:
    lock = _sample_locks.get(run_id)
    if lock is None:
        lock = asyncio.Lock()
        _sample_locks[run_id] = lock
    return lock


@app.post("/api/runs/{run_id}/sample")
async def api_run_sample(
    run_id: str, body: dict[str, Any] = Body(default_factory=dict)
) -> dict:
    """Receive one request/response sample from a k6 VU (per-call traces for inspector)."""
    row = await asyncio.to_thread(get_run, run_id)
    if not row:
        return {"ok": False, "reason": "missing"}
    if not body.get("api_id"):
        return {"ok": False, "reason": "no_api_id"}
    art_dir = Path(settings.data_dir) / "artifacts" / run_id
    art_dir.mkdir(parents=True, exist_ok=True)
    path = art_dir / "traces.json"
    async with _sample_lock(run_id):
        def _record_sample() -> dict[str, Any]:
            traces: list[dict[str, Any]] = []
            if path.is_file():
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                    if isinstance(data, list):
                        traces = data
                except Exception:
                    traces = []
            if len(traces) >= settings.trace_max_calls:
                return {
                    "ok": True,
                    "api_id": str(body.get("api_id")),
                    "count": len(traces),
                    "truncated": True,
                }
            aid = str(body.get("api_id"))
            sample = dict(body)
            # Server assigns monotonic call_index (k6 VUs have separate JS heaps)
            sample["call_index"] = len(traces) + 1
            traces.append(sample)
            path.write_text(json.dumps(traces, indent=2, default=str), encoding="utf-8")
            # Reflect latest HTTP status into live api_summary when present
            api_summary = list(row.get("api_summary") or [])
            for api_row in api_summary:
                if str(api_row.get("api_id")) == aid:
                    api_row["status"] = (sample.get("response") or {}).get("status")
                    api_row["trace_available"] = True
                    if sample.get("timings"):
                        api_row["duration_ms"] = (sample.get("timings") or {}).get(
                            "duration_ms"
                        )
                    break
            if api_summary:
                update_run(run_id, {"api_summary": api_summary})
            return {"ok": True, "api_id": aid, "count": len(traces)}

        return await asyncio.to_thread(_record_sample)


@app.get("/api/runs/{run_id}/apis")
async def api_run_apis(
    run_id: str,
    failed_only: bool = False,
    q: str | None = None,
    limit: int = Query(500, le=1000),
    offset: int = 0,
) -> dict:
    row = await asyncio.to_thread(get_run, run_id)
    if not row:
        raise HTTPException(status_code=404, detail="Run not found")
    apis = await asyncio.to_thread(get_run_api_index, run_id) or row.get("api_summary") or []
    filtered, total = filter_api_index(
        apis, failed_only=failed_only, q=q, limit=limit, offset=offset
    )
    return {"run_id": run_id, "apis": filtered, "count": len(filtered), "total": total}


@app.get("/api/runs/{run_id}/traces")
async def api_run_traces(
    run_id: str,
    failed_only: bool = False,
    api_id: str | None = None,
    limit: int = Query(500, le=1000),
    offset: int = 0,
) -> dict:
    row = await asyncio.to_thread(get_run, run_id)
    if not row:
        raise HTTPException(status_code=404, detail="Run not found")
    traces, total = await asyncio.to_thread(
        list_run_traces,
        run_id,
        api_id=api_id,
        failed_only=failed_only,
        limit=limit,
        offset=offset,
    )
    return {"run_id": run_id, "traces": traces, "count": len(traces), "total": total}


@app.get("/api/runs/{run_id}/obs-logs")
async def api_run_obs_logs(
    run_id: str,
    limit: int = Query(100, le=500),
) -> dict:
    """Platform logs (Grafana/Loki) keyed by run trace_id / correlation_id."""
    row = await asyncio.to_thread(get_run, run_id)
    if not row:
        raise HTTPException(status_code=404, detail="Run not found")
    from specs.observability.obs_logs import fetch_obs_logs

    out = await fetch_obs_logs(
        trace_id=row.get("trace_id"),
        correlation_id=row.get("correlation_id"),
        started_at=row.get("started_at"),
        finished_at=row.get("finished_at"),
        limit=limit,
        service=row.get("service"),
        environment=row.get("environment"),
    )
    out["run_id"] = run_id
    return out


@app.get("/api/runs/{run_id}/traces/{index}")
async def api_run_trace_at_index(run_id: str, index: int) -> dict:
    row = await asyncio.to_thread(get_run, run_id)
    if not row:
        raise HTTPException(status_code=404, detail="Run not found")
    trace = get_run_trace_at(run_id, index, redact=True)
    if not trace:
        raise HTTPException(status_code=404, detail="Trace not found")
    return {"run_id": run_id, "index": index, "trace": trace}


@app.get("/api/runs/{run_id}/apis/{api_id}/trace")
async def api_run_api_trace(run_id: str, api_id: str) -> dict:
    row = await asyncio.to_thread(get_run, run_id)
    if not row:
        raise HTTPException(status_code=404, detail="Run not found")
    trace = get_run_trace(run_id, api_id, redact=True)
    if not trace:
        raise HTTPException(status_code=404, detail="Trace not found for this API")
    return {"run_id": run_id, "api_id": api_id, "trace": trace}


@app.post("/api/runs/{run_id}/apis/{api_id}/save-payload")
async def api_save_payload_from_run(
    run_id: str, api_id: str, body: SavePayloadRequest | None = None
) -> dict:
    row = await asyncio.to_thread(get_run, run_id)
    if not row:
        raise HTTPException(status_code=404, detail="Run not found")
    name = (body.name if body else None) or "default"
    service = (body.service if body else None) or row.get("service")
    try:
        saved = save_from_trace(run_id, api_id, name=name, service=service)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return saved


@app.get("/api/payloads")
async def api_list_payloads(
    service: str | None = None,
    api_id: str | None = None,
) -> dict:
    rows = list_payloads(service=service, api_id=api_id)
    return {"payloads": rows, "count": len(rows)}


@app.get("/api/payloads/{service}/{api_id}")
async def api_list_payloads_for_api(service: str, api_id: str) -> dict:
    rows = list_payloads(service=service, api_id=api_id)
    return {"service": service, "api_id": api_id, "payloads": rows, "count": len(rows)}


@app.get("/api/payloads/{service}/{api_id}/{name}")
async def api_get_payload(
    service: str,
    api_id: str,
    name: str,
    version: int | None = None,
) -> dict:
    row = get_payload(service, api_id, name, version)
    if not row:
        raise HTTPException(status_code=404, detail="Payload not found")
    return row


@app.post("/api/payloads")
async def api_create_payload(body: PayloadCreateRequest) -> dict:
    saved = save_payload(
        {
            "service": body.service,
            "api_id": body.api_id,
            "name": body.name,
            "request": body.request,
            "response": body.response,
            "meta": body.meta,
            "source_run_id": body.source_run_id,
        },
        bump=body.bump,
    )
    payload_set = None
    if body.into_set:
        payload_set = upsert_api_in_payload_set(
            body.service,
            body.api_id,
            version=body.set_version,
            request=body.request,
            response=body.response,
            meta=body.meta,
            name=body.name,
            bump_set=body.bump_set,
        )
    return {"payload": saved, "payload_set": payload_set}


@app.get("/api/payload-sets")
async def api_list_payload_sets(service: str = Query(...)) -> dict:
    return list_payload_sets(service)


@app.get("/api/payload-sets/{service}")
async def api_list_payload_sets_path(service: str) -> dict:
    return list_payload_sets(service)


@app.get("/api/payload-sets/{service}/{version}")
async def api_get_payload_set(service: str, version: int) -> dict:
    row = get_payload_set(service, version)
    if not row:
        raise HTTPException(status_code=404, detail="Payload set not found")
    return row


@app.get("/api/payload-sets/{service}/{version}/export.zip")
async def api_export_payload_set_zip(service: str, version: int):
    """Download payload set as deflated zip (payload.json) — smaller than raw JSON."""
    from fastapi.responses import Response as ZipResponse

    from specs.payloads.zip_codec import pack_zip

    row = get_payload_set(service, version)
    if not row:
        raise HTTPException(status_code=404, detail="Payload set not found")
    blob = pack_zip(
        {
            "format": "am-specs-dataset",
            "service": service,
            "payload_set": row,
            "label": row.get("label"),
        }
    )
    fname = f"{service}-payload-v{version}.zip"
    return ZipResponse(
        content=blob,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@app.post("/api/payload-sets")
async def api_create_payload_set(body: PayloadSetCreateRequest) -> dict:
    return create_payload_set(
        body.service,
        label=body.label,
        clone_from=body.clone_from,
        make_active=body.make_active,
        empty=bool(getattr(body, "empty", False)),
    )


@app.post("/api/payload-sets/{service}/ensure")
async def api_ensure_payload_set(service: str, label: str = "working") -> dict:
    return ensure_payload_set(service, label=label)


@app.post("/api/payload-sets/{service}/{version}/activate")
async def api_activate_payload_set(service: str, version: int) -> dict:
    try:
        return set_active_payload_set(service, version)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.put("/api/payload-sets/{service}/apis/{api_id}")
async def api_upsert_payload_set_api(
    service: str,
    api_id: str,
    body: PayloadSetUpsertApiRequest,
) -> dict:
    try:
        return upsert_api_in_payload_set(
            service,
            api_id,
            version=body.version,
            request=body.request,
            response=body.response,
            meta=body.meta,
            name=body.name,
            bump_set=body.bump_set,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.delete("/api/payload-sets/{service}/{version}/apis")
async def api_remove_payload_set_apis(
    service: str,
    version: int,
    body: PayloadSetRemoveApisRequest,
) -> dict:
    if not body.api_ids:
        raise HTTPException(status_code=400, detail="api_ids required")
    try:
        return remove_apis_from_payload_set(service, version, list(body.api_ids))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.delete("/api/payload-sets/{service}/{version}")
async def api_delete_payload_set(service: str, version: int) -> dict:
    try:
        return delete_payload_set(service, version)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.delete("/api/payloads/{service}/{api_id}/{name}/{version}")
async def api_delete_payload(
    service: str, api_id: str, name: str, version: int
) -> dict:
    if not delete_payload(service, api_id, name, version):
        raise HTTPException(status_code=404, detail="Payload not found")
    return {
        "deleted": True,
        "service": service,
        "api_id": api_id,
        "name": name,
        "version": version,
    }


@app.post("/api/runs/execute")
async def api_execute_run(body: RunExecuteRequest, request: Request) -> dict:
    caller = getattr(request.state, "spt_caller", None) or Caller(role="developer")
    idem = (request.headers.get("idempotency-key") or "").strip() or None
    return await execute_svc.execute_run(body, caller=caller, idempotency_key=idem)


@app.get("/api/runs/{run_id}/baseline")
async def api_run_baseline(run_id: str) -> dict:
    row = await asyncio.to_thread(get_run, run_id)
    if not row:
        raise HTTPException(status_code=404, detail="Run not found")
    prev = await asyncio.to_thread(
        previous_for_profile, str(row.get("config_id") or ""), exclude_run_id=run_id
    )
    if not prev:
        return {"ok": False, "message": "no previous run for profile"}
    cmp = await asyncio.to_thread(compare_runs, str(prev.get("id")), run_id)
    return {"ok": True, "previous": prev, "compare": cmp}


@app.post("/api/runs/{run_id}/stop")
async def api_stop_run(run_id: str) -> dict:
    row = await asyncio.to_thread(get_run, run_id)
    if not row:
        raise HTTPException(status_code=404, detail="Run not found")
    if row.get("status") != "running":
        return {"ok": True, "status": row.get("status"), "message": "already finished"}
    stop_result = process_registry.request_stop(run_id)
    update_run(
        run_id,
        {
            "status": "cancelled",
            "passed": False,
            "finished_at": datetime.now(timezone.utc).isoformat(),
            "error": "stopped by user",
            "live": {"phase": "cancelled", "message": "Stopped by user"},
        },
    )
    return {"ok": True, "status": "cancelled", "stop": stop_result}


def _list_profiles_payload(
    service: str | None = None,
    environment: str | None = None,
    audience: str | None = None,
) -> dict:
    configs = list_configs(service=service, environment=environment, audience=audience)
    if not configs:
        configs = [ensure_default_config()]
        configs = (
            list_configs(service=service, environment=environment, audience=audience)
            or configs
        )
    return {"configs": configs, "profiles": configs, "count": len(configs)}


@app.get("/api/configs")
async def api_list_configs(
    service: str | None = None,
    environment: str | None = None,
    audience: str | None = None,
) -> dict:
    return _list_profiles_payload(service, environment, audience)


@app.get("/api/profiles")
async def api_list_profiles(
    service: str | None = None,
    environment: str | None = None,
    audience: str | None = None,
) -> dict:
    return _list_profiles_payload(service, environment, audience)


@app.get("/api/profiles/default")
async def api_default_profile() -> dict:
    return ensure_default_config()


@app.get("/api/profiles/{config_id}")
async def api_get_profile(config_id: str) -> dict:
    row = get_config(config_id)
    if not row:
        raise HTTPException(status_code=404, detail="Profile not found")
    return row


@app.post("/api/profiles")
async def api_create_profile(body: TestConfigIn) -> dict:
    return save_config(config_from_request(body))


@app.put("/api/profiles/{config_id}")
async def api_update_profile(config_id: str, body: TestConfigUpdate) -> dict:
    return await api_update_config(config_id, body)


@app.delete("/api/profiles/{config_id}")
async def api_delete_profile(config_id: str) -> dict:
    if not delete_config(config_id):
        raise HTTPException(status_code=404, detail="Profile not found")
    return {"deleted": config_id}


@app.get("/api/configs/default")
async def api_default_config() -> dict:
    return ensure_default_config()


@app.get("/api/configs/{config_id}")
async def api_get_config(config_id: str) -> dict:
    row = get_config(config_id)
    if not row:
        raise HTTPException(status_code=404, detail="Config not found")
    return row


@app.post("/api/configs")
async def api_create_config(body: TestConfigIn) -> dict:
    return save_config(config_from_request(body))


@app.put("/api/configs/{config_id}")
async def api_update_config(config_id: str, body: TestConfigUpdate) -> dict:
    existing = get_config(config_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Config not found")
    patch = body.model_dump(exclude_unset=True)
    payloads_patch = None
    if body.payloads is not None:
        payloads_patch = body.payloads.model_dump(exclude_unset=True)
        patch.pop("payloads", None)
    scripts_patch = patch.pop("scripts", None)
    merged = {**existing, **patch}
    if payloads_patch is not None:
        existing_payloads = dict(existing.get("payloads") or {})
        # Nested merge for auth_env / bench_run so partial updates do not wipe keys
        if isinstance(payloads_patch.get("auth_env"), dict):
            payloads_patch["auth_env"] = {
                **(existing_payloads.get("auth_env") or {}),
                **payloads_patch["auth_env"],
            }
        if isinstance(payloads_patch.get("bench_run"), dict):
            payloads_patch["bench_run"] = {
                **(existing_payloads.get("bench_run") or {}),
                **payloads_patch["bench_run"],
            }
        merged["payloads"] = {**existing_payloads, **payloads_patch}
        if (
            "payload_set_version" in payloads_patch
            and payloads_patch["payload_set_version"] is not None
        ):
            merged["payload_set_version"] = payloads_patch["payload_set_version"]
    if "payload_set_version" in patch:
        merged["payload_set_version"] = patch["payload_set_version"]
        payloads = dict(merged.get("payloads") or {})
        payloads["payload_set_version"] = patch["payload_set_version"]
        merged["payloads"] = payloads
    if scripts_patch is not None:
        merged["scripts"] = {**existing.get("scripts", {}), **scripts_patch}
    merged["id"] = config_id
    return save_config(merged)


@app.delete("/api/configs/{config_id}")
async def api_delete_config(config_id: str) -> dict:
    if not delete_config(config_id):
        raise HTTPException(status_code=404, detail="Config not found")
    return {"deleted": config_id}


@app.post("/api/runs/{run_id}/save-config")
async def api_save_config_from_run(run_id: str, name: str | None = None) -> dict:
    run = get_run(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Run not found")
    snap = run.get("config_snapshot") or {}
    payloads = run.get("payloads_used") or snap.get("payloads") or {}
    cfg = save_config(
        {
            "name": name or f"from-run-{run_id[:8]}",
            "description": f"Saved from run {run_id}",
            "environment": run.get("environment") or settings.default_environment,
            "service": run.get("service") or settings.default_service or "",
            "test_type": run.get("test_type") or "k6",
            "run_profile": run.get("run_profile") or snap.get("run_profile") or "load",
            "audience": snap.get("audience") or "developer",
            "payload_set_version": snap.get("payload_set_version")
            or (
                payloads.get("payload_set_version")
                if isinstance(payloads, dict)
                else None
            ),
            "openapi_version": run.get("openapi_version"),
            "target_url": run.get("target_url"),
            "payloads": payloads,
            "scripts": snap.get("scripts") or {},
        }
    )
    return cfg


@app.get("/api/runs/{run_id}/export")
async def api_export_run(run_id: str) -> dict:
    row = await asyncio.to_thread(get_run, run_id)
    if not row:
        raise HTTPException(status_code=404, detail="Run not found")
    return row


@app.get("/api/ui-test/profiles")
async def api_ui_test_profiles() -> dict:
    """List ui-test-agent flows/suites with friendly labels + agent online status."""
    from specs.config import settings
    from specs.ui_bridge.ui_catalog_store import merge_catalog
    from specs.ui_bridge.ui_flow_catalog import build_ui_flow_catalog
    from specs.ui_bridge.ui_test_client import UiTestAgentError, list_profiles

    agent_url = (settings.ui_test_agent_url or "").rstrip("/") or None
    try:
        raw = await list_profiles()
        base = build_ui_flow_catalog(
            deterministic=list(raw.get("deterministic") or []),
            release_gate=list(raw.get("release_gate") or []),
            suites=list(raw.get("suites") or []),
            agent_online=True,
            agent_url=agent_url,
        )
    except UiTestAgentError as exc:
        base = build_ui_flow_catalog(
            agent_online=False,
            agent_url=agent_url,
            error=str(exc),
        )
    except Exception as exc:
        base = build_ui_flow_catalog(
            agent_online=False,
            agent_url=agent_url,
            error=f"ui-test-agent unreachable: {exc}",
        )
    return merge_catalog(base)


@app.post("/api/ui-test/flows")
async def api_ui_create_flow(body: UiFlowIn) -> dict:
    from specs.ui_bridge.ui_catalog_store import UiCatalogError, upsert_flow

    try:
        return upsert_flow(body.model_dump(), create=True)
    except UiCatalogError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.put("/api/ui-test/flows/{flow_id}")
async def api_ui_update_flow(flow_id: str, body: UiFlowUpdate) -> dict:
    from specs.ui_bridge.ui_catalog_store import UiCatalogError, upsert_flow

    patch = body.model_dump(exclude_unset=True)
    patch["id"] = flow_id
    try:
        return upsert_flow(patch, create=False)
    except UiCatalogError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/ui-test/flows/{flow_id}")
async def api_ui_delete_flow(flow_id: str, reset: bool = False) -> dict:
    from specs.ui_bridge.ui_catalog_store import UiCatalogError, delete_flow

    try:
        return delete_flow(flow_id, reset=reset)
    except UiCatalogError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/ui-test/suites")
async def api_ui_create_suite(body: UiSuiteIn) -> dict:
    from specs.ui_bridge.ui_catalog_store import UiCatalogError, upsert_suite

    try:
        return upsert_suite(body.model_dump(), create=True)
    except UiCatalogError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.put("/api/ui-test/suites/{suite_id}")
async def api_ui_update_suite(suite_id: str, body: UiSuiteUpdate) -> dict:
    from specs.ui_bridge.ui_catalog_store import UiCatalogError, upsert_suite

    patch = body.model_dump(exclude_unset=True)
    patch["id"] = suite_id
    try:
        return upsert_suite(patch, create=False)
    except UiCatalogError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/ui-test/suites/{suite_id}")
async def api_ui_delete_suite(suite_id: str, reset: bool = False) -> dict:
    from specs.ui_bridge.ui_catalog_store import UiCatalogError, delete_suite

    try:
        return delete_suite(suite_id, reset=reset)
    except UiCatalogError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/runs/{run_id}/ui-report")
async def api_run_ui_report(run_id: str) -> dict:
    row = await asyncio.to_thread(get_run, run_id)
    if not row:
        raise HTTPException(status_code=404, detail="Run not found")
    if row.get("ui_report"):
        return {"run_id": run_id, "ui_report": row["ui_report"]}
    path = Path(settings.data_dir) / "artifacts" / run_id / "ui-report.json"
    if path.is_file():
        return {
            "run_id": run_id,
            "ui_report": json.loads(path.read_text(encoding="utf-8")),
        }
    raise HTTPException(status_code=404, detail="UI report not found for this run")


@app.get("/api/runs/{run_id}/artifacts")
async def api_run_artifacts(run_id: str) -> dict:
    """List downloadable attachments for a run (HTML report, traces, etc.)."""
    row = await asyncio.to_thread(get_run, run_id)
    if not row:
        raise HTTPException(status_code=404, detail="Run not found")
    from specs.persistence.artifact_store import artifact_dir, portal_artifact_url

    def _list_artifacts() -> dict[str, Any]:
        art_dir = artifact_dir(run_id)
        known = {
            str(a.get("name")): a for a in (row.get("artifacts") or []) if a.get("name")
        }
        on_disk: dict[str, Path] = {}
        if art_dir.is_dir():
            for path in art_dir.iterdir():
                if path.is_file():
                    on_disk[path.name] = path

        names = set(on_disk) | set(known)
        # Virtual durable report when DB has ui_report but disk/MinIO lost the HTML
        if row.get("ui_report") and "ui-report.html" not in names:
            names.add("ui-report.html")
        if row.get("ui_report") and "ui-report.json" not in names:
            names.add("ui-report.json")

        files: list[dict[str, Any]] = []
        for name in sorted(names):
            meta = known.get(name) or {}
            path = on_disk.get(name)
            size = path.stat().st_size if path is not None else meta.get("size")
            available = (
                path is not None
                or bool(meta.get("minio_key"))
                or (
                    name in ("ui-report.html", "ui-report.json")
                    and bool(row.get("ui_report"))
                )
            )
            files.append(
                {
                    "name": name,
                    "size": size,
                    "url": portal_artifact_url(run_id, name),
                    "minio_url": meta.get("minio_url"),
                    "kind": _artifact_kind(name),
                    "available": available,
                }
            )
        return {"run_id": run_id, "artifacts": files, "count": len(files)}

    return await asyncio.to_thread(_list_artifacts)


def _artifact_kind(name: str) -> str:
    n = name.lower()
    if n.endswith(".html"):
        return "report"
    if n.endswith(".pdf"):
        return "pdf"
    if n.endswith(".zip"):
        return "trace"
    if n.endswith(".json"):
        return "json"
    if n.endswith((".png", ".jpg", ".jpeg", ".webp")):
        return "image"
    return "file"


def _artifact_media(name: str) -> str:
    if name.endswith(".html"):
        return "text/html"
    if name.endswith(".json"):
        return "application/json"
    if name.endswith(".pdf"):
        return "application/pdf"
    if name.endswith(".zip"):
        return "application/zip"
    if name.endswith(".png"):
        return "image/png"
    return "application/octet-stream"


@app.get("/api/runs/{run_id}/artifacts/{name}")
async def api_run_artifact_file(run_id: str, name: str):
    from fastapi.responses import FileResponse, Response

    from specs.persistence.artifact_store import download_from_minio
    from specs.persistence.ui_report_html import render_ui_report_html

    row = await asyncio.to_thread(get_run, run_id)
    if not row:
        raise HTTPException(status_code=404, detail="Run not found")
    # Prevent path traversal
    safe = Path(name).name
    if safe != name or ".." in name or "/" in name or "\\" in name:
        raise HTTPException(status_code=400, detail="Invalid artifact name")
    path = Path(settings.data_dir) / "artifacts" / run_id / safe
    media = _artifact_media(safe)
    if path.is_file():
        return FileResponse(path, media_type=media, filename=safe)

    # MinIO fallback (when credentials + key were recorded at persist time)
    known = {
        str(a.get("name")): a for a in (row.get("artifacts") or []) if a.get("name")
    }
    meta = known.get(safe) or {}
    minio_key = meta.get("minio_key")
    if minio_key:
        blob = await download_from_minio(str(minio_key))
        if blob:
            return Response(
                content=blob,
                media_type=media,
                headers={
                    "Content-Disposition": f'inline; filename="{safe}"',
                },
            )

    # Durable JSON / HTML from run metadata (survives ephemeral DATA_DIR)
    if safe == "ui-report.json" and row.get("ui_report"):
        body = json.dumps(row["ui_report"], indent=2, default=str).encode("utf-8")
        return Response(content=body, media_type="application/json")
    if safe == "ui-report.html" and row.get("ui_report"):
        traces: list[dict[str, Any]] = []
        try:
            rows, _total = list_run_traces(run_id, limit=200)
            traces = list(rows or [])
        except Exception:
            traces = []
        if not traces and isinstance(row.get("api_summary"), list):
            # Disk wiped — fall back to api_summary rows stored in Postgres
            traces = [
                {
                    "kind": "ui_step"
                    if str(a.get("method") or "").upper() in ("STEP", "FLOW", "UI")
                    else "http",
                    "call_index": i + 1,
                    "api_id": a.get("api_id") or a.get("id"),
                    "name": a.get("name") or a.get("api_id"),
                    "checks_passed": a.get("checks_passed")
                    if a.get("checks_passed") is not None
                    else a.get("passed"),
                    "timings": {"duration_ms": a.get("avg_ms") or a.get("duration_ms")},
                }
                for i, a in enumerate(row["api_summary"])
            ]
        html_body = render_ui_report_html(
            run_id,
            ui_report=row.get("ui_report")
            if isinstance(row.get("ui_report"), dict)
            else None,
            status=str(row.get("status") or ""),
            service=str(row.get("service") or ""),
            traces=traces,
        ).encode("utf-8")
        return Response(content=html_body, media_type="text/html; charset=utf-8")

    raise HTTPException(status_code=404, detail="Artifact not found")


@app.get("/api/runs/{run_id}/playwright-trace")
async def api_run_playwright_trace(run_id: str):
    from fastapi.responses import FileResponse

    row = await asyncio.to_thread(get_run, run_id)
    if not row:
        raise HTTPException(status_code=404, detail="Run not found")
    path = Path(settings.data_dir) / "artifacts" / run_id / "playwright-trace.zip"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Playwright trace not available")
    return FileResponse(
        path,
        media_type="application/zip",
        filename=f"{run_id}-playwright-trace.zip",
    )


@app.post("/smoke")
async def smoke() -> dict:
    cfg = ensure_default_config()
    record = await load_ops.run_test_from_config(cfg, triggered_by="manual")
    save_run(record)
    return record
