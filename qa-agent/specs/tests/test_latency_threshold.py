from __future__ import annotations

from specs.load.script_generator import generate_k6_script
from specs.persistence.trace_store import _checks_passed, _request_path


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
    assert "timeout: '3s'" in script
    assert "response <= 3000ms" in script
    assert "runCheck(res, api.checks, durationMs)" in script
    assert "api.resolved_path || api.path" in script


def test_debug_trace_uses_resolved_path_parameters():
    assert (
        _request_path(
            {"path": "/quotes/{symbol}", "resolved_path": "/quotes/INFY"}
        )
        == "/quotes/INFY"
    )
