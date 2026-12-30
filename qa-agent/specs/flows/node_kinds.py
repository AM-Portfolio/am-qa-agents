"""Unified flow node kinds (API + browser) and typed `config` validation.

Legacy kinds (`call_tool`, `raw_http`, `manual_trigger`) keep working unchanged.
`api_call` is the new canonical API kind; the runner treats it as `call_tool`
(see `runtime_kind`). Browser kinds are `ui_*`; they carry a typed `config`.
"""
from __future__ import annotations

import re
from typing import Any

SCHEMA_VERSION = 2

LEGACY_API_KINDS = frozenset({"call_tool", "raw_http"})
API_KINDS = frozenset({"api_call"}) | LEGACY_API_KINDS
UI_KINDS = frozenset(
    {"ui_navigate", "ui_click", "ui_fill", "ui_wait", "ui_verify", "ui_screenshot"}
)
OTHER_KINDS = frozenset({"subflow", "manual_trigger"})
ALL_KINDS = API_KINDS | UI_KINDS | OTHER_KINDS

_VERIFY_ASSERTS = frozenset({"text", "visible", "hidden", "url"})
_FLOW_ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_:-]{1,79}$")


class FlowSchemaError(ValueError):
    """Invalid node kind or config. Callers map this to HTTP 400."""


def is_ui_kind(kind: str | None) -> bool:
    return str(kind or "") in UI_KINDS


def runtime_kind(kind: str | None) -> str:
    """Kind the existing runner understands (`api_call` is an alias of `call_tool`)."""
    k = str(kind or "call_tool")
    return "call_tool" if k == "api_call" else k


def _s(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def validate_node_config(node_id: str, kind: str, config: Any) -> dict[str, Any]:
    """Return a cleaned config dict for `kind` or raise FlowSchemaError."""
    if config is None:
        config = {}
    if not isinstance(config, dict):
        raise FlowSchemaError(f"node {node_id!r}: config must be an object")
    cfg = {str(k): v for k, v in config.items()}

    def need(key: str) -> str:
        val = _s(cfg.get(key))
        if not val:
            raise FlowSchemaError(f"node {node_id!r} ({kind}): config.{key} is required")
        return val

    if kind == "ui_navigate":
        cfg["url"] = need("url")
    elif kind == "ui_click":
        cfg["selector"] = need("selector")
    elif kind == "ui_fill":
        cfg["selector"] = need("selector")
        if "value" not in cfg or cfg["value"] is None:
            raise FlowSchemaError(f"node {node_id!r} (ui_fill): config.value is required")
    elif kind == "ui_wait":
        ms = cfg.get("ms")
        if ms is not None:
            try:
                ms_i = int(ms)
            except (TypeError, ValueError):
                raise FlowSchemaError(
                    f"node {node_id!r} (ui_wait): config.ms must be an integer"
                ) from None
            if ms_i < 0:
                raise FlowSchemaError(f"node {node_id!r} (ui_wait): config.ms must be >= 0")
            cfg["ms"] = ms_i
        if not (_s(cfg.get("selector")) or cfg.get("ms") is not None or cfg.get("network_idle")):
            raise FlowSchemaError(
                f"node {node_id!r} (ui_wait): one of config.selector, config.ms, "
                "config.network_idle is required"
            )
    elif kind == "ui_verify":
        assertion = _s(cfg.get("assert")).lower()
        if assertion not in _VERIFY_ASSERTS:
            raise FlowSchemaError(
                f"node {node_id!r} (ui_verify): config.assert must be one of "
                f"{sorted(_VERIFY_ASSERTS)}"
            )
        cfg["assert"] = assertion
        if assertion in {"text", "url"}:
            cfg["expected"] = need("expected")
        if assertion in {"visible", "hidden"}:
            cfg["selector"] = need("selector")
    elif kind == "ui_screenshot":
        if cfg.get("name") is not None:
            cfg["name"] = _s(cfg["name"])
    elif kind == "subflow":
        fid = need("flow_id")
        if not _FLOW_ID_RE.match(fid):
            raise FlowSchemaError(f"node {node_id!r} (subflow): invalid config.flow_id {fid!r}")
        cfg["flow_id"] = fid
    return cfg


def normalize_kind(node_id: str, raw_kind: Any) -> str:
    kind = _s(raw_kind) or "call_tool"
    if kind not in ALL_KINDS:
        raise FlowSchemaError(
            f"node {node_id!r}: unknown kind {kind!r}. Allowed: {sorted(ALL_KINDS)}"
        )
    return kind


def ui_groups(ordered_nodes: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Split an ordered node list into contiguous runs of ui_* nodes."""
    groups: list[list[dict[str, Any]]] = []
    cur: list[dict[str, Any]] = []
    for n in ordered_nodes:
        if is_ui_kind(n.get("kind")):
            cur.append(n)
        elif cur:
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)
    return groups
