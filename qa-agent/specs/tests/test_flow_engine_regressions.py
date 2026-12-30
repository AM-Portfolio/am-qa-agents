"""Regression tests for the QA flow engine / k6 runner bugs found in the
2026-12-30 dev sweep (HTML 200 false positives, GET query handling, placeholder
binding, wrong referral route, POST serialisation, duplicate API selection,
functional-vs-performance split, run attribution, OpenAPI fallback)."""
from __future__ import annotations

import httpx
import pytest

from specs.flows import runner
from specs.load.config_builder import snapshot_for_run
from specs.load.script_generator import generate_k6_script
from specs.persistence import trace_store


@pytest.fixture
def mock_http(monkeypatch):
    """Route every httpx.Client created by the runner through a recorder."""
    seen: list[httpx.Request] = []
    responses: dict[str, httpx.Response] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        for frag, resp in responses.items():
            if frag in str(request.url):
                return resp
        return httpx.Response(200, json={"ok": True})

    real = httpx.Client

    def factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real(*args, **kwargs)

    monkeypatch.setattr(httpx, "Client", factory)
    return seen, responses


# --- 1. HTML 200 is not a pass -------------------------------------------------


def test_looks_like_html_detects_spa_shell():
    assert runner.looks_like_html("text/html; charset=utf-8", "")
    assert runner.looks_like_html("", "<!DOCTYPE html><html>")
    assert runner.looks_like_html(None, "  <html lang='en'>")
    assert not runner.looks_like_html("application/json", '{"a":1}')
    assert not runner.looks_like_html("text/plain", "ok")


def test_raw_http_call_fails_html_200(mock_http):
    seen, responses = mock_http
    responses["/oms/v1/wallets"] = httpx.Response(
        200, headers={"content-type": "text/html"}, text="<!doctype html><html></html>"
    )
    out = runner._raw_http_call(
        base="https://x.test/oms", method="get", path="/v1/wallets", headers={}, args={}
    )
    assert out["status"] == 200
    assert out["html_response"] is True
    assert out["ok"] is False
    assert out["error"]["error"] == "html_response"


def test_raw_http_call_passes_real_json(mock_http):
    out = runner._raw_http_call(
        base="https://x.test", method="get", path="/v1/wallets", headers={}, args={}
    )
    assert out["ok"] is True and out["html_response"] is False


# --- 2/3. GET query and placeholder binding ------------------------------------


def test_get_args_are_query_params_not_body(mock_http):
    seen, _ = mock_http
    runner._raw_http_call(
        base="https://x.test", method="get", path="/v1/orders", headers={},
        args={"status": "FILLED", "limit": 5},
    )
    req = seen[-1]
    assert req.url.params["status"] == "FILLED"
    assert req.url.params["limit"] == "5"
    assert req.content == b""


def test_query_in_path_is_rendered_from_variables(mock_http):
    seen, _ = mock_http
    runner._raw_http_call(
        base="https://x.test", method="get",
        path="/v1/orders?walletId={wallet_id}&kind={{kind}}", headers={}, args={},
        variables={"wallet_id": "w-1", "kind": "PAPER"},
    )
    p = seen[-1].url.params
    assert p["walletId"] == "w-1" and p["kind"] == "PAPER"


def test_single_brace_path_token_filled_from_variables(mock_http):
    seen, _ = mock_http
    runner._raw_http_call(
        base="https://x.test", method="get", path="/v1/wallets/{walletId}/positions",
        headers={}, args={}, variables={"walletId": "w-9"},
    )
    assert seen[-1].url.path == "/v1/wallets/w-9/positions"


def test_request_envelope_shows_get_args_as_query():
    env = runner._request_envelope(
        method="get", url="u", path="/p", headers={}, body={"limit": 1}
    )
    assert env["query"] == {"limit": 1} and env["body"] is None
    env = runner._request_envelope(
        method="post", url="u", path="/p", headers={}, body={"a": 1}
    )
    assert env["body"] == {"a": 1} and env["query"] is None


# --- 4. subscription referral routes -------------------------------------------


def test_subscription_referrals_not_rewritten_to_me(mock_http):
    seen, _ = mock_http
    out = runner._subscription_request(
        host="https://am-dev.asrax.in", step_id="referrals_history", label="My referrals",
        path_hint="/subscriptions/referrals/me/history", method="get", headers={},
        args={"limit": 5},
    )
    assert out["path"] == "/subscriptions/referrals/me/history"
    assert seen[-1].url.path == "/subscriptions/referrals/me/history"
    assert seen[-1].url.params["limit"] == "5"


