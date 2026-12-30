from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Generator, Literal

import os
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from specs.config import settings

StoreMode = Literal["json", "dual", "db"]

_engine: Engine | None = None
_SessionLocal: sessionmaker[Session] | None = None


def store_mode() -> StoreMode:
    mode = (settings.spt_store or "db").strip().lower()
    if mode not in {"json", "dual", "db"}:
        return "db"
    return mode  # type: ignore[return-value]


def database_url() -> str:
    if settings.spt_database_url:
        url = settings.spt_database_url.strip()
        # Image ships psycopg3; bare postgresql:// defaults to psycopg2 in SQLAlchemy.
        if url.startswith("postgresql://"):
            return "postgresql+psycopg://" + url[len("postgresql://") :]
        if url.startswith("postgres://"):
            return "postgresql+psycopg://" + url[len("postgres://") :]
        return url
    path = Path(settings.data_dir) / "spt.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{path.resolve().as_posix()}"


def get_engine() -> Engine:
    global _engine, _SessionLocal
    if _engine is not None:
        return _engine
    url = database_url()
    kwargs: dict = {"future": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
    else:
        from common.db_pool import postgres_engine_kwargs

        kwargs.update(postgres_engine_kwargs("am-qa-agents-specs"))
    _engine = create_engine(url, **kwargs)
    if url.startswith("sqlite"):

        @event.listens_for(_engine, "connect")
        def _sqlite_pragma(dbapi_conn, _connection_record):  # type: ignore[no-untyped-def]
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA busy_timeout=30000")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.close()

    _SessionLocal = sessionmaker(bind=_engine, autoflush=False, autocommit=False, future=True)
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    get_engine()
    assert _SessionLocal is not None
    return _SessionLocal


def _acquire_with_backoff(session: Session, *, attempts: int = 4) -> None:
    """Acquire the first connection, backing off on transient capacity errors.

    The shared dev Postgres periodically has no free slots. Retry a few times with
    exponential backoff (0.5s, 1s, 2s) and then raise the original error: failures
    are surfaced, never swallowed, and timeouts are not inflated.
    """
    import logging
    import time

    from sqlalchemy.exc import OperationalError, TimeoutError as PoolTimeout

    log = logging.getLogger(__name__)
    for attempt in range(attempts):
        try:
            session.connection()
            return
        except (OperationalError, PoolTimeout) as exc:
            if attempt == attempts - 1:
                raise
            delay = 0.5 * (2**attempt)
            log.warning("db connection unavailable (attempt %s/%s), retry in %.1fs: %s",
                        attempt + 1, attempts, delay, str(exc).splitlines()[0][:160])
            session.rollback()
            time.sleep(delay)


@contextmanager
def get_session() -> Generator[Session, None, None]:
    factory = get_session_factory()
    session = factory()
    try:
        _acquire_with_backoff(session)
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def init_db() -> None:
    """Create tables (Alembic-compatible Base). Safe to call repeatedly."""
    from specs.persistence.db.models import Base

    engine = get_engine()
    Base.metadata.create_all(bind=engine, checkfirst=True)


def dispose_engine() -> None:
    global _engine, _SessionLocal
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _SessionLocal = None


def db_health() -> dict:
    mode = store_mode()
    if mode == "json":
        return {"store": mode, "db": "skipped", "ok": True}
    try:
        engine = get_engine()
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {
            "store": mode,
            "db": "ok",
            "ok": True,
            "url_scheme": database_url().split(":", 1)[0],
            "pool": __import__("common.db_pool", fromlist=["pool_snapshot"]).pool_snapshot(engine),
        }
    except Exception as exc:
        return {"store": mode, "db": "error", "ok": False, "error": str(exc)}
