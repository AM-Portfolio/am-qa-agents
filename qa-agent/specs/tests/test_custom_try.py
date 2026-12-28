"""Custom single-request proxy: allow-list, SSRF guards, no redirect following."""
from __future__ import annotations

import httpx
import pytest

from specs.catalog import custom_try
from specs.catalog.custom_try import CustomTryError, host_allowed, send_custom_request, validate_target

ALLOW = ["am-dev.asrax.in", "*.preprod.asrax.in"]


@pytest.fixture(autouse=True)
def _allow(monkeypatch):
    monkeypatch.setattr(custom_try, "allowed_hosts", lambda: list(ALLOW))


def test_host_allowed_exact_and_wildcard():
    assert host_allowed("am-dev.asrax.in", ALLOW)
    assert host_allowed("api.preprod.asrax.in", ALLOW)
    assert not host_allowed("preprod.asrax.in", ALLOW)  # wildcard needs a subdomain
    assert not host_allowed("evil.com", ALLOW)
    assert not host_allowed("am-dev.asrax.in.evil.com", ALLOW)


@pytest.mark.parametrize(
    "url,status",
    [
        ("", 400),
        ("ftp://am-dev.asrax.in/x", 400),
        ("https://evil.com/x", 403),
        ("http://169.254.169.254/latest/meta-data", 403),
        ("http://127.0.0.1:5432", 403),
        ("http://localhost:8200", 403),
        ("https://user:pw@am-dev.asrax.in/x", 400),
        ("https://am-dev.asrax.in@evil.com/x", 400),
    ],
)
def test_validate_rejects(url, status):
    with pytest.raises(CustomTryError) as e:
        validate_target(url)
    assert e.value.status == status


def test_validate_accepts_allowlisted():
    assert validate_target("https://am-dev.asrax.in/identity/health") == "https://am-dev.asrax.in/identity/health"


async def test_send_returns_envelope_and_strips_unsafe_headers():
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["method"] = request.method
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = request.content
        seen["host"] = request.headers.get("host")
        return httpx.Response(201, json={"ok": True}, headers={"set-cookie": "a=b", "x-id": "7"})

    out = await send_custom_request(
        "post",
        "https://am-dev.asrax.in/x?y=1",
        headers={"Authorization": "Bearer t", "Host": "evil.com", "Content-Length": "999"},
        body='{"a":1}',
        transport=httpx.MockTransport(handler),
    )
    assert out["status_code"] == 201
    assert out["body"] == '{"ok":true}'
    assert out["headers"].get("x-id") == "7"
    assert "set-cookie" not in out["headers"]
    assert seen["method"] == "POST" and seen["auth"] == "Bearer t" and seen["body"] == b'{"a":1}'
    assert seen["host"] == "am-dev.asrax.in"


async def test_redirects_are_not_followed():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(302, headers={"location": "http://169.254.169.254/"})

    out = await send_custom_request(
        "GET", "https://am-dev.asrax.in/r", transport=httpx.MockTransport(handler)
    )
    assert out["status_code"] == 302
    assert out["headers"]["location"] == "http://169.254.169.254/"
    assert len(calls) == 1


async def test_response_truncated_at_cap(monkeypatch):
    monkeypatch.setattr(custom_try, "MAX_RESPONSE_BYTES", 10)
    out = await send_custom_request(
        "GET",
        "https://am-dev.asrax.in/big",
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"x" * 50)),
    )
    assert out["truncated"] is True and out["size_bytes"] == 10


async def test_unsupported_method_and_upstream_error():
    with pytest.raises(CustomTryError):
        await send_custom_request("TRACE", "https://am-dev.asrax.in/x")

    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with pytest.raises(CustomTryError) as e:
        await send_custom_request("GET", "https://am-dev.asrax.in/x", transport=httpx.MockTransport(boom))
    assert e.value.status == 502


def test_allowed_hosts_exclude_prod_and_include_registered(monkeypatch):
    monkeypatch.undo()  # use the real allowed_hosts()
    monkeypatch.setattr(
        custom_try,
        "list_registered_services",
        lambda: [
            {
                "targets": {
                    "public_dev": "https://am-dev.asrax.in/identity",
                    "public_preprod": "https://am-preprod.asrax.in/identity",
                    "public_prod": "https://am.asrax.in/identity",
                    "prod": "https://prod.internal.asrax.in",
                    "dig": "http://svc-dev.ns.svc.cluster.local:8080",
                }
            },
            # preprod target that shares the prod host must not open prod
            {"targets": {"preprod": "https://am.asrax.in/am", "prod": "https://am.asrax.in/x"}},
        ],
    )
    monkeypatch.setenv("SPT_CUSTOM_TRY_ALLOWED_HOSTS", "extra.asrax.in, *.stage.asrax.in")
    hosts = custom_try.allowed_hosts()
    assert "am-dev.asrax.in" in hosts and "am-preprod.asrax.in" in hosts
    assert "extra.asrax.in" in hosts and "*.stage.asrax.in" in hosts
    assert "am.asrax.in" not in hosts and "prod.internal.asrax.in" not in hosts
    assert not any(h.endswith(".svc.cluster.local") for h in hosts)
