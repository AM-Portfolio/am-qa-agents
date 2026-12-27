"""Run a contiguous group of ui_* flow nodes through ui-test-agent.

F3 finding: ui-test-agent only runs WHOLE deterministic profiles/suites
(`/api/v1/test/run/profile`); it has no open/step/close session API, so single
nodes cannot be executed one by one. This executor therefore runs the group as
one profile run and maps the returned step traces back to node ids.

Honesty rules (never fake a pass):
  * no profile bound / agent URL unset / agent unreachable  -> every node `fail`
    with the real error text (runner turns optional nodes into `skipped`)
  * traces attributed to a node by name or 1:1 position     -> per-step result
  * otherwise the node carries the PROFILE-level result and `scope="profile"`
"""
from __future__ import annotations

import asyncio
import re
import time
from typing import Any, Callable

from specs.flows.node_kinds import is_ui_kind
from specs.ui_bridge import ui_test_client
from specs.ui_bridge.ui_trace_mapper import agent_status_passed, map_status_to_traces

_VAR_RE = re.compile(r"\{\{\s*([A-Za-z0-9_.-]+)\s*\}\}")


def _interp(text: str, variables: dict[str, Any]) -> str:
    def rep(m: re.Match[str]) -> str:
        v = variables.get(m.group(1))
        return str(v) if v is not None else m.group(0)

    return _VAR_RE.sub(rep, text)


def resolve_profile(group: list[dict[str, Any]], doc: dict[str, Any]) -> str | None:
    for n in group:
        cfg = n.get("config") if isinstance(n.get("config"), dict) else {}
        p = str(cfg.get("profile") or "").strip()
        if p:
            return p
    for key in ("ui_profile", "runs_as"):
        p = str(doc.get(key) or "").strip()
        if p:
            return p
    return None


def resolve_target_url(
    group: list[dict[str, Any]], variables: dict[str, Any]
) -> str:
    for n in group:
        if n.get("kind") == "ui_navigate":
            cfg = n.get("config") if isinstance(n.get("config"), dict) else {}
            url = _interp(str(cfg.get("url") or ""), variables).strip()
            if url and "{{" not in url:
                return url
    t = variables.get("target_url")
    return str(t).strip() if t else ""


def _fail_all(group: list[dict[str, Any]], error: str, started: float) -> dict[str, dict[str, Any]]:
    dur = round((time.perf_counter() - started) * 1000, 1)
    return {
        str(n["id"]): {
            "status": "fail",
            "duration_ms": dur,
            "error": error,
            "scope": "profile",
            "traces": [],
            "test_id": None,
        }
        for n in group
    }


async def _run(
    group: list[dict[str, Any]],
    *,
    profile: str,
    target_url: str,
    client: Any,
    on_status: Callable[[dict[str, Any]], None] | None,
    timeout_s: float | None,
) -> tuple[dict[str, Any], dict[str, Any], str]:
    test_id = await client.start_profile(profile=profile, target_url=target_url)
    status = await client.poll_until_done(test_id, timeout_s=timeout_s, on_status=on_status)
    report = None
    try:
        report = await client.fetch_report_json(test_id)
    except Exception:  # noqa: BLE001 - report is optional evidence
        report = None
    return status, report or {}, test_id


def run_ui_group_sync(
    group: list[dict[str, Any]],
    *,
    doc: dict[str, Any],
    variables: dict[str, Any] | None = None,
    client: Any = ui_test_client,
    on_status: Callable[[dict[str, Any]], None] | None = None,
    timeout_s: float | None = None,
) -> dict[str, dict[str, Any]]:
    """Execute `group` (ordered ui_* nodes). Returns {node_id: result}."""
    started = time.perf_counter()
    variables = variables or {}
    if not group or not all(is_ui_kind(n.get("kind")) for n in group):
        return _fail_all(group, "ui group must contain only ui_* nodes", started)
    profile = resolve_profile(group, doc)
    if not profile:
        return _fail_all(
            group,
            "no UI profile bound: set config.profile on the first ui_* node "
            "(ui-test-agent runs whole profiles, not free-form steps)",
            started,
        )
    target = resolve_target_url(group, variables)
    try:
        status, report, test_id = asyncio.run(
            _run(
                group,
                profile=profile,
                target_url=target,
                client=client,
                on_status=on_status,
                timeout_s=timeout_s,
            )
        )
    except Exception as exc:  # noqa: BLE001 - unreachable agent, timeout, 4xx
        return _fail_all(group, f"ui-test-agent: {exc}", started)

    dur = round((time.perf_counter() - started) * 1000, 1)
    passed = agent_status_passed(status)
    traces, _index, _summary = map_status_to_traces(
        status, report=report, profile=profile, nodes=group
    )
    by_node: dict[str, dict[str, Any]] = {
        str(t["node_id"]): t for t in traces if t.get("node_id")
    }
    err = None
    if not passed:
        fails = status.get("failures") or []
        err = str(fails[0])[:500] if fails else f"profile {profile} status={status.get('status')}"
    out: dict[str, dict[str, Any]] = {}
    for n in group:
        nid = str(n["id"])
        t = by_node.get(nid)
        if t is not None:
            step_ok = t.get("checks_passed") is not False
            out[nid] = {
                "status": "ok" if step_ok else "fail",
                "duration_ms": (t.get("timings") or {}).get("duration_ms") or dur,
                "error": None if step_ok else (err or "step check failed"),
                "scope": "step",
                "traces": [t],
                "test_id": test_id,
                "screenshot_url": t.get("screenshot_url"),
            }
        else:
            out[nid] = {
                "status": "ok" if passed else "fail",
                "duration_ms": dur,
                "error": err,
                "scope": "profile",
                "traces": [],
                "test_id": test_id,
            }
    return out
