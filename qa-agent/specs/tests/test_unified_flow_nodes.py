"""Unified flow schema (API + ui_* nodes), ui-catalog importer, node_id mapping, UI executor."""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from specs.flows import authored_store as store
from specs.flows.authored_store import AuthoredFlowError, upsert_authored
from specs.flows.node_kinds import (
    FlowSchemaError,
    is_ui_kind,
    runtime_kind,
    ui_groups,
    validate_node_config,
)


@pytest.fixture()
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(store.settings, "data_dir", str(tmp_path))
    return tmp_path


# --- schema -----------------------------------------------------------------


def test_legacy_kinds_unchanged(data_dir):
    doc = upsert_authored(
        {
            "id": "LEGACY_ONE",
            "nodes": [
                {"id": "a", "kind": "call_tool", "service": "am-identity", "tool_match": "login"},
                {"id": "b", "kind": "raw_http", "path": "/health", "method": "get"},
            ],
        }
    )
    assert [n["kind"] for n in doc["nodes"]] == ["call_tool", "raw_http"]
    assert doc["schema_version"] == 2
    # default kind stays call_tool when omitted
    d2 = upsert_authored({"id": "LEGACY_TWO", "nodes": [{"id": "x", "service": "s"}]})
    assert d2["nodes"][0]["kind"] == "call_tool"


def test_api_call_alias_accepts_config_and_maps_to_runtime(data_dir):
    doc = upsert_authored(
        {
            "id": "API_ALIAS",
            "nodes": [
                {
                    "id": "login",
                    "kind": "api_call",
                    "config": {"service": "am-identity", "method": "post", "tool_match": "login"},
                }
            ],
        }
    )
    n = doc["nodes"][0]
    assert n["kind"] == "api_call"
    assert n["service"] == "am-identity" and n["method"] == "post"
    assert runtime_kind("api_call") == "call_tool"
    assert runtime_kind("raw_http") == "raw_http"
    assert runtime_kind(None) == "call_tool"
    # top-level wins over config
    d = upsert_authored(
        {
            "id": "API_ALIAS2",
            "nodes": [{"id": "n", "kind": "api_call", "service": "top", "config": {"service": "cfg"}}],
        }
    )
    assert d["nodes"][0]["service"] == "top"


def test_mixed_flow_ui_nodes_validated_and_stored(data_dir):
    doc = upsert_authored(
        {
            "id": "MIXED_ONE",
            "schema_version": 2,
            "nodes": [
                {"id": "login", "kind": "api_call", "service": "am-identity", "tool_match": "login"},
                {"id": "nav", "kind": "ui_navigate", "config": {"url": "{{target_url}}/app"}},
                {"id": "wait", "kind": "ui_wait", "config": {"ms": "250"}},
                {"id": "fill", "kind": "ui_fill", "config": {"selector": "#q", "value": ""}},
                {"id": "click", "kind": "ui_click", "config": {"selector": "text=Go"}},
                {"id": "ver", "kind": "ui_verify", "config": {"assert": "visible", "selector": "#ok"}},
                {"id": "shot", "kind": "ui_screenshot"},
                {"id": "sub", "kind": "subflow", "config": {"flow_id": "FLOW_IDENTITY_LOGIN"}},
            ],
        }
    )
    kinds = {n["id"]: n["kind"] for n in doc["nodes"]}
    assert kinds["nav"] == "ui_navigate" and kinds["sub"] == "subflow"
    by = {n["id"]: n for n in doc["nodes"]}
    assert by["wait"]["config"]["ms"] == 250  # coerced
    assert by["sub"]["flow_id"] == "FLOW_IDENTITY_LOGIN"
    assert is_ui_kind("ui_click") and not is_ui_kind("api_call")


@pytest.mark.parametrize(
    "node, needle",
    [
        ({"id": "n", "kind": "bogus"}, "unknown kind"),
        ({"id": "n", "kind": "ui_navigate", "config": {}}, "config.url is required"),
        ({"id": "n", "kind": "ui_click"}, "config.selector is required"),
        ({"id": "n", "kind": "ui_fill", "config": {"selector": "#a"}}, "config.value is required"),
        ({"id": "n", "kind": "ui_wait", "config": {}}, "one of config.selector"),
        ({"id": "n", "kind": "ui_wait", "config": {"ms": "abc"}}, "must be an integer"),
        ({"id": "n", "kind": "ui_wait", "config": {"ms": -1}}, ">= 0"),
        ({"id": "n", "kind": "ui_verify", "config": {"assert": "nope"}}, "config.assert"),
        ({"id": "n", "kind": "ui_verify", "config": {"assert": "text"}}, "config.expected"),
        ({"id": "n", "kind": "ui_verify", "config": {"assert": "visible"}}, "config.selector"),
        ({"id": "n", "kind": "subflow", "config": {"flow_id": "1bad"}}, "invalid config.flow_id"),
        ({"id": "n", "kind": "ui_click", "config": "str"}, "config must be an object"),
    ],
)
def test_invalid_nodes_rejected(data_dir, node, needle):
    with pytest.raises(AuthoredFlowError) as ei:
        upsert_authored({"id": "BAD_FLOW", "nodes": [node]})
    assert needle in str(ei.value)