def test_subscription_plain_me_and_plans_still_route(mock_http):
    seen, _ = mock_http
    runner._subscription_request(
        host="https://h.test", step_id="me", label="", path_hint="/me",
        method="get", headers={},
    )
    assert seen[-1].url.path == "/subscriptions/me"
    runner._subscription_request(
        host="https://h.test", step_id="plans", label="", path_hint="/plans",
        method="get", headers={},
    )
    assert seen[-1].url.path == "/subscriptions/plans"


def test_subscription_path_binding_filled(mock_http):
    seen, _ = mock_http
    runner._subscription_request(
        host="https://h.test", step_id="usage", label="",
        path_hint="/subscriptions/usage/{user_id}", method="get", headers={},
        args={"user_id": "u-7"},
    )
    assert seen[-1].url.path == "/subscriptions/usage/u-7"


def test_subscription_html_is_failure(mock_http):
    _, responses = mock_http
    responses["/subscriptions/plans"] = httpx.Response(
        200, headers={"content-type": "text/html"}, text="<html></html>"
    )
    out = runner._subscription_request(
        host="https://h.test", step_id="plans", label="", path_hint="/plans",
        method="get", headers={},
    )
    assert out["ok"] is False and out["html_response"] is True


# --- 5. manual trigger is not a passed step ------------------------------------


def test_manual_trigger_never_increments_passed():
    import inspect
    import re

    src = inspect.getsource(runner._run_sync)
    # Both the pre-loop start marker and the in-loop branch.
    pre = src.split("ui_group_of: dict", 1)[0]
    assert "passed += 1" not in pre
    block = src.split('kind == "manual_trigger" or nid == MANUAL_TRIGGER_ID', 1)[1].split("continue", 1)[0]
    assert "passed += 1" not in block


def test_unresolved_path_placeholder_fails_without_calling_service(mock_http):
    seen, _ = mock_http
    out = runner._raw_http_call(
        base="https://x.test", method="get", path="/api/v1/analysis/{type}/{id}/allocation",
        headers={}, args={},
    )
    assert out["ok"] is False and out["status"] == 0
    assert out["error"]["error"] == "unresolved_path_placeholder"
    assert seen == []


# --- 6. k6 POST serialisation --------------------------------------------------


def test_k6_script_json_serialises_object_bodies():
    script = generate_k6_script(
        [{"id": "q", "method": "POST", "path": "/q", "body": {"symbols": ["A"]}}],
        service="svc", vus=1, duration="1s", iterations=1,
    )
    assert "typeof body === 'object'" in script
    assert "JSON.stringify(body)" in script
    assert "'Content-Type'] = 'application/json'" in script


def test_k6_script_has_separate_functional_counter():
    script = generate_k6_script(
        [{"id": "q", "method": "GET", "path": "/q"}],
        service="svc", vus=1, duration="1s", iterations=1,
    )
    assert "new Counter('spt_func_' + s)" in script
    assert "function statusOk(res, checks, api)" in script


# --- 7. functional vs performance ----------------------------------------------


def test_slow_but_correct_api_is_functional_pass_performance_fail():
    summary = {
        "metrics": {
            "spt_reqs_q": {"values": {"count": 4}},
            "spt_fails_q": {"values": {"count": 2}},
            "spt_slow_q": {"values": {"count": 2}},
            "spt_func_q": {"values": {"count": 0}},
            "spt_status2xx_q": {"values": {"count": 4}},
            "spt_dur_q": {"values": {"avg": 3500, "max": 4000, "p(95)": 3900}},
        }
    }
    rows = trace_store.build_api_index([], summary, [{"id": "q", "name": "q"}])
    row = rows[0]
    assert row["functional_passed"] is True
    assert row["performance_passed"] is False
    assert row["performance_violation_count"] == 2
    assert row["checks_passed"] is False  # combined verdict is unchanged


def test_status_failure_is_functional_failure():
    summary = {
        "metrics": {
            "spt_reqs_q": {"values": {"count": 3}},
            "spt_fails_q": {"values": {"count": 3}},
            "spt_slow_q": {"values": {"count": 0}},
            "spt_func_q": {"values": {"count": 3}},
            "spt_status5xx_q": {"values": {"count": 3}},
        }
    }
    row = trace_store.build_api_index([], summary, [{"id": "q"}])[0]
    assert row["functional_passed"] is False
    assert row["performance_passed"] is True


