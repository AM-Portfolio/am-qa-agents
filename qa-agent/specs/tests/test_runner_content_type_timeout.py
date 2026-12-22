"""Regression tests for JSON Content-Type, body serialization, and k6 timeout."""

from __future__ import annotations

import asyncio
import json

import httpx

from specs.catalog.catalog_loader import resolve_api
from specs.load.script_generator import generate_k6_script
from specs.persistence.trace_store import capture_traces_http


def test_resolve_api_serializes_dict_body_and_sets_content_type():
    api = {
        "id": "market.ohlc",
        "method": "POST",
        "path": "/v1/market-data/ohlc",
        "headers": {"Accept": "application/json"},
        "body": {"symbols": ["INFY"], "interval": "1d"},
    }
    out = resolve_api(api, {}, {"SPT_AUTH_TOKEN": "Bearer tok"})
    assert json.loads(out["body"]) == {"symbols": ["INFY"], "interval": "1d"}
    assert out["headers"]["Content-Type"] == "application/json"
    assert out["headers"]["Authorization"] == "Bearer tok"


def test_resolve_api_preserves_explicit_content_type_case_insensitive():
    api = {
        "id": "item.patch",
        "method": "PATCH",
        "path": "/items/1",
        "headers": {"content-type": "application/merge-patch+json"},
        "body": {"name": "x"},
    }
    out = resolve_api(api, {}, {})
    assert out["headers"]["content-type"] == "application/merge-patch+json"
    assert "Content-Type" not in out["headers"]


def test_resolve_api_get_without_body_omits_content_type():
    api = {
        "id": "health",
        "method": "GET",
        "path": "/health",
        "headers": {"Accept": "application/json"},
        "body": None,
    }
    out = resolve_api(api, {}, {})
    assert not any(k.lower() == "content-type" for k in out["headers"])


def test_capture_traces_http_sets_json_content_type_and_serializes_body(monkeypatch):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"ok": True})

    real_client = httpx.AsyncClient

    def fake_client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", fake_client)

    apis = [
        {
            "id": "market.quotes",
            "method": "POST",
            "path": "/v1/market-data/quotes",
            "headers": {"Accept": "application/json"},
            "body": {"symbols": ["TCS"]},
        },
        {
            "id": "custom.ct",
            "method": "PUT",
            "path": "/v1/custom",
            "headers": {"content-type": "text/plain"},
            "body": "hello",
        },
    ]

    traces = asyncio.run(capture_traces_http("https://example.test", apis))
    assert len(traces) == 2
    assert len(seen) == 2

    post_req = seen[0]
    assert post_req.headers.get("content-type") == "application/json"
    assert json.loads(post_req.content.decode("utf-8")) == {"symbols": ["TCS"]}
    assert traces[0]["request"]["headers"]["Content-Type"] == "application/json"

    put_req = seen[1]
    assert put_req.headers.get("content-type") == "text/plain"
    assert put_req.content == b"hello"


def test_generate_k6_script_default_timeout_and_json_content_type(monkeypatch):
    monkeypatch.delenv("SPT_K6_REQUEST_TIMEOUT", raising=False)
    script = generate_k6_script(
        [
            {
                "id": "market.ohlc",
                "name": "POST /v1/market-data/ohlc",
                "method": "POST",
                "path": "/v1/market-data/ohlc",
                "headers": {"Accept": "application/json"},
                "body": {"symbols": ["INFY"]},
            }
        ],
        service="am-market",
        vus=1,
        duration="10s",
    )
    assert 'const REQUEST_TIMEOUT = __ENV.SPT_K6_REQUEST_TIMEOUT || "60s";' in script
    assert "timeout: REQUEST_TIMEOUT" in script
    assert "timeout: '30s'" not in script
    assert "hasHeaderIgnoreCase(headers, 'content-type')" in script
    assert "headers['Content-Type'] = 'application/json';" in script
    assert "JSON.stringify(rawBody)" in script


def test_generate_k6_script_env_timeout_override(monkeypatch):
    monkeypatch.setenv("SPT_K6_REQUEST_TIMEOUT", "90s")
    script = generate_k6_script([], service="am-market", vus=1, duration="10s")
    assert 'const REQUEST_TIMEOUT = __ENV.SPT_K6_REQUEST_TIMEOUT || "90s";' in script