def test_invalid_schema_version_rejected(data_dir):
    for bad in (0, 99, "x"):
        with pytest.raises(AuthoredFlowError):
            upsert_authored(
                {"id": "SV_BAD", "schema_version": bad, "nodes": [{"id": "a", "service": "s"}]}
            )


def test_http_validation_errors_are_400_not_500(data_dir):
    # Route handlers are called directly: the installed starlette TestClient is
    # incompatible with httpx 0.28 in this environment (pre-existing).
    from specs.api.flows_api import FlowUpsert, api_create_flow, api_flow_graph

    bad = FlowUpsert(id="HTTP_BAD", nodes=[{"id": "n", "kind": "ui_click", "config": {}}])
    with pytest.raises(HTTPException) as ei:
        api_create_flow(bad)
    assert ei.value.status_code == 400
    assert "config.selector is required" in ei.value.detail
    ok = api_create_flow(
        FlowUpsert(id="HTTP_OK", nodes=[{"id": "n", "kind": "ui_click", "config": {"selector": "#a"}}])
    )
    assert ok["nodes"][0]["kind"] == "ui_click"
    g = api_flow_graph("HTTP_OK")
    ui = next(n for n in g["nodes"] if n["id"] == "n")
    assert ui["method"] == "STEP" and ui["path"] == "#a" and ui["config"]["selector"] == "#a"


def test_validate_node_config_direct():
    assert validate_node_config("n", "ui_screenshot", None) == {}
    with pytest.raises(FlowSchemaError):
        validate_node_config("n", "ui_navigate", {"url": "  "})


def test_ui_groups_contiguous():
    nodes = [
        {"id": "a", "kind": "api_call"},
        {"id": "b", "kind": "ui_click"},
        {"id": "c", "kind": "ui_wait"},
        {"id": "d", "kind": "call_tool"},
        {"id": "e", "kind": "ui_verify"},
    ]
    groups = ui_groups(nodes)
    assert [[n["id"] for n in g] for g in groups] == [["b", "c"], ["e"]]


# --- importer ---------------------------------------------------------------


def _catalog():
    return {
        "flows": [
            {
                "id": "AUTH_FLOW_MAIN",
                "label": "Login → Dashboard",
                "group": "Auth",
                "summary": "demo",
                "runs_as": "AUTH_FLOW_MAIN",
                "steps": ["Navigate to main app URL", "Wait for login form", "Click Demo Login"],
                "verifications": ["Dashboard visible"],
            },
            {
                "id": "CUSTOM_G",
                "label": "Graph flow",
                "runs_as": "AUTH_FLOW_MAIN",
                "graph": {
                    "nodes": [
                        {"id": "__manual_trigger__", "kind": "manual_trigger", "label": "Start"},
                        {"id": "n2", "kind": "ui_step", "label": "Open page"},
                        {"id": "n3", "kind": "verification", "label": "Title ok"},
                    ],
                    "edges": [
                        {"from": "__manual_trigger__", "to": "n2"},
                        {"from": "n2", "to": "n3"},
                    ],
                },
            },
            {"id": "EMPTY_ONE", "label": "nothing", "steps": []},
        ]
    }


