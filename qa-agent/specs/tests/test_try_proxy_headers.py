"""The try-proxy must not forward browser-only headers (Origin -> 403 CORS upstream)."""
import asyncio

import httpx

from specs.catalog import catalog_loader as cl


def test_proxy_strips_origin_and_browser_headers(monkeypatch):
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update({k.lower(): v for k, v in request.headers.items()})
        return httpx.Response(200, json={"ok": True})

    transport = httpx.MockTransport(handler)
    real = httpx.AsyncClient
    monkeypatch.setattr(
        cl.httpx, "AsyncClient", lambda **kw: real(transport=transport, **kw)
    )
    monkeypatch.setattr(cl, "load_registration", lambda s: {})
    monkeypatch.setattr(cl, "_try_base_candidates", lambda s, e, r: ["http://svc.test"])

    out = asyncio.run(
        cl.proxy_try_request(
            "svc",
            "dev",
            "GET",
            "/v1/x",
            headers={
                "Origin": "http://127.0.0.1:8151",
                "Referer": "http://127.0.0.1:8151/specs",
                "Sec-Fetch-Mode": "cors",
                "Sec-Ch-Ua": "x",
                "Cookie": "a=b",
                "X-Custom": "keep",
            },
        )
    )
    assert out["status_code"] == 200
    for h in ("origin", "referer", "sec-fetch-mode", "sec-ch-ua", "cookie"):
        assert h not in seen
    assert seen.get("x-custom") == "keep"
