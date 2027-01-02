"""Read-only Grafana datasource queries for run-scoped logs and workload metrics.

Used when the tool-agent ``observe`` path is unavailable. It reuses the Grafana
resource already connected in the QA credential store (base URL + token) and only
issues GET queries through Grafana's datasource proxy. Nothing is written.

Rules enforced here:
* missing evidence is ``None`` / "N/R" — never 0;
* nothing synthetic: every value comes from a datasource response;
* every failed query is recorded in ``collection.errors`` (no secrets);
* log lines are scrubbed for obvious credentials before leaving the service.
"""
from __future__ import annotations

import asyncio
import os
import re
import time
from datetime import datetime, timezone
from typing import Any

SCHEMA = "observability_evidence/v1"
SOURCE = "grafana-datasource-proxy"
SOURCE_DIRECT = "prometheus-loki-read-api"

_SECRET_RE = re.compile(
    r"(?i)(authorization|bearer|token|secret|password|passwd|api[_-]?key|cookie)"
    r"([\"'\s:=]+)((?:bearer|basic)\s+)?([^\s\"',;}]{4,})"
)


def scrub_line(text: str) -> str:
    return _SECRET_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}[REDACTED]", text)


def _parse_epoch(value: Any) -> float | None:
    if isinstance(value, (int, float)) and value > 0:
        return float(value)
    if isinstance(value, str) and value.strip():
        try:
            dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    return None


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _esc(value: str) -> str:
    return re.escape(value).replace("\\-", "-")


def service_regex(service: str) -> str:
    return f"{_esc(service.strip())}.*"


def namespace_regex(environment: str | None) -> str:
    override = (os.getenv("OBS_K8S_NAMESPACE_REGEX") or "").strip()
    if override:
        return override
    env = (environment or "").strip().lower()
    if env in {"dev", "preprod", "prod"}:
        return f".*-{env}"
    return ".+"


class GrafanaDirect:
    """Tiny async client over Grafana's datasource proxy (GET only)."""

    def __init__(self, *, environment: str | None = None, timeout: float = 15.0):
        from specs.security.credential_store import (
            resolve_app_credential,
            resolve_grafana_base,
        )

        from specs.security.credential_store import resolve_prometheus_base

        self.base = resolve_grafana_base(env=environment)
        rec = resolve_app_credential("grafana", env=environment) or {}
        self._token = str(rec.get("token") or "").strip()
        # Direct read-only query endpoints (non-secret, configured per env).
        self.prom_base = resolve_prometheus_base(env=environment)
        self.loki_base = (os.getenv("LOKI_URL") or "").strip().rstrip("/")
        self.timeout = timeout
        self._uids: dict[str, str] = {}

    @property
    def configured(self) -> bool:
        return bool(self.prom_base or self.loki_base or (self.base and self._token))

    @property
    def source(self) -> str:
        if self.prom_base or self.loki_base:
            return SOURCE_DIRECT
        return SOURCE

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}", "Accept": "application/json"}

    async def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        import httpx

        async with httpx.AsyncClient(timeout=self.timeout, follow_redirects=False) as c:
            resp = await c.get(
                f"{self.base}{path}", params=params, headers=self._headers()
            )
        if resp.status_code >= 400:
            raise RuntimeError(f"grafana_http_{resp.status_code}")
        return resp.json()

    async def _get_abs(self, url: str, params: dict[str, Any]) -> Any:
        import httpx

        async with httpx.AsyncClient(timeout=self.timeout, follow_redirects=False) as c:
            resp = await c.get(url, params=params, headers={"Accept": "application/json"})
        if resp.status_code >= 400:
            raise RuntimeError(f"http_{resp.status_code}")
        return resp.json()

    async def datasource_uid(self, kind: str) -> str:
        """Datasource uid for type ``kind`` (env override, listing, then default)."""
        if kind in self._uids:
            return self._uids[kind]
        env_uid = (os.getenv(f"GRAFANA_{kind.upper()}_DATASOURCE_UID") or "").strip()
        if env_uid:
            self._uids[kind] = env_uid
            return env_uid
        try:
            listing = await self._get("/api/datasources")
            for ds in listing if isinstance(listing, list) else []:
                if ds.get("type") == kind and ds.get("uid"):
                    self._uids[kind] = str(ds["uid"])
                    return self._uids[kind]
        except Exception:  # noqa: BLE001 - listing may be forbidden for viewers
            pass
        self._uids[kind] = kind
        return kind

    async def prom_instant(self, query: str, at: float) -> list[dict[str, Any]]:
        params = {"query": query, "time": f"{at:.3f}"}
        if self.prom_base:
            data = await self._get_abs(f"{self.prom_base}/api/v1/query", params)
        else:
            uid = await self.datasource_uid("prometheus")
            data = await self._get(
                f"/api/datasources/proxy/uid/{uid}/api/v1/query", params
            )
        if data.get("status") != "success":
            raise RuntimeError("prometheus_query_failed")
        return list((data.get("data") or {}).get("result") or [])

    async def loki_range(
        self, query: str, start: float, end: float, limit: int
    ) -> list[dict[str, Any]]:
        params = {
            "query": query,
            "start": str(int(start * 1e9)),
            "end": str(int(end * 1e9)),
            "limit": str(limit),
            "direction": "backward",
        }
        if self.loki_base:
            data = await self._get_abs(
                f"{self.loki_base}/loki/api/v1/query_range", params
            )
        else:
            uid = await self.datasource_uid("loki")
            data = await self._get(
                f"/api/datasources/proxy/uid/{uid}/loki/api/v1/query_range", params
            )
        if data.get("status") != "success":
            raise RuntimeError("loki_query_failed")
        return list((data.get("data") or {}).get("result") or [])


