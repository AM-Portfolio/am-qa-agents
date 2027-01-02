"""Run-scoped Grafana evidence/logs: scoping, missing != 0, redaction, fallback."""
from __future__ import annotations

import pytest

from specs.observability import grafana_direct as gd
from specs.observability.obs_logs import fetch_obs_logs

START = "2027-01-02T11:07:10+00:00"
END = "2027-01-02T11:07:53+00:00"


class FakeClient:
    configured = True

    def __init__(self, prom=None, loki=None, fail=()):
        self.prom, self.loki, self.fail = prom or {}, loki or {}, fail
        self.queries: list[str] = []

    async def prom_instant(self, query, at):
        self.queries.append(query)
        for key, rows in self.prom.items():
            if key in query:
                if key in self.fail:
                    raise RuntimeError("grafana_http_502")
                return rows
        return []

    async def loki_range(self, query, start, end, limit):
        self.queries.append(query)
        return self.loki.get(query.split(",")[0], [])


def _v(val, **metric):
    return {"metric": metric, "value": [1, str(val)]}


@pytest.mark.asyncio
async def test_evidence_values_and_scoping():
    fc = FakeClient(
        prom={
            "kube_deployment_status_replicas_ready": [_v(2)],
            "kube_deployment_spec_replicas": [_v(2)],
            "by (pod) (rate(container_cpu": [_v(0.2, pod="am-parser-1"), _v(0.11, pod="am-parser-2")],
            "sum(rate(container_cpu": [_v(0.31)],
            "by (pod) (max_over_time": [_v(200 * 1048576, pod="am-parser-1")],
            "sum(max_over_time": [_v(412 * 1048576)],
            "by (pod) (increase": [_v(0, pod="am-parser-1")],
            "sum(increase": [_v(0)],
        }
    )
    ev = await gd.collect_workload_evidence(
        run_id="r1", service="am-parser", environment="dev",
        started_at=START, finished_at=END, client=fc,
    )
    w = ev["workload"]
    assert w["ready_replicas"] == "2/2"
    assert w["cpu"] == "0.310 cores" and w["memory"] == "412 MiB"
    # a real zero stays "0", it is not treated as missing
    assert w["restart_delta"] == "0"
    assert {p["name"] for p in w["pods"]} == {"am-parser-1", "am-parser-2"}
    assert all('pod=~"am-parser.*"' in q or 'deployment=~"am-parser.*"' in q for q in fc.queries)
    assert all('namespace=~".*-dev"' in q for q in fc.queries)
    assert ev["collection"]["source"] == gd.SOURCE  # FakeClient has no .source
    assert ev["windows"]["run"]["seconds"] == 43


@pytest.mark.asyncio
async def test_missing_series_is_none_not_zero():
    ev = await gd.collect_workload_evidence(
        run_id="r1", service="am-parser", environment="dev",
        started_at=START, finished_at=END, client=FakeClient(prom={}),
    )
    assert ev["workload"]["cpu"] is None
    assert ev["workload"]["memory"] is None
    assert ev["workload"]["restart_delta"] is None
    assert ev["collection"]["status"] == "missing"
    assert "pods" in ev["missing_signals"]


@pytest.mark.asyncio
async def test_failed_query_recorded_and_partial():
    fc = FakeClient(
        prom={"sum(rate(container_cpu": [_v(0.5)], "kube_deployment_status_replicas_ready": []},
    )
    ev = await gd.collect_workload_evidence(
        run_id="r1", service="svc", environment="dev",
        started_at=START, finished_at=END, client=fc,
    )
    assert ev["collection"]["status"] == "partial"
    assert ev["workload"]["cpu"] == "0.500 cores"
    assert ev["workload"]["ready_replicas"] is None


@pytest.mark.asyncio
async def test_no_service_or_window_is_missing():
    ev = await gd.collect_workload_evidence(
        run_id="r", service="", environment="dev",
        started_at=START, finished_at=END, client=FakeClient(),
    )
    assert ev["collection"]["status"] == "missing"
    assert "run_scope_incomplete" in ev["collection"]["errors"]


def test_scrub_line_redacts_credentials():
    out = gd.scrub_line('auth Authorization: Bearer abc.def.ghi password=hunter2 ok')
    assert "abc.def" not in out and "hunter2" not in out and "ok" in out


def test_service_regex_escapes():
    assert gd.service_regex("a.b-c") == "a\\.b-c.*"


@pytest.mark.asyncio
async def test_service_logs_fall_through_selectors():
    sel = '{application=~"am-parser.*"'
    fc = FakeClient(loki={sel: [{"stream": {"pod": "p"}, "values": [["2", "token=abcdef12 hi"], ["1", "first"]]}]})
    out = await gd.fetch_service_logs(
        service="am-parser", environment="dev", started_at=START,
        finished_at=END, client=fc,
    )
    assert out["available"] and out["count"] == 2
    assert [l["message"] for l in out["lines"]][0] == "first"
    assert "abcdef12" not in out["lines"][1]["message"]


@pytest.mark.asyncio
async def test_service_logs_empty_is_unavailable_with_reason():
    out = await gd.fetch_service_logs(
        service="am-parser", environment="dev", started_at=START,
        finished_at=END, client=FakeClient(),
    )
    assert out["available"] is False and out["count"] == 0 and out["reason"]


@pytest.mark.asyncio
async def test_fetch_obs_logs_falls_back_to_grafana(monkeypatch):
    monkeypatch.delenv("QA_AGENT_SKIP_OBSERVE", raising=False)

    async def ta(**_):
        return {"available": False, "reason": "http_502", "lines": [], "count": 0}

    async def gf(**kw):
        return {"available": True, "lines": [{"message": "m"}], "count": 1, "scope": "service"}

    monkeypatch.setattr("specs.observability.obs_logs._fetch_via_tool_agent", ta)
    monkeypatch.setattr("specs.observability.grafana_direct.fetch_service_logs", gf)
    out = await fetch_obs_logs(
        trace_id="t", started_at=START, finished_at=END, service="am-parser", environment="dev"
    )
    assert out["available"] and out["scope"] == "service"
    assert out["tool_agent_reason"] == "http_502"


@pytest.mark.asyncio
async def test_ensure_run_evidence_skips_running_and_existing():
    row = {"id": "x", "service": "s", "finished_at": END, "status": "running"}
    await gd.ensure_run_evidence(row)
    assert "observability_evidence" not in row
    row2 = {"id": "y", "observability_evidence": {"a": 1}}
    await gd.ensure_run_evidence(row2)
    assert row2["observability_evidence"] == {"a": 1}
