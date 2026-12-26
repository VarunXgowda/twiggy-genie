"""Phase 7 Step 1 — MCP transport compatibility unit and live local integration tests.

Verifies `mcp==2.4.1` + `httpx2==2.18.2` + `McpCommerceClient` against a real local
uvicorn `/mcp` server backed by local PostgreSQL (no orders placed, no cart mutations).
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
import httpx2
import pytest
import uvicorn
from mcp.shared.exceptions import MCPError
from mcp.types import CallToolResult, TextContent
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent.mcp_client import (
    DEFAULT_CONNECT_TIMEOUT_SECONDS,
    DEFAULT_POOL_TIMEOUT_SECONDS,
    DEFAULT_READ_TIMEOUT_SECONDS,
    DEFAULT_WRITE_TIMEOUT_SECONDS,
    McpAuthError,
    McpCommerceClient,
    McpTimeoutError,
    McpTransportError,
    _translate_error,
    build_timeout,
    normalize_call_tool_result,
)
from app.agent.service import resolve_mcp_endpoint_url
from app.api.eval import eval_rate_limiter
from app.config import Settings, get_settings
from app.db.models import Order, User
from app.db.session import create_engine_from_url
from app.main import create_app

EXPECTED_TOOL_NAMES = [
    "add_to_cart",
    "cancel_order",
    "get_menu",
    "place_order",
    "preview_order",
    "search_restaurants",
    "track_order",
    "view_cart",
]


def _get_pg_test_url() -> str | None:
    url = (
        os.environ.get("TEST_DATABASE_URL")
        or os.environ.get("DATABASE_URL")
        or get_settings().database_url
    )
    if not url:
        if os.environ.get("REQUIRE_POSTGRES_TESTS") == "1":
            pytest.fail("REQUIRE_POSTGRES_TESTS=1 but no DATABASE_URL is configured.")
        return None
    if not url.startswith("postgresql+asyncpg://"):
        pytest.fail("TEST_DATABASE_URL / DATABASE_URL must use postgresql+asyncpg://")
    return url


PG_TEST_URL = _get_pg_test_url()
requires_postgres = pytest.mark.skipif(
    PG_TEST_URL is None,
    reason="PostgreSQL TEST_DATABASE_URL/DATABASE_URL not configured",
)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@asynccontextmanager
async def _live_local_mcp() -> AsyncIterator[
    tuple[str, async_sessionmaker[AsyncSession], list[uuid.UUID]]
]:
    assert PG_TEST_URL is not None
    eval_rate_limiter.reset()
    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"
    engine = create_engine_from_url(PG_TEST_URL)
    sf = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    settings = Settings(
        app_env="test",
        database_url=PG_TEST_URL,
        public_base_url=base_url,
        allowed_hosts="127.0.0.1,localhost",
        allowed_origins="http://localhost:3000",
    )
    app = create_app(settings=settings, session_factory=sf)
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve())
    created_users: list[uuid.UUID] = []

    try:
        async with httpx.AsyncClient(base_url=base_url) as client:
            for _ in range(50):
                try:
                    resp = await client.get("/health")
                    if resp.status_code == 200:
                        break
                except Exception:
                    await asyncio.sleep(0.05)
            else:
                raise RuntimeError("Local uvicorn MCP server did not start in time.")
        yield base_url, sf, created_users
    finally:
        server.should_exit = True
        await task
        async with sf() as session:
            if created_users:
                await session.execute(delete(Order).where(Order.user_id.in_(created_users)))
                await session.execute(delete(User).where(User.id.in_(created_users)))
                await session.commit()
        await engine.dispose()


async def _issue_eval_token(base_url: str, created: list[uuid.UUID]) -> tuple[str, uuid.UUID]:
    async with httpx.AsyncClient(base_url=base_url) as client:
        tok = str(
            (
                await client.post(
                    "/api/eval/token",
                    json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru"},
                )
            ).json()["token"]
        )
        prof = (await client.get("/api/profile", headers={"Authorization": f"Bearer {tok}"})).json()
        uid = uuid.UUID(prof["user_id"])
        created.append(uid)
        return tok, uid


# --- Pure unit tests (no network, no DB) ---


def test_build_timeout_sets_cold_start_safe_values() -> None:
    timeout = build_timeout()
    assert timeout.connect == DEFAULT_CONNECT_TIMEOUT_SECONDS
    assert timeout.read == DEFAULT_READ_TIMEOUT_SECONDS
    assert timeout.write == DEFAULT_WRITE_TIMEOUT_SECONDS
    assert timeout.pool == DEFAULT_POOL_TIMEOUT_SECONDS


def test_normalize_call_tool_result_preserves_text_and_structured() -> None:
    payload = {"version": 0, "items": [], "total": 0}
    summary = "Cart has 0 item(s), total Rs 0."
    raw = CallToolResult(
        content=[TextContent(type="text", text=f"{summary}\n{json.dumps(payload)}")],
        structured_content=payload,
        is_error=False,
    )
    out = normalize_call_tool_result("view_cart", raw)
    assert out.name == "view_cart"
    assert out.is_error is False
    assert out.structured_content == payload
    assert out.data == payload
    assert summary in out.text
    assert out.error_code is None

    # Text-only JSON fallback when structured_content is omitted.
    err_payload = {"code": "NOT_FOUND", "message": "Missing."}
    err_raw = CallToolResult(
        content=[TextContent(type="text", text=json.dumps(err_payload))],
        structured_content=None,
        is_error=True,
    )
    err_out = normalize_call_tool_result("track_order", err_raw)
    assert err_out.is_error is True
    assert err_out.structured_content is None
    assert err_out.data == err_payload
    assert err_out.error_code == "NOT_FOUND"


def test_translate_error_unwraps_exception_group_and_hides_secrets() -> None:
    secret = "tg_unit_secret_do_not_expose"
    auth_exc = ExceptionGroup(
        "unhandled errors in a TaskGroup",
        [MCPError(-32000, f"HTTP 401 Unauthorized ({secret})")],
    )
    translated_auth = _translate_error(auth_exc)
    assert isinstance(translated_auth, McpAuthError)
    assert translated_auth.status_code == 401
    assert secret not in translated_auth.message

    timeout_exc = ExceptionGroup("tg", [httpx2.ReadTimeout(f"timeout {secret}")])
    translated_timeout = _translate_error(timeout_exc)
    assert isinstance(translated_timeout, McpTimeoutError)
    assert translated_timeout.status_code == 504
    assert secret not in translated_timeout.message

    conn_exc = httpx2.ConnectError(f"refused {secret}")
    translated_conn = _translate_error(conn_exc)
    assert isinstance(translated_conn, McpTransportError)
    assert secret not in translated_conn.message


def test_client_rejects_empty_endpoint_or_token() -> None:
    with pytest.raises(ValueError, match="endpoint_url"):
        McpCommerceClient("", "tg_fake")
    with pytest.raises(McpAuthError):
        McpCommerceClient("http://127.0.0.1:8000/mcp", "   ")


# --- Genuine live local MCP integration tests (read-only tools only) ---


@requires_postgres
def test_mcp_client_live_initialize_discover_view_cart_and_cleanup() -> None:
    """Connects to real local uvicorn `/mcp`, discovers 8 tools, calls `view_cart`, closes."""

    async def _run() -> None:
        async with _live_local_mcp() as (base_url, sf, created):
            token, uid = await _issue_eval_token(base_url, created)
            endpoint = f"{base_url}/mcp"

            client = McpCommerceClient(endpoint, token)
            async with client:
                assert client.is_connected is True
                tools = await client.list_tools()
                names = sorted(t.name for t in tools)
                assert len(tools) == 8
                assert names == EXPECTED_TOOL_NAMES

                by_name = {t.name: t for t in tools}
                assert by_name["place_order"].destructive is True
                assert by_name["cancel_order"].destructive is True
                assert by_name["view_cart"].read_only is True
                assert "user_id" not in by_name["view_cart"].input_schema.get("properties", {})

                vc = await client.call_tool("view_cart", {})
                assert vc.is_error is False
                assert vc.structured_content == {
                    "version": 0,
                    "restaurant": None,
                    "items": [],
                    "total": 0,
                    "eta_minutes": None,
                    "warnings": [],
                }
                assert "Cart has 0 item(s), total Rs 0." in vc.text
                # Text content contains full JSON matching structured_content.
                json_part = vc.text.split("\n", 1)[1]
                assert json.loads(json_part) == vc.structured_content
                assert vc.data == vc.structured_content

            # Context exit cleanly closes MCP session and owned httpx2 client.
            assert client.is_connected is False
            assert client.http_client_closed is True

            # Safety assertion: zero orders created for this eval user.
            async with sf() as session:
                order_count = await session.scalar(
                    select(func.count()).select_from(Order).where(Order.user_id == uid)
                )
                assert order_count == 0

    asyncio.run(_run())


@requires_postgres
def test_mcp_client_live_invalid_token_and_timeout_cleanup() -> None:
    """Invalid token raises controlled `McpAuthError`; unreachable/slow port cleans up."""

    async def _run() -> None:
        async with _live_local_mcp() as (base_url, _sf, _created):
            bad_token = "tg_invalid_test_token_value_12345"
            bad_client = McpCommerceClient(f"{base_url}/mcp", bad_token)
            with pytest.raises(McpAuthError) as exc_info:
                async with bad_client:
                    pass
            assert exc_info.value.code == "UNAUTHENTICATED"
            assert exc_info.value.status_code == 401
            assert bad_token not in exc_info.value.message
            assert bad_client.is_connected is False
            assert bad_client.http_client_closed is True

        # Timeout / unreachable server also closes owned HTTP client cleanly.
        dead_port = _free_port()
        dead_client = McpCommerceClient(
            f"http://127.0.0.1:{dead_port}/mcp",
            "tg_unused_token",
            connect_timeout=0.5,
            read_timeout=0.5,
            write_timeout=0.5,
            pool_timeout=0.5,
        )
        with pytest.raises((McpTimeoutError, McpTransportError)):
            async with dead_client:
                pass
        assert dead_client.is_connected is False
        assert dead_client.http_client_closed is True

    asyncio.run(_run())


@requires_postgres
def test_mcp_client_live_read_timeout_against_slow_server() -> None:
    """Verifies explicit read timeout fires cleanly and closes owned resources."""

    async def _slow_app(_scope: Any, _receive: Any, _send: Any) -> None:
        await asyncio.sleep(2.0)

    async def _run() -> None:
        port = _free_port()
        config = uvicorn.Config(_slow_app, host="127.0.0.1", port=port, log_level="error")
        server = uvicorn.Server(config)
        task = asyncio.create_task(server.serve())
        try:
            for _ in range(50):
                try:
                    reader, writer = await asyncio.open_connection("127.0.0.1", port)
                    writer.close()
                    await writer.wait_closed()
                    break
                except OSError:
                    await asyncio.sleep(0.05)
            else:
                raise RuntimeError("Slow test server did not bind in time.")
            client = McpCommerceClient(
                f"http://127.0.0.1:{port}/mcp",
                "tg_timeout_test",
                connect_timeout=1.0,
                read_timeout=0.2,
                write_timeout=1.0,
                pool_timeout=1.0,
            )
            with pytest.raises(McpTimeoutError) as exc_info:
                async with client:
                    pass
            assert exc_info.value.code == "MCP_TIMEOUT"
            assert exc_info.value.status_code == 504
            assert client.is_connected is False
            assert client.http_client_closed is True
        finally:
            server.should_exit = True
            await task

    asyncio.run(_run())


def test_resolve_mcp_endpoint_url_production_and_dev_rules() -> None:
    # Local development preserves default loopback URL.
    dev_cfg = Settings(app_env="development")
    assert resolve_mcp_endpoint_url(dev_cfg) == "http://127.0.0.1:8000/mcp"

    # Production honors explicit non-loopback MCP_INTERNAL_URL.
    prod_explicit = Settings(
        app_env="production",
        public_base_url="https://api.example.com",
        mcp_internal_url="https://mcp.example.com/mcp",
    )
    assert resolve_mcp_endpoint_url(prod_explicit) == "https://mcp.example.com/mcp"

    # Production never silently falls back to default loopback; derives {PUBLIC_BASE_URL}/mcp.
    prod_derived = Settings(
        app_env="production",
        public_base_url="https://api.example.com/",
        mcp_internal_url="http://127.0.0.1:8000/mcp",
    )
    assert resolve_mcp_endpoint_url(prod_derived) == "https://api.example.com/mcp"

    prod_empty = Settings(
        app_env="production",
        public_base_url="https://api.example.com",
        mcp_internal_url="",
    )
    assert resolve_mcp_endpoint_url(prod_empty) == "https://api.example.com/mcp"

    # Production fails fast if both MCP_INTERNAL_URL and PUBLIC_BASE_URL are loopback/empty.
    with pytest.raises(RuntimeError, match="MCP_INTERNAL_URL"):
        resolve_mcp_endpoint_url(
            Settings(
                app_env="production",
                public_base_url="http://127.0.0.1:8000",
                mcp_internal_url="http://127.0.0.1:8000/mcp",
            )
        )


def test_closed_port_preserves_connect_error_and_logs_without_secrets(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Closed port unwraps TaskGroup ConnectError instead of masking as CancelledError."""

    async def _run() -> None:
        dead_port = _free_port()
        secret_tok = "tg_secret_diag_token_must_not_log"
        url_with_query = f"http://127.0.0.1:{dead_port}/mcp?secret_param=should_not_log"
        client = McpCommerceClient(
            url_with_query,
            secret_tok,
            connect_timeout=0.5,
            read_timeout=0.5,
            write_timeout=0.5,
            pool_timeout=0.5,
        )
        with (
            caplog.at_level("WARNING", logger="twiggy.mcp_client"),
            pytest.raises(McpTransportError) as exc_info,
        ):
            async with client:
                pass
        assert exc_info.value.code == "MCP_TRANSPORT_ERROR"
        assert exc_info.value.status_code == 502
        assert exc_info.value.message == "Could not reach the MCP server."
        assert secret_tok not in exc_info.value.message
        assert client.is_connected is False
        assert client.http_client_closed is True

    asyncio.run(_run())

    mcp_records = [r for r in caplog.records if r.name == "twiggy.mcp_client"]
    assert len(mcp_records) == 1
    rec = mcp_records[0]
    assert rec.message == "mcp_client_error"
    assert getattr(rec, "operation", None) == "connect"
    assert getattr(rec, "endpoint_path", None) == "/mcp"
    assert "httpx2.ConnectError" in getattr(rec, "error_types", [])
    # Never log tokens, headers, or query parameters.
    serialized = f"{rec.getMessage()} {rec.__dict__}"
    assert "tg_secret_diag_token_must_not_log" not in serialized
    assert "should_not_log" not in serialized
    assert "Authorization" not in serialized