def _scalar(rows: list[dict[str, Any]]) -> float | None:
    """Sum of sample values, or None when the series is absent (missing != 0)."""
    vals: list[float] = []
    for row in rows:
        try:
            vals.append(float(row["value"][1]))
        except (KeyError, IndexError, TypeError, ValueError):
            continue
    return sum(vals) if vals else None


def _by_pod(rows: list[dict[str, Any]]) -> dict[str, float]:
    out: dict[str, float] = {}
    for row in rows:
        pod = (row.get("metric") or {}).get("pod")
        try:
            val = float(row["value"][1])
        except (KeyError, IndexError, TypeError, ValueError):
            continue
        if pod:
            out[str(pod)] = val
    return out


def _fmt_cpu(cores: float | None) -> str | None:
    return None if cores is None else f"{cores:.3f} cores"


def _fmt_mem(b: float | None) -> str | None:
    if b is None:
        return None
    return f"{b / (1024 * 1024):.0f} MiB"


def _fmt_num(v: float | None) -> str | None:
    return None if v is None else f"{v:.0f}"


async def collect_workload_evidence(
    *,
    run_id: str | None,
    service: str | None,
    environment: str | None,
    started_at: Any,
    finished_at: Any,
    trace_id: str | None = None,
    client: GrafanaDirect | None = None,
) -> dict[str, Any]:
    """Build an ``observability_evidence/v1`` document for one finished run."""
    t0 = time.monotonic()
    svc = (service or "").strip()
    start = _parse_epoch(started_at)
    end = _parse_epoch(finished_at)
    ns = namespace_regex(environment)
    evidence: dict[str, Any] = {
        "schema": SCHEMA,
        "identity": {
            "run_id": run_id,
            "service": svc or None,
            "environment": environment,
            "namespace": None,
            "deployment": None,
            "trace_id": trace_id,
        },
        "windows": {},
        "workload": {},
        "collection": {
            "mode": "live",
            "source": SOURCE,
            "status": "missing",
            "errors": [],
            "collected_at": _iso(time.time()),
        },
        "missing_signals": [],
    }
    coll = evidence["collection"]

    def finish(status: str) -> dict[str, Any]:
        coll["status"] = status
        coll["duration_ms"] = int((time.monotonic() - t0) * 1000)
        return evidence

    if not svc or start is None or end is None or end <= start:
        coll["errors"].append("run_scope_incomplete")
        evidence["missing_signals"] = ["service", "run_window"]
        return finish("missing")

    client = client or GrafanaDirect(environment=environment)
    coll["source"] = getattr(client, "source", SOURCE)
    if not client.configured:
        coll["errors"].append("observability_source_not_configured")
        evidence["missing_signals"] = ["metrics_source"]
        return finish("missing")

    window_s = max(60, int(end - start))
    rng = f"{window_s}s"
    sel = f'namespace=~"{ns}",pod=~"{service_regex(svc)}"'
    cont = f'{sel},container!="",container!="POD"'
    dep = f'namespace=~"{ns}",deployment=~"{service_regex(svc)}"'
    evidence["windows"] = {
        "run": {"start": _iso(start), "end": _iso(end), "seconds": int(end - start)}
    }

    queries: dict[str, str] = {
        "ready": f"sum(kube_deployment_status_replicas_ready{{{dep}}})",
        "desired": f"sum(kube_deployment_spec_replicas{{{dep}}})",
        "cpu": f"sum(rate(container_cpu_usage_seconds_total{{{cont}}}[{rng}]))",
        "mem": f"sum(max_over_time(container_memory_working_set_bytes{{{cont}}}[{rng}]))",
        "restarts": f"sum(increase(kube_pod_container_status_restarts_total{{{sel}}}[{rng}]))",
        "pod_cpu": f"sum by (pod) (rate(container_cpu_usage_seconds_total{{{cont}}}[{rng}]))",
        "pod_mem": f"sum by (pod) (max_over_time(container_memory_working_set_bytes{{{cont}}}[{rng}]))",
        "pod_restarts": f"sum by (pod) (kube_pod_container_status_restarts_total{{{sel}}})",
        "pod_restart_delta": f"sum by (pod) (increase(kube_pod_container_status_restarts_total{{{sel}}}[{rng}]))",
        "pod_ready": f'sum by (pod) (kube_pod_status_ready{{{sel},condition="true"}})',
    }

    async def run_one(name: str, q: str) -> tuple[str, list[dict[str, Any]] | None]:
        try:
            return name, await client.prom_instant(q, end)
        except Exception as exc:  # noqa: BLE001
            coll["errors"].append(f"{name}:{str(exc)[:80]}")
            return name, None

    results = dict(await asyncio.gather(*(run_one(n, q) for n, q in queries.items())))
    if all(v is None for v in results.values()):
        evidence["missing_signals"] = ["prometheus"]
        return finish("missing")

    def sc(name: str) -> float | None:
        rows = results.get(name)
        return None if rows is None else _scalar(rows)

    ready, desired = sc("ready"), sc("desired")
    workload = evidence["workload"]
    workload["ready_replicas"] = (
        f"{ready:.0f}/{desired:.0f}"
        if ready is not None and desired is not None
        else None
    )
    workload["cpu"] = _fmt_cpu(sc("cpu"))
    workload["memory"] = _fmt_mem(sc("mem"))
    workload["restart_delta"] = _fmt_num(sc("restarts"))

    pod_cpu = _by_pod(results.get("pod_cpu") or [])
    pod_mem = _by_pod(results.get("pod_mem") or [])
    pod_rs = _by_pod(results.get("pod_restarts") or [])
    pod_rd = _by_pod(results.get("pod_restart_delta") or [])
    pod_ready = _by_pod(results.get("pod_ready") or [])
    names = sorted(set(pod_cpu) | set(pod_mem) | set(pod_rs) | set(pod_ready))
    workload["pods"] = [
        {
            "name": n,
            "ready": None if n not in pod_ready else ("true" if pod_ready[n] >= 1 else "false"),
            "phase": None,
            "cpu": _fmt_cpu(pod_cpu.get(n)),
            "memory": _fmt_mem(pod_mem.get(n)),
            "restarts": _fmt_num(pod_rs.get(n)),
            "restart_delta": _fmt_num(pod_rd.get(n)),
        }
        for n in names
    ]
    missing = [
        key
        for key in ("ready_replicas", "cpu", "memory", "restart_delta")
        if workload.get(key) is None
    ]
    if not workload["pods"]:
        missing.append("pods")
    evidence["missing_signals"] = missing
    coll["missing_signals"] = missing
    if len(missing) == 5:
        return finish("missing")
    return finish("complete" if not missing and not coll["errors"] else "partial")


