"""Unit tests for Phase 6 deployment helpers: Neon TLS URL normalization and JSON logging."""

from __future__ import annotations

import json
import logging

import pytest

from app.db.session import _build_connect_args, _require_postgres_url, is_postgres_url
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
    with pytest.raises(ValueError, match="supported PostgreSQL scheme"):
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


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("postgres://u:p@ep-x-pooler.neon.tech/neondb?sslmode=require", True),
        ("postgresql://u:p@ep-x-pooler.neon.tech/neondb?sslmode=require", True),
        ("postgresql+asyncpg://u:p@ep-x-pooler.neon.tech/neondb?ssl=require", True),
        ("", False),
        ("sqlite:///tmp/nope.db", False),
        ("mysql://u:p@host/db", False),
    ],
)
def test_is_postgres_url_matches_supported_schemes(url: str, expected: bool) -> None:
    """Shared URL helper recognizes all 3 supported PostgreSQL schemes and rejects others."""
    assert is_postgres_url(url) is expected


@pytest.mark.parametrize(
    "db_url",
    [
        "postgres://u:p@ep-x-pooler.ap-southeast-1.aws.neon.tech/neondb?sslmode=require",
        (
            "postgresql://u:p@ep-x-pooler.ap-southeast-1.aws.neon.tech/neondb"
            "?sslmode=require&channel_binding=require"
        ),
        "postgresql+asyncpg://u:p@ep-x-pooler.ap-southeast-1.aws.neon.tech/neondb?ssl=require",
    ],
)
def test_create_app_mounts_mcp_for_all_supported_postgres_schemes(db_url: str) -> None:
    """Production app mounts /mcp (401 unauth), serves /health (200), and 404s /mcp/mcp."""
    import asyncio

    import httpx

    from app.config import Settings
    from app.main import create_app

    cfg = Settings(
        app_env="production",
        database_url=db_url,
        public_base_url="https://twiggy-genie-api-i8q9.onrender.com",
        allowed_hosts="twiggy-genie-api-i8q9.onrender.com",
        allowed_origins="http://localhost:3000",
    )
    app = create_app(cfg)
    assert any(type(r).__name__ == "Mount" for r in app.routes)

    async def _check() -> None:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="https://twiggy-genie-api-i8q9.onrender.com",
        ) as client:
            health = await client.get("/health")
            assert health.status_code == 200

            mcp_unauth = await client.post(
                "/mcp",
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {},
                        "clientInfo": {"name": "test", "version": "1.0"},
                    },
                },
            )
            assert mcp_unauth.status_code == 401

            double_mount = await client.post("/mcp/mcp", json={})
            assert double_mount.status_code == 404

    asyncio.run(_check())


def test_production_startup_guard_rejects_missing_or_unsupported_db_url() -> None:
    """Production must fail fast if DATABASE_URL is missing or unsupported."""
    from app.config import Settings
    from app.main import create_app

    with pytest.raises(RuntimeError, match="DATABASE_URL is not configured"):
        create_app(Settings(app_env="production", database_url=""))

    with pytest.raises(ValueError, match="supported PostgreSQL scheme"):
        create_app(Settings(app_env="production", database_url="sqlite:///tmp/nope.db"))

    with pytest.raises(ValueError, match="supported PostgreSQL scheme"):
        create_app(Settings(app_env="development", database_url="mysql://u:p@host/db"))


def test_production_lifespan_starts_simulator_when_postgres_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Order simulator task starts in production lifespan for raw postgresql:// URLs."""
    import asyncio
    from typing import Any

    import app.main as main_mod
    from app.config import Settings

    started = False
    stopped = False

    async def _fake_simulator_loop(
        _sf: Any,
        *,
        sim_step_seconds: int,
        stop_event: asyncio.Event,
    ) -> None:
        nonlocal started, stopped
        started = True
        assert sim_step_seconds == 30
        try:
            await stop_event.wait()
        finally:
            stopped = True

    monkeypatch.setattr(main_mod, "run_simulator_loop", _fake_simulator_loop)
    cfg = Settings(
        app_env="production",
        database_url=(
            "postgresql://u:p@ep-x-pooler.ap-southeast-1.aws.neon.tech/neondb?sslmode=require"
        ),
        public_base_url="https://twiggy-genie-api-i8q9.onrender.com",
        allowed_hosts="twiggy-genie-api-i8q9.onrender.com",
        allowed_origins="http://localhost:3000",
    )
    app = main_mod.create_app(cfg)

    async def _run_lifespan() -> None:
        async with app.router.lifespan_context(app):
            await asyncio.sleep(0.05)
            assert started is True

    asyncio.run(_run_lifespan())
    assert stopped is True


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