# --- 8. duplicate selection ----------------------------------------------------


def test_selection_dedupes_same_operation_and_reports_unmatched(monkeypatch):
    from specs.catalog import catalog_loader as cl

    catalog = {
        "base_url": "{{target_url}}",
        "apis": [
            {"id": "list.wallets", "operation_id": "listWallets", "method": "GET", "path": "/v1/wallets"},
            {"id": "get_v1_wallets", "operation_id": "get_v1_wallets", "method": "GET", "path": "/v1/wallets/"},
            {"id": "get.order", "operation_id": "getOrder", "method": "GET", "path": "/v1/orders/{id}"},
        ],
    }
    monkeypatch.setattr(cl, "load_service_apis", lambda *a, **k: catalog)
    monkeypatch.setattr(cl, "reachable_target_for_service", lambda *a, **k: "https://x.test")
    monkeypatch.setattr(cl, "default_target_for_service", lambda *a, **k: "https://x.test")
    cfg = {
        "service": "svc", "environment": "dev",
        "selected_api_ids": ["list.wallets", "get_v1_wallets", "getOrder", "nope"],
    }
    _base, apis = cl.apis_for_config(cfg)
    assert [a["id"] for a in apis] == ["list.wallets", "get.order"]
    rep = cfg["_selection_report"]
    assert rep["unmatched_api_ids"] == ["nope"]
    assert rep["duplicate_operations_skipped"] == ["get_v1_wallets"]
    assert rep["requested"] == 4 and rep["executed"] == 2


# --- 9. no_payload_defaults -----------------------------------------------------


def test_no_payload_defaults_flag_is_honoured_in_both_paths():
    import inspect

    assert inspect.getsource(runner._run_sync).count("no_payload_defaults") == 1
    assert inspect.getsource(runner._invoke_single_node).count("no_payload_defaults") == 1


# --- 10. run attribution --------------------------------------------------------


def test_snapshot_keeps_profile_name():
    snap = snapshot_for_run(
        {"id": "c1", "name": "am-news-dev-k6-developer", "profile_name": "am-news-spt-bulk-dev",
         "payloads": {}, "scripts": {}}
    )
    assert snap["config_name"] == "am-news-spt-bulk-dev"
    assert snap["profile_name"] == "am-news-spt-bulk-dev"


def test_snapshot_without_profile_name_falls_back():
    snap = snapshot_for_run({"id": "c1", "name": "plain", "payloads": {}, "scripts": {}})
    assert snap["config_name"] == "plain"


# --- 11. OpenAPI fallback -------------------------------------------------------


def test_generate_all_refuses_health_only_fallback(monkeypatch):
    from specs.catalog import catalog_loader
    from specs.payloads import payload_pipeline, payload_store
    from specs.catalog import openapi_sync

    monkeypatch.setattr(
        catalog_loader, "load_service_apis",
        lambda *a, **k: {"source": "health-fallback", "apis": [{"id": "actuator.health"}],
                         "openapi_error": "502", "openapi_url": "u"},
    )
    monkeypatch.setattr(openapi_sync, "sync_openapi_for_service", lambda *a, **k: None)
    monkeypatch.setattr(payload_store, "ensure_payload_set", lambda svc: {"version": 1, "apis": {}})
    import asyncio

    out = asyncio.run(
        payload_pipeline.generate_all_payloads(
            service="am-notification", environment="dev", methods=["GET"]
        )
    )
    assert out["ok"] is False and out["error"] == "openapi_unavailable"


# --- 12. identity auto-login retry ---------------------------------------------


def test_identity_login_retries_transient_failures(monkeypatch):
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] < 3:
            return httpx.Response(401, json={"detail": "unknown_error"})
        return httpx.Response(200, json={"access_token": "tok"})

    real = httpx.Client
    monkeypatch.setattr(
        httpx, "Client",
        lambda *a, **k: real(*a, **{**k, "transport": httpx.MockTransport(handler)}),
    )
    monkeypatch.setattr(runner.time, "sleep", lambda *_: None)
    assert runner._identity_login(identity_base="https://i.test", user="u", password="p") == "tok"
    assert calls["n"] == 3


def test_identity_login_gives_up_after_three_attempts(monkeypatch):
    real = httpx.Client
    monkeypatch.setattr(
        httpx, "Client",
        lambda *a, **k: real(
            *a, **{**k, "transport": httpx.MockTransport(lambda r: httpx.Response(502, text="bad"))}
        ),
    )
    monkeypatch.setattr(runner.time, "sleep", lambda *_: None)
    assert runner._identity_login(identity_base="https://i.test", user="u", password="p") is None