def _loki_selectors(service: str, environment: str | None) -> list[str]:
    svc = service_regex(service)
    ns = namespace_regex(environment)
    label = (os.getenv("GRAFANA_LOKI_SERVICE_LABEL") or "application").strip() or "application"
    return [
        f'{{{label}=~"{svc}",namespace=~"{ns}"}}',
        f'{{pod=~"{svc}",namespace=~"{ns}"}}',
        f'{{{label}=~"{svc}"}}',
        f'{{service=~"{svc}"}}',
    ]


async def fetch_service_logs(
    *,
    service: str,
    environment: str | None,
    started_at: Any,
    finished_at: Any,
    limit: int = 100,
    trace_id: str | None = None,
    client: GrafanaDirect | None = None,
) -> dict[str, Any]:
    """Service-scoped Loki lines inside the run window (read-only)."""
    start, end = _parse_epoch(started_at), _parse_epoch(finished_at)
    if not (service or "").strip() or start is None or end is None:
        return {"available": False, "reason": "run_scope_incomplete", "lines": [], "count": 0}
    client = client or GrafanaDirect(environment=environment)
    if not client.configured:
        return {"available": False, "reason": "observability_source_not_configured", "lines": [], "count": 0}
    # Small padding: pods log slightly before/after the k6 window.
    start, end = start - 5, end + 30
    last_reason = "no_log_streams"
    tried: list[str] = []
    for selector in _loki_selectors(service, environment):
        tried.append(selector)
        try:
            streams = await client.loki_range(selector, start, end, limit)
        except Exception as exc:  # noqa: BLE001
            last_reason = str(exc)[:80]
            continue
        lines: list[dict[str, Any]] = []
        for stream in streams:
            labels = stream.get("stream") if isinstance(stream.get("stream"), dict) else None
            for pair in stream.get("values") or []:
                if isinstance(pair, (list, tuple)) and len(pair) >= 2:
                    lines.append(
                        {
                            "ts": pair[0],
                            "message": scrub_line(str(pair[1]))[:4000],
                            "labels": labels,
                        }
                    )
        if lines:
            lines.sort(key=lambda r: str(r["ts"]))
            lines = lines[-limit:]
            return {
                "available": True,
                "scope": "service",
                "service": service,
                "query": selector,
                "via": getattr(client, "source", SOURCE),
                "window": {"start": _iso(start), "end": _iso(end)},
                "lines": lines,
                "count": len(lines),
            }
    return {
        "available": False,
        "reason": last_reason,
        "scope": "service",
        "service": service,
        "tried_selectors": tried,
        "lines": [],
        "count": 0,
    }


