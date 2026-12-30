from __future__ import annotations

from specs.load.script_generator import generate_k6_script
from specs.persistence.trace_store import (
    _checks_passed,
    _metrics_by_api_name,
    _request_path,
)


def test_status_and_three_second_latency_are_both_required():
    assert _checks_passed(200, ["status_2xx"], 3000)
    assert not _checks_passed(200, ["status_2xx"], 3000.01)
    assert not _checks_passed(403, ["status_2xx"], 500)


def test_generated_k6_script_checks_response_duration():
    script = generate_k6_script(
        [
            {
                "id": "quote",
                "method": "GET",
                "path": "/quotes/{symbol}",
                "resolved_path": "/quotes/INFY",
            }
        ],
        service="test-service",
        vus=1,
        duration="1s",
        iterations=1,
    )

    assert "const MAX_RESPONSE_TIME_MS = 3000;" in script
    assert "const REQUEST_TIMEOUT = '120s';" in script
    assert "timeout: REQUEST_TIMEOUT" in script
    assert "new Counter('spt_slow_' + s)" in script
    assert "response <= 3000ms" in script
    assert "runCheck(res, api.checks, durationMs, api)" in script
    assert "api.resolved_path || api.path" in script


def test_debug_trace_uses_resolved_path_parameters():
    assert (
        _request_path(
            {"path": "/quotes/{symbol}", "resolved_path": "/quotes/INFY"}
        )
        == "/quotes/INFY"
    )


def test_per_api_summary_retains_slow_calls_and_status_distribution():
    summary = {
        "metrics": {
            "spt_reqs_quote": {"values": {"count": 5}},
            "spt_fails_quote": {"values": {"count": 1}},
            "spt_slow_quote": {"values": {"count": 1}},
            "spt_status2xx_quote": {"values": {"count": 4}},
            "spt_status5xx_quote": {"values": {"count": 1}},
            "spt_dur_quote": {"values": {"avg": 1250, "max": 4200, "p(95)": 3300}},
        }
    }
    row = _metrics_by_api_name(summary)["quote"]
    assert row["request_count"] == 5
    assert row["fail_count"] == 1
    assert row["over_3000_count"] == 1
    assert row["http_status_counts"] == {"2xx": 4, "5xx": 1}
    assert row["duration_max_ms"] == 4200
