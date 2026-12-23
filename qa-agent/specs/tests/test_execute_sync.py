from __future__ import annotations

import asyncio

from specs.security.acl import Caller
from specs.services import execute_svc


def test_execute_run_sync_from_running_event_loop(monkeypatch) -> None:
    async def fake_execute_run(body, *, caller):
        return {"service": body.service, "caller_role": caller.role}

    monkeypatch.setattr(execute_svc, "execute_run", fake_execute_run)

    async def invoke_from_loop():
        return execute_svc.execute_run_sync(
            service="am-analysis",
            audience="developer",
            caller=Caller(role="developer"),
        )

    result = asyncio.run(invoke_from_loop())

    assert result == {"service": "am-analysis", "caller_role": "developer"}