# --- lazy, persisted evidence for finished runs -------------------------------

_RETRY_AFTER_S = 90.0
_last_attempt: dict[str, float] = {}
_locks: dict[str, asyncio.Lock] = {}


async def ensure_run_evidence(row: dict[str, Any], *, timeout: float = 25.0) -> None:
    """Attach (and persist) ``observability_evidence`` for a finished run.

    No-op when evidence already exists, the run is still running, or a recent
    attempt failed. Mutates ``row`` in place; never raises.
    """
    try:
        if not isinstance(row, dict) or row.get("observability_evidence"):
            return
        rid = str(row.get("id") or "")
        if not rid or not row.get("finished_at") or not row.get("service"):
            return
        status = str(row.get("status") or "").lower()
        if status in {"running", "queued", "pending", "starting"}:
            return
        now = time.monotonic()
        if now - _last_attempt.get(rid, -1e9) < _RETRY_AFTER_S:
            return
        lock = _locks.setdefault(rid, asyncio.Lock())
        async with lock:
            if row.get("observability_evidence"):
                return
            _last_attempt[rid] = time.monotonic()
            evidence = await asyncio.wait_for(
                collect_workload_evidence(
                    run_id=rid,
                    service=row.get("service"),
                    environment=row.get("environment"),
                    started_at=row.get("started_at"),
                    finished_at=row.get("finished_at"),
                    trace_id=row.get("trace_id"),
                ),
                timeout=timeout,
            )
            if evidence["collection"]["status"] == "missing":
                # Do not persist "nothing": show it for this response only.
                row["observability_evidence"] = evidence
                return
            row["observability_evidence"] = evidence
            from specs.persistence.run_store import update_run

            await asyncio.to_thread(update_run, rid, {"observability_evidence": evidence})
    except Exception:  # noqa: BLE001
        return
