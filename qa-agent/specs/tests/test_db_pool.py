from common.db_pool import pool_snapshot, postgres_engine_kwargs


def test_defaults_are_small_and_attributable(monkeypatch):
    for k in ("QA_DB_POOL_SIZE", "QA_DB_MAX_OVERFLOW", "QA_DB_POOL_TIMEOUT_S", "QA_DB_IDLE_TX_TIMEOUT_MS"):
        monkeypatch.delenv(k, raising=False)
    kw = postgres_engine_kwargs("am-qa-agents-specs")
    assert kw["pool_size"] == 2 and kw["max_overflow"] == 2
    assert kw["pool_timeout"] == 15 and kw["pool_pre_ping"] is True
    assert kw["connect_args"]["application_name"] == "am-qa-agents-specs"
    assert "idle_in_transaction_session_timeout=60000" in kw["connect_args"]["options"]


def test_env_overrides_are_clamped(monkeypatch):
    monkeypatch.setenv("QA_DB_POOL_SIZE", "0")
    monkeypatch.setenv("QA_DB_MAX_OVERFLOW", "999")
    monkeypatch.setenv("QA_DB_POOL_TIMEOUT_S", "abc")
    kw = postgres_engine_kwargs("x")
    assert kw["pool_size"] == 1          # never zero
    assert kw["max_overflow"] == 50      # hard ceiling
    assert kw["pool_timeout"] == 15      # invalid -> default


def test_idle_tx_guard_can_be_disabled(monkeypatch):
    monkeypatch.setenv("QA_DB_IDLE_TX_TIMEOUT_MS", "0")
    assert "options" not in postgres_engine_kwargs("x")["connect_args"]


def test_pool_snapshot_reports_occupancy_and_survives_non_pool():
    from sqlalchemy import create_engine
    from sqlalchemy.pool import QueuePool

    eng = create_engine("sqlite://", poolclass=QueuePool, pool_size=2, max_overflow=1)
    with eng.connect():
        snap = pool_snapshot(eng)
        assert snap["checked_out"] == 1 and snap["size"] == 2
    assert pool_snapshot(object()) == {}


def test_acquire_with_backoff_retries_then_raises(monkeypatch):
    import pytest
    from sqlalchemy.exc import OperationalError

    from specs.persistence.db import engine as eng

    calls = {"n": 0}

    class FakeSession:
        def connection(self):
            calls["n"] += 1
            if calls["n"] < 3:
                raise OperationalError("x", {}, Exception("remaining connection slots are reserved"))

        def rollback(self):
            pass

    monkeypatch.setattr("time.sleep", lambda *_: None)
    eng._acquire_with_backoff(FakeSession())
    assert calls["n"] == 3

    class AlwaysFail(FakeSession):
        def connection(self):
            calls["n"] += 1
            raise OperationalError("x", {}, Exception("slots"))

    calls["n"] = 0
    with pytest.raises(OperationalError):
        eng._acquire_with_backoff(AlwaysFail())
    assert calls["n"] == 4  # bounded, original error surfaced