# --- 13. nested body placeholders, optional queries, allowed HTML ---------------


def test_nested_unresolved_body_placeholder_fails_before_sending(mock_http):
    seen, _ = mock_http
    out = runner._raw_http_call(
        base="https://x.test", method="post", path="/v1/quotes", headers={},
        args={"body": {"symbols": ["{{symbol}}"], "opts": {"ex": "{{exchange}}"}}},
    )
    assert out["ok"] is False and out["status"] == 0
    assert out["error"]["error"] == "unresolved_body_placeholder"
    assert "$.symbols[0]" in out["error"]["paths"] and "$.opts.ex" in out["error"]["paths"]
    assert seen == []


def test_nested_body_placeholder_resolved_by_bindings_is_sent(mock_http):
    seen, _ = mock_http
    args = runner._merge_body_override({}, {"symbols": ["{{symbol}}"]}, {"symbol": "INFY"})
    runner._raw_http_call(
        base="https://x.test", method="post", path="/v1/quotes", headers={}, args=args,
    )
    assert seen[-1].method == "POST"
    assert b"INFY" in seen[-1].content and b"{{" not in seen[-1].content


def test_unresolved_optional_query_is_omitted_not_sent_literally(mock_http):
    seen, _ = mock_http
    node = {"bind_query": {"status": "{{status}}", "limit": 5}}
    args = runner._apply_bindings(node, {}, {})
    assert args == {"limit": 5}  # optional query dropped, bound one kept
    runner._raw_http_call(
        base="https://x.test", method="get", path="/v1/orders", headers={}, args=args,
    )
    params = dict(seen[-1].url.params)
    assert params == {"limit": "5"}


def test_allow_html_node_flag_passes_html_in_single_node_run(mock_http, monkeypatch):
    _, responses = mock_http
    responses["/landing"] = httpx.Response(
        200, headers={"content-type": "text/html"}, text="<!doctype html><html></html>"
    )
    monkeypatch.setattr(runner, "_service_base_url", lambda *a, **k: "https://x.test")
    base_node = {
        "id": "n1", "kind": "raw_http", "service": "am-x", "method": "get",
        "path": "/landing", "expect_status": [200],
    }
    kw = dict(user="", password="", identity_base="https://i.test", gateway_host="https://x.test",
              access_token=None, merged_vars={}, tools=[])
    bad = runner._invoke_single_node(dict(base_node), **kw)
    assert bad["ok"] is False and "html_response" in str(bad["error"])
    good = runner._invoke_single_node({**base_node, "allow_html": True}, **kw)
    assert good["ok"] is True


def test_k6_script_fails_html_200_unless_allowed():
    script = generate_k6_script(
        [{"id": "q", "method": "GET", "path": "/q"}], service="svc", vus=1, duration="1s", iterations=1
    )
    assert "function isHtmlResponse(res, api)" in script
    assert "'not an HTML page'" in script
    assert "if (api && api.allow_html) return false;" in script
    assert "isHtmlResponse(res, api)) return false;" in script  # functional verdict


def test_k6_script_is_syntactically_valid_js():
    import shutil, subprocess, tempfile, os
    node = shutil.which("node")
    if not node:
        pytest.skip("node not available")
    script = generate_k6_script(
        [{"id": "q", "method": "POST", "path": "/q", "body": {"a": 1}}],
        service="svc", vus=1, duration="1s", iterations=1,
    )
    # k6 uses ES modules; check syntax only.
    with tempfile.TemporaryDirectory() as d:
        f = os.path.join(d, "s.mjs")
        open(f, "w", encoding="utf-8").write(script)
        r = subprocess.run([node, "--check", f], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_authored_flow_persists_allow_html_and_no_payload_defaults():
    from specs.flows.authored_store import _normalize_doc

    doc = _normalize_doc(
        {
            "name": "x",
            "nodes": [
                {"id": "n1", "service": "svc", "method": "GET", "path": "/docs",
                 "allow_html": True, "no_payload_defaults": True},
                {"id": "n2", "service": "svc", "method": "GET", "path": "/h"},
            ],
        },
        fid="FLOW_X",
    )
    n1, n2 = doc["nodes"]
    assert n1["allow_html"] is True and n1["no_payload_defaults"] is True
    assert n2["allow_html"] is False and n2["no_payload_defaults"] is False
