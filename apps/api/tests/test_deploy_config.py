"""Unit tests for Phase 6 deployment helpers: Neon TLS URL normalization and JSON logging."""

from __future__ import annotations

import json
import logging

import pytest

from app.db.session import _build_connect_args, _require_postgres_url
from app.logging_config import JsonLineFormatter


def test_neon_tls_url_normalization() -> None:
    """Converts postgres/postgresql + sslmode/channel_binding cleanly for asyncpg."""
    neon_url = (
        "postgresql://user:p%40ss@ep-cool-pooler.ap-southeast-1.aws.neon.tech/neondb"
        "?sslmode=require&channel_binding=require"
    )
    normalized = _require_postgres_url(neon_url)
    assert normalized.startswith("postgresql+asyncpg://user:p%40ss@")
    assert "ssl=require" in normalized
    assert "sslmode=" not in normalized
    assert "channel_binding" not in normalized

    # postgres:// alias also normalizes cleanly
    alias = _require_postgres_url("postgres://u:p@host/db?sslmode=verify-full")
    assert alias == "postgresql+asyncpg://u:p@host/db?ssl=verify-full"

    # Non-Postgres URLs remain strictly rejected.
    with pytest.raises(ValueError, match="postgresql\\+asyncpg"):
        _require_postgres_url("sqlite:///tmp/nope.db")


def test_neon_pooler_disables_asyncpg_statement_cache() -> None:
    """Verify actual SQLAlchemy engine -> asyncpg dbapi -> connect() cache configuration."""
    import asyncio
    from typing import Any

    from app.db.session import create_engine_from_url

    pooled_url = (
        "postgresql://u:p@ep-cool-pooler.ap-southeast-1.aws.neon.tech/neondb"
        "?sslmode=require&channel_binding=require"
    )
    direct_url = "postgresql://u:p@ep-cool.ap-southeast-1.aws.neon.tech/neondb?sslmode=require"
    local_url = "postgresql://u:p@localhost:5432/twiggy_genie"

    assert _build_connect_args(_require_postgres_url(pooled_url)) == {
        "statement_cache_size": 0,
        "prepared_statement_cache_size": 0,
    }
    assert _build_connect_args(_require_postgres_url(direct_url)) == {}
    assert _build_connect_args(_require_postgres_url(local_url)) == {}

    class _SentinelError(Exception):
        pass

    async def _capture_connect_path(db_url: str) -> tuple[dict[str, Any], dict[str, Any]]:
        """Invoke real engine.connect() and spy on both SQLAlchemy dbapi and asyncpg kwargs."""
        engine = create_engine_from_url(db_url)
        dbapi: Any = engine.sync_engine.dialect.dbapi
        assert dbapi is not None
        seen_dbapi: dict[str, Any] = {}
        seen_asyncpg: dict[str, Any] = {}
        orig_connect = dbapi.connect

        async def _spy_asyncpg_connect(*_args: Any, **kw: Any) -> Any:
            seen_asyncpg.update(kw)
            raise _SentinelError

        def _spy_dbapi_connect(*args: Any, **kw: Any) -> Any:
            seen_dbapi.update(kw)
            kw["async_creator_fn"] = _spy_asyncpg_connect
            return orig_connect(*args, **kw)

        dbapi.connect = _spy_dbapi_connect
        try:
            with pytest.raises(_SentinelError):
                async with engine.connect():
                    pass
        finally:
            dbapi.connect = orig_connect
            await engine.dispose()
        return seen_dbapi, seen_asyncpg

    # Pooled Neon: both caches disabled; prepared_statement_cache_size popped BEFORE asyncpg.
    p_dbapi, p_asyncpg = asyncio.run(_capture_connect_path(pooled_url))
    assert p_dbapi["prepared_statement_cache_size"] == 0
    assert p_dbapi["statement_cache_size"] == 0
    assert "prepared_statement_cache_size" not in p_asyncpg
    assert p_asyncpg["statement_cache_size"] == 0
    assert p_asyncpg["ssl"] == "require"
    assert "channel_binding" not in p_asyncpg

    # Direct Neon: caches NOT overridden; TLS still preserved.
    d_dbapi, d_asyncpg = asyncio.run(_capture_connect_path(direct_url))
    assert "prepared_statement_cache_size" not in d_dbapi
    assert "statement_cache_size" not in d_dbapi
    assert "prepared_statement_cache_size" not in d_asyncpg
    assert "statement_cache_size" not in d_asyncpg
    assert d_asyncpg["ssl"] == "require"

    # Local PostgreSQL: caches NOT overridden.
    l_dbapi, l_asyncpg = asyncio.run(_capture_connect_path(local_url))
    assert "prepared_statement_cache_size" not in l_dbapi
    assert "statement_cache_size" not in l_dbapi
    assert "prepared_statement_cache_size" not in l_asyncpg
    assert "statement_cache_size" not in l_asyncpg


def test_json_line_formatter_outputs_safe_structured_fields() -> None:
    """Emits valid JSON-line log records with request metadata and no secret keys."""
    formatter = JsonLineFormatter()
    record = logging.LogRecord(
        name="twiggy.http",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="http_request",
        args=(),
        exc_info=None,
    )
    record.request_id = "req123"
    record.method = "GET"
    record.path = "/health"
    record.status = 200
    record.outcome = "ok"
    record.latency_ms = 1.25
    # Even if a caller accidentally passes a sensitive extra, formatter must not emit it.
    record.token = "tg_secret_should_never_log"

    parsed = json.loads(formatter.format(record))
    assert parsed["request_id"] == "req123"
    assert parsed["status"] == 200
    assert parsed["latency_ms"] == 1.25
    assert "token" not in parsed
    assert "tg_secret_should_never_log" not in json.dumps(parsed)
