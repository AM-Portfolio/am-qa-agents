"""Import ui-test catalog flows (steps / graph) into authored unified flows.

Catalog steps are human-readable documentation strings, not executable actions
(see ui_flow_catalog.py). The importer therefore produces ui_* nodes whose
config is a visible, editable PLACEHOLDER (`config.imported = true`); execution
still happens by running the bound profile (`config.profile` / `ui_profile`).

Idempotent: deterministic ids, existing flows are left untouched unless
`overwrite=True` (so user edits made in the unified editor are never lost).
"""
from __future__ import annotations

import re
from typing import Any

from specs.flows.authored_store import AuthoredFlowError, get_authored, upsert_authored

IMPORT_TAG = "imported:ui-catalog"
_TRIGGERS = frozenset({"__manual_trigger__", "manual_trigger", "start"})
_SLUG_RE = re.compile(r"[^A-Za-z0-9_]+")


def authored_id_for(ui_id: str) -> str:
    base = str(ui_id).strip()
    return base if base.upper().startswith("UI_") else f"UI_{base}"


def _node_id(index: int, label: str) -> str:
    slug = _SLUG_RE.sub("_", label.strip().lower()).strip("_")[:40] or "step"
    return f"s{index + 1:02d}_{slug}"


def classify_step(label: str, *, verification: bool = False) -> tuple[str, dict[str, Any]]:
    """Heuristic label -> (kind, placeholder config). Always flagged imported."""
    text = label.strip()
    low = text.lower()
    base: dict[str, Any] = {"imported": True}
    if verification:
        return "ui_verify", {**base, "assert": "text", "expected": text}
    if low.startswith(("navigate", "open", "go to", "visit")):
        return "ui_navigate", {**base, "url": "{{target_url}}"}
    if low.startswith("wait"):
        return "ui_wait", {**base, "network_idle": True}
    if "screenshot" in low:
        return "ui_screenshot", {**base, "name": text}
    if low.startswith(("fill", "enter", "type")):
        return "ui_fill", {**base, "selector": f"text={text}", "value": ""}
    return "ui_click", {**base, "selector": f"text={text}"}


def _ordered_graph_nodes(graph: dict[str, Any]) -> list[dict[str, Any]]:
    nodes = [n for n in graph.get("nodes") or [] if isinstance(n, dict)]
    by_id = {str(n.get("id")): n for n in nodes}
    outs: dict[str, list[str]] = {}
    for e in graph.get("edges") or []:
        if isinstance(e, dict) and e.get("from") and e.get("to"):
            outs.setdefault(str(e["from"]), []).append(str(e["to"]))
    start = next(
        (i for i, n in by_id.items() if i in _TRIGGERS or n.get("kind") == "manual_trigger"),
        None,
    )
    order: list[str] = []
    if start:
        cur, seen = start, {start}
        while outs.get(cur):
            nxt = outs[cur][0]
            if nxt in seen:
                break
            seen.add(nxt)
            order.append(nxt)
            cur = nxt
    if not order:
        order = [
            i for i, n in by_id.items() if i not in _TRIGGERS and n.get("kind") != "manual_trigger"
        ]
    return [by_id[i] for i in order if i in by_id]


def build_authored_doc(flow: dict[str, Any]) -> dict[str, Any]:
    """Convert one merged catalog flow row into an authored-flow upsert document."""
    ui_id = str(flow.get("id") or "").strip()
    runs_as = str(flow.get("runs_as") or ui_id)
    items: list[tuple[str, bool]] = []  # (label, is_verification)
    graph = flow.get("graph") if isinstance(flow.get("graph"), dict) else None
    if graph:
        for n in _ordered_graph_nodes(graph):
            label = str(n.get("label") or n.get("id") or "").strip()
            if label:
                items.append((label, str(n.get("kind")) == "verification"))
    else:
        items = [(str(s), False) for s in flow.get("steps") or [] if str(s).strip()]
        items += [(str(v), True) for v in flow.get("verifications") or [] if str(v).strip()]
    if not items:
        raise AuthoredFlowError(f"catalog flow {ui_id!r} has no steps to import")

    nodes: list[dict[str, Any]] = []
    for i, (label, is_ver) in enumerate(items):
        kind, cfg = classify_step(label, verification=is_ver)
        if i == 0:
            cfg = {**cfg, "profile": runs_as}
        nodes.append({"id": _node_id(i, label), "kind": kind, "label": label, "config": cfg})
    return {
        "id": authored_id_for(ui_id),
        "title": str(flow.get("label") or ui_id),
        "group": str(flow.get("group") or "ui").lower(),
        "category": "ui",
        "description": str(flow.get("summary") or ""),
        "tags": ["ui", IMPORT_TAG, f"ui-profile:{runs_as}"],
        "ui_profile": runs_as,
        "nodes": nodes,
    }


def _same(existing: dict[str, Any], doc: dict[str, Any]) -> bool:
    def sig(d: dict[str, Any]) -> list[Any]:
        return [
            (n.get("id"), n.get("kind"), n.get("label"), n.get("config"))
            for n in d.get("nodes") or []
        ]

    return sig(existing) == sig(doc) and existing.get("title") == doc.get("title")


def import_ui_catalog(
    *,
    overwrite: bool = False,
    only: list[str] | None = None,
    catalog: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Import catalog flows. Returns {created, updated, unchanged, skipped, errors}."""
    if catalog is None:
        from specs.ui_bridge.ui_catalog_store import merge_catalog
        from specs.ui_bridge.ui_flow_catalog import build_ui_flow_catalog

        catalog = merge_catalog(build_ui_flow_catalog(agent_online=False))
    want = {str(x) for x in only} if only else None
    report: dict[str, list[Any]] = {
        "created": [],
        "updated": [],
        "unchanged": [],
        "skipped": [],
        "errors": [],
    }
    for flow in catalog.get("flows") or []:
        ui_id = str(flow.get("id") or "")
        if not ui_id or (want is not None and ui_id not in want):
            continue
        try:
            doc = build_authored_doc(flow)
            fid = doc["id"]
            existing = get_authored(fid)
            if existing is None:
                upsert_authored(doc, flow_id=fid)
                report["created"].append(fid)
            elif _same(existing, doc):
                report["unchanged"].append(fid)
            elif overwrite:
                upsert_authored(doc, flow_id=fid)
                report["updated"].append(fid)
            else:
                report["skipped"].append(fid)
        except AuthoredFlowError as exc:
            report["errors"].append({"id": ui_id, "error": str(exc)})
    report["total"] = sum(len(v) for k, v in report.items() if k != "errors")  # type: ignore[assignment]
    return report