def test_importer_converts_and_is_idempotent(data_dir):
    from specs.flows.ui_import import import_ui_catalog
    from specs.flows.catalog import get_flow

    first = import_ui_catalog(catalog=_catalog())
    assert sorted(first["created"]) == ["UI_AUTH_FLOW_MAIN", "UI_CUSTOM_G"]
    assert first["errors"] and first["errors"][0]["id"] == "EMPTY_ONE"

    doc = get_flow("UI_AUTH_FLOW_MAIN")
    kinds = [n["kind"] for n in doc["nodes"]]
    assert kinds == ["ui_navigate", "ui_wait", "ui_click", "ui_verify"]
    assert doc["nodes"][0]["config"]["profile"] == "AUTH_FLOW_MAIN"
    assert doc["ui_profile"] == "AUTH_FLOW_MAIN"
    assert all(n["config"]["imported"] for n in doc["nodes"])
    g = get_flow("UI_CUSTOM_G")
    assert [n["kind"] for n in g["nodes"]] == ["ui_navigate", "ui_verify"]  # trigger dropped

    again = import_ui_catalog(catalog=_catalog())
    assert again["created"] == [] and sorted(again["unchanged"]) == [
        "UI_AUTH_FLOW_MAIN",
        "UI_CUSTOM_G",
    ]


def test_importer_keeps_user_edits_unless_overwrite(data_dir):
    from specs.flows.ui_import import import_ui_catalog
    from specs.flows.authored_store import get_authored

    import_ui_catalog(catalog=_catalog(), only=["AUTH_FLOW_MAIN"])
    doc = get_authored("UI_AUTH_FLOW_MAIN")
    doc["title"] = "My edited title"
    upsert_authored(doc, flow_id="UI_AUTH_FLOW_MAIN")
    r = import_ui_catalog(catalog=_catalog(), only=["AUTH_FLOW_MAIN"])
    assert r["skipped"] == ["UI_AUTH_FLOW_MAIN"]
    assert get_authored("UI_AUTH_FLOW_MAIN")["title"] == "My edited title"
    r2 = import_ui_catalog(catalog=_catalog(), only=["AUTH_FLOW_MAIN"], overwrite=True)
    assert r2["updated"] == ["UI_AUTH_FLOW_MAIN"]
    assert get_authored("UI_AUTH_FLOW_MAIN")["title"] == "Login → Dashboard"


def test_import_endpoint_with_builtin_catalog(data_dir):
    from specs.api.flows_api import UiCatalogImportIn, api_import_ui_catalog

    body = api_import_ui_catalog(UiCatalogImportIn())
    assert body["created"], body  # built-in catalog has flows
    again = api_import_ui_catalog(UiCatalogImportIn())
    assert again["created"] == []
    assert len(again["unchanged"]) == len(body["created"])


# --- node_id mapping --------------------------------------------------------


def test_attach_node_ids_by_name_then_position():
    from specs.ui_bridge.ui_trace_mapper import attach_node_ids

    nodes = [
        {"id": "n1", "label": "login"},
        {"id": "n2", "label": "Open portfolio"},
        {"id": "n3", "label": "third"},
    ]
    traces = [
        {"kind": "ui_step", "call_index": 2, "name": "open portfolio"},
        {"kind": "ui_step", "call_index": 1, "name": "LOGIN"},
        {"kind": "ui_step", "call_index": 3, "name": "unrelated"},
    ]
    assert attach_node_ids(traces, nodes) == 3
    got = {t["call_index"]: t["node_id"] for t in traces}
    assert got == {1: "n1", 2: "n2", 3: "n3"}  # call_index untouched


def test_attach_node_ids_refuses_to_guess_on_count_mismatch():
    from specs.ui_bridge.ui_trace_mapper import attach_node_ids

    nodes = [{"id": "a", "label": "A"}, {"id": "b", "label": "B"}]
    traces = [
        {"kind": "ui_step", "call_index": 1, "name": "x"},
        {"kind": "ui_step", "call_index": 2, "name": "y"},
        {"kind": "ui_step", "call_index": 3, "name": "z"},
    ]
    assert attach_node_ids(traces, nodes) == 0
    assert all(t["node_id"] is None and t["node_id_mapped"] is False for t in traces)


def test_map_status_to_traces_emits_node_id_and_keeps_call_index():
    from specs.ui_bridge.ui_trace_mapper import map_status_to_traces

    status = {
        "status": "COMPLETED",
        "profile": "P",
        "step_timings": [
            {"index": 1, "name": "nav", "action": "goto", "duration_ms": 5, "status": "ok"},
            {"index": 2, "name": "click", "action": "click", "duration_ms": 5, "status": "ok"},
        ],
    }
    nodes = [{"id": "n_nav", "label": "nav"}, {"id": "n_click", "label": "x"}]
    traces, index, _ = map_status_to_traces(status, profile="P", nodes=nodes)
    assert [t["call_index"] for t in traces] == [1, 2]
    assert [t["node_id"] for t in traces] == ["n_nav", "n_click"]
    assert {r["node_id"] for r in index} == {"n_nav", "n_click"}
    # without nodes: unchanged behaviour, no node_id key
    plain, _, _ = map_status_to_traces(status, profile="P")
    assert "node_id" not in plain[0]


