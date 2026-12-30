"""Bounded, attributable Postgres pool settings for QA-side engines.

The shared dev Postgres runs out of connection slots. QA keeps its own footprint
small and measurable: a fixed small pool, fail-fast checkout (no hidden waits),
connections tagged with ``application_name`` so ``pg_stat_activity`` can be
attributed per engine, and a per-connection idle-in-transaction guard that only
affects QA's own sessions (shared server settings are never touched).
"""
from __future__ import annotations

import os
from typing import Any


def _int_env(name: str, default: int, *, lo: int = 0, hi: int = 50) -> int:
    try:
        v = int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))


def postgres_engine_kwargs(app_name: str) -> dict[str, Any]:
    """Keyword arguments for ``create_engine`` against Postgres."""
    idle_tx_ms = _int_env("QA_DB_IDLE_TX_TIMEOUT_MS", 60000, lo=0, hi=3_600_000)
    options = f"-c idle_in_transaction_session_timeout={idle_tx_ms}" if idle_tx_ms else ""
    connect_args: dict[str, Any] = {
        "application_name": app_name,
        "connect_timeout": _int_env("QA_DB_CONNECT_TIMEOUT_S", 10, lo=1, hi=60),
    }
    if options:
        connect_args["options"] = options
    return {
        "pool_size": _int_env("QA_DB_POOL_SIZE", 2, lo=1),
        "max_overflow": _int_env("QA_DB_MAX_OVERFLOW", 2, lo=0),
        # Fail fast with a clear error instead of queueing silently behind a
        # starved pool; callers back off and retry.
        "pool_timeout": _int_env("QA_DB_POOL_TIMEOUT_S", 15, lo=1, hi=120),
        "pool_recycle": 300,
        "pool_pre_ping": True,
        "connect_args": connect_args,
    }


def pool_snapshot(engine: Any) -> dict[str, Any]:
    """Current pool occupancy for health/diagnostics (no credentials)."""
    pool = getattr(engine, "pool", None)
    if pool is None or not hasattr(pool, "checkedout"):
        return {}
    try:
        return {
            "size": pool.size(),
            "checked_out": pool.checkedout(),
            "overflow": pool.overflow(),
            "checked_in": pool.checkedin(),
        }
    except Exception:  # noqa: BLE001
        return {}