def test_mcp_client_preserves_genuine_external_cancellation() -> None:
    """Caller cancellation without a transport close_error still raises CancelledError."""

    async def _run() -> None:
        port = _free_port()
        request_received = asyncio.Event()

        async def _hang_app(scope: Any, receive: Any, send: Any) -> None:
            if scope["type"] == "lifespan":
                while True:
                    msg = await receive()
                    if msg["type"] == "lifespan.startup":
                        await send({"type": "lifespan.startup.complete"})
                    elif msg["type"] == "lifespan.shutdown":
                        await send({"type": "lifespan.shutdown.complete"})
                        return
            request_received.set()
            await asyncio.sleep(5.0)

        server = uvicorn.Server(
            uvicorn.Config(_hang_app, host="127.0.0.1", port=port, log_level="error")
        )
        srv_task = asyncio.create_task(server.serve())
        try:
            for _ in range(50):
                try:
                    reader, writer = await asyncio.open_connection("127.0.0.1", port)
                    writer.close()
                    await writer.wait_closed()
                    break
                except OSError:
                    await asyncio.sleep(0.05)
            else:
                raise RuntimeError("Hang test server did not bind in time.")
            client = McpCommerceClient(f"http://127.0.0.1:{port}/mcp", "tg_cancel_check")
            conn_task = asyncio.create_task(client.connect())
            await asyncio.wait_for(request_received.wait(), timeout=2.0)
            conn_task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await conn_task
            assert client.is_connected is False
            assert client.http_client_closed is True
        finally:
            server.should_exit = True
            await srv_task

    asyncio.run(_run())