# --- UI executor ------------------------------------------------------------


class _FakeClient:
    def __init__(self, status=None, raises=None):
        self.status = status
        self.raises = raises
        self.started = None

    async def start_profile(self, *, profile, target_url, **_):
        if self.raises:
            raise self.raises
        self.started = (profile, target_url)
        return "tid-1"

    async def poll_until_done(self, test_id, **_):
        return self.status

    async def fetch_report_json(self, test_id):
        return None


def _ui_group():
    return [
        {"id": "nav", "kind": "ui_navigate", "label": "nav", "config": {"url": "https://x.test/app", "profile": "P1"}},
        {"id": "clk", "kind": "ui_click", "label": "click", "config": {"selector": "#a"}},
    ]


def test_executor_unreachable_agent_fails_every_node_never_passes():
    from specs.flows.ui_executor import run_ui_group_sync
    from specs.ui_bridge.ui_test_client import UiTestAgentError

    res = run_ui_group_sync(
        _ui_group(), doc={}, client=_FakeClient(raises=UiTestAgentError("SPT_UI_TEST_AGENT_URL is not set"))
    )
    assert {r["status"] for r in res.values()} == {"fail"}
    assert "SPT_UI_TEST_AGENT_URL" in res["nav"]["error"]


def test_executor_requires_bound_profile():
    from specs.flows.ui_executor import run_ui_group_sync

    group = [{"id": "c", "kind": "ui_click", "config": {"selector": "#a"}}]
    res = run_ui_group_sync(group, doc={}, client=_FakeClient())
    assert res["c"]["status"] == "fail" and "no UI profile bound" in res["c"]["error"]


def test_executor_maps_steps_and_target_url():
    from specs.flows.ui_executor import run_ui_group_sync

    status = {
        "status": "COMPLETED",
        "profile": "P1",
        "step_timings": [
            {"index": 1, "name": "nav", "action": "goto", "duration_ms": 7, "status": "ok"},
            {"index": 2, "name": "click", "action": "click", "duration_ms": 9, "status": "error", "error": "boom"},
        ],
        "failures": [],
    }
    fake = _FakeClient(status=status)
    res = run_ui_group_sync(_ui_group(), doc={}, client=fake)
    assert fake.started == ("P1", "https://x.test/app")
    assert res["nav"]["scope"] == "step" and res["nav"]["status"] == "ok"
    assert res["clk"]["scope"] == "step" and res["clk"]["status"] == "fail"


def test_executor_profile_scope_when_steps_cannot_be_attributed():
    from specs.flows.ui_executor import run_ui_group_sync

    status = {"status": "FAILED", "profile": "P1", "failures": ["login form missing"]}
    res = run_ui_group_sync(_ui_group(), doc={}, client=_FakeClient(status=status))
    assert {r["scope"] for r in res.values()} == {"profile"}
    assert {r["status"] for r in res.values()} == {"fail"}
    assert "login form missing" in res["nav"]["error"]


# ---- failure_detail: actionable UI-profile failure messages -----------------

def test_failure_detail_includes_target_and_hint():
    from specs.flows.ui_executor import failure_detail

    msg = failure_detail({"status": "FAILED"}, {}, profile="AUTH_FLOW_MAIN", target="https://x.test/login")
    assert "profile AUTH_FLOW_MAIN status=FAILED" in msg
    assert "target=https://x.test/login" in msg
    assert "app root" in msg


def test_failure_detail_surfaces_first_failed_step_and_agent_message():
    from specs.flows.ui_executor import failure_detail

    report = {"steps": [
        {"name": "Open home", "status": "passed"},
        {"name": "Assert Dashboard visible", "status": "failed", "error": "locator not found"},
    ]}
    msg = failure_detail({"status": "FAILED", "message": "Test failed (FAILED) with 1 failure(s)"},
                         report, profile="P", target="")
    assert "first failed step: Assert Dashboard visible: locator not found" in msg
    assert "Test failed (FAILED) with 1 failure(s)" in msg
    assert "target=(profile default)" in msg


def test_failure_detail_prefers_agent_failures_list_and_tolerates_bad_report():
    from specs.flows.ui_executor import failure_detail

    msg = failure_detail({"failures": ["step 9 timed out"]}, "not-a-dict", profile="P", target="t")  # type: ignore[arg-type]
    assert msg.startswith("step 9 timed out")