@requires_postgres
def test_mcp_dns_rebinding_allowed_hosts_enforced_and_valid_host_succeeds() -> None:
    """DNS-rebinding protection remains active while ALLOWED_HOSTS host connects cleanly."""

    async def _run() -> None:
        assert PG_TEST_URL is not None
        eval_rate_limiter.reset()
        port = _free_port()
        engine = create_engine_from_url(PG_TEST_URL)
        sf = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
        # Only allow `127.0.0.1`, NOT `localhost`.
        settings = Settings(
            app_env="test",
            database_url=PG_TEST_URL,
            public_base_url=f"http://127.0.0.1:{port}",
            allowed_hosts="127.0.0.1",
            allowed_origins="http://localhost:3000",
        )
        app = create_app(settings=settings, session_factory=sf)
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
        srv_task = asyncio.create_task(server.serve())
        created: list[uuid.UUID] = []
        try:
            async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}") as hc:
                for _ in range(50):
                    try:
                        if (await hc.get("/health")).status_code == 200:
                            break
                    except Exception:
                        await asyncio.sleep(0.05)
                tok, _uid = await _issue_eval_token(f"http://127.0.0.1:{port}", created)

                # Valid allowed host connects cleanly.
                async with McpCommerceClient(f"http://127.0.0.1:{port}/mcp", tok) as ok_client:
                    assert len(await ok_client.list_tools()) == 8

                # Disallowed Host header is still rejected (DNS-rebinding protection intact).
                bad_host_resp = await hc.post(
                    "/mcp",
                    headers={
                        "Authorization": f"Bearer {tok}",
                        "Host": "evil.example.com",
                        "Content-Type": "application/json",
                    },
                    content=b'{"jsonrpc":"2.0","id":1,"method":"ping"}',
                )
                assert bad_host_resp.status_code == 421
        finally:
            server.should_exit = True
            await srv_task
            async with sf() as db:
                if created:
                    await db.execute(delete(Order).where(Order.user_id.in_(created)))
                    await db.execute(delete(User).where(User.id.in_(created)))
                    await db.commit()
            await engine.dispose()

    asyncio.run(_run())
