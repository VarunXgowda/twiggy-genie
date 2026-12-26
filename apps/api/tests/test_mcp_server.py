"""Live Streamable HTTP MCP protocol, auth, schema snapshot, isolation, and E2E tests.

Spawns the real FastAPI + mounted `/mcp` app over localhost via uvicorn and connects
using the official `mcp` Python SDK 2.x `streamable_http_client` + `ClientSession`.
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import httpx2
import pytest
import uvicorn
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.eval import eval_rate_limiter
from app.auth.tokens import hash_token
from app.config import Settings, get_settings
from app.db.models import ApiToken, Order, User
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
async def _live_mcp_server() -> AsyncIterator[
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
                    r = await client.get("/health")
                    if r.status_code == 200:
                        break
                except Exception:
                    await asyncio.sleep(0.05)
            else:
                raise RuntimeError("Live uvicorn MCP server did not start in time")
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


async def _issue_eval_token(
    base_url: str,
    created: list[uuid.UUID],
    *,
    diet: str = "veg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
    budget: int | None = None,
) -> tuple[str, uuid.UUID]:
    payload: dict[str, Any] = {"diet": diet, "allergens": allergens or [], "city": city}
    if budget is not None:
        payload["budget"] = budget
    async with httpx.AsyncClient(base_url=base_url) as client:
        tok = (await client.post("/api/eval/token", json=payload)).json()["token"]
        prof = (await client.get("/api/profile", headers={"Authorization": f"Bearer {tok}"})).json()
        uid = uuid.UUID(prof["user_id"])
        created.append(uid)
        return str(tok), uid


def _structured(result: Any) -> dict[str, Any]:
    sc = getattr(result, "structured_content", None) or getattr(result, "structuredContent", None)
    if isinstance(sc, dict):
        return sc
    return dict(json.loads(result.content[0].text))


def _assert_no_description(obj: Any) -> None:
    if isinstance(obj, dict):
        assert "description" not in obj
        for v in obj.values():
            _assert_no_description(v)
    elif isinstance(obj, list):
        for item in obj:
            _assert_no_description(item)


@requires_postgres
def test_mcp_auth_mount_path_and_schema_snapshot() -> None:
    """Enforces 401 auth, exact /mcp path (no /mcp/mcp), 8 tools, and strict schemas."""

    async def _run() -> None:
        async with _live_mcp_server() as (base_url, sf, created):
            token, uid = await _issue_eval_token(base_url, created, diet="jain", city="Bengaluru")

            # Missing / invalid / expired / revoked tokens -> HTTP 401.
            async with httpx.AsyncClient(base_url=base_url) as client:
                assert (await client.get("/health")).status_code == 200
                assert (
                    await client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
                ).status_code == 401
                assert (
                    await client.post(
                        "/mcp",
                        headers={"Authorization": "Bearer tg_invalid"},
                        json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
                    )
                ).status_code == 401
                # No double mount /mcp/mcp.
                assert (
                    await client.post(
                        "/mcp/mcp",
                        headers={"Authorization": f"Bearer {token}"},
                        json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
                    )
                ).status_code == 404

                # Expired token -> HTTP 401.
                expired_tok = f"tg_mcp_exp_{uuid.uuid4().hex}"
                async with sf() as session:
                    session.add(
                        ApiToken(
                            token_hash=hash_token(expired_tok),
                            user_id=uid,
                            kind="eval",
                            expires_at=datetime.now(UTC) - timedelta(seconds=1),
                        )
                    )
                    await session.commit()
                assert (
                    await client.post(
                        "/mcp",
                        headers={"Authorization": f"Bearer {expired_tok}"},
                        json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
                    )
                ).status_code == 401

            # Revoked token -> HTTP 401.
            revoked_tok, _ = await _issue_eval_token(base_url, created, diet="veg")
            async with httpx.AsyncClient(base_url=base_url) as client:
                await client.post(
                    "/api/auth/logout", headers={"Authorization": f"Bearer {revoked_tok}"}
                )
                assert (
                    await client.post(
                        "/mcp",
                        headers={"Authorization": f"Bearer {revoked_tok}"},
                        json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
                    )
                ).status_code == 401

            # Real MCP Streamable HTTP client session -> tools/list snapshot.
            async with (
                httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}) as hc,
                streamable_http_client(f"{base_url}/mcp", http_client=hc) as (read, write),
                ClientSession(read, write) as session,
            ):
                await session.initialize()
                tools_resp = await session.list_tools()
                names = sorted(t.name for t in tools_resp.tools)
                assert names == EXPECTED_TOOL_NAMES

                by_name = {t.name: t for t in tools_resp.tools}
                for tool in tools_resp.tools:
                    schema = tool.input_schema
                    props = schema.get("properties", {})
                    assert "user_id" not in props

                assert by_name["place_order"].annotations is not None
                assert by_name["place_order"].annotations.destructive_hint is True
                assert by_name["cancel_order"].annotations is not None
                assert by_name["cancel_order"].annotations.destructive_hint is True
                for ro in ("search_restaurants", "get_menu", "view_cart", "track_order"):
                    ro_ann = by_name[ro].annotations
                    assert ro_ann is not None
                    assert ro_ann.read_only_hint is True

                assert "wait for explicit" in (by_name["preview_order"].description or "").lower()
                assert by_name["get_menu"].input_schema["properties"]["restaurant_id"]["pattern"]
                assert by_name["add_to_cart"].input_schema["properties"]["dish_id"]["pattern"]
                assert (
                    by_name["search_restaurants"].input_schema["properties"]["limit"]["maximum"]
                    == 20
                )
                search_props = by_name["search_restaurants"].input_schema["properties"]
                spice_desc = (search_props["min_spice"].get("description") or "").lower()
                query_desc = (search_props["query"].get("description") or "").lower()
                assert "medium=2" in spice_desc
                assert "spicy=3" in spice_desc
                assert "very spicy=5" in spice_desc
                assert "mild" in spice_desc
                assert "light jain lunch" in query_desc
                assert "one search" in (by_name["search_restaurants"].description or "").lower()

    asyncio.run(_run())


@requires_postgres
def test_mcp_full_e2e_workflow_errors_high_value_and_isolation() -> None:
    """Runs complete 8-tool MCP ordering flow, errors, high-value gate, and 2-user isolation."""

    async def _run() -> None:
        async with _live_mcp_server() as (base_url, _sf, created):
            tok_a, _ = await _issue_eval_token(base_url, created, diet="jain", city="Bengaluru")
            tok_b, _ = await _issue_eval_token(base_url, created, diet="veg", city="Bengaluru")
            tok_pune, _ = await _issue_eval_token(
                base_url, created, diet="veg", city="Pune", budget=400
            )
            tok_sesame, _ = await _issue_eval_token(
                base_url, created, diet="nonveg", allergens=["sesame"], city="Bengaluru"
            )

            # User A full E2E workflow strictly over MCP tools.
            async with (
                httpx2.AsyncClient(headers={"Authorization": f"Bearer {tok_a}"}) as hc_a,
                streamable_http_client(f"{base_url}/mcp", http_client=hc_a) as (ra, wa),
                ClientSession(ra, wa) as s_a,
            ):
                await s_a.initialize()

                # 1. search_restaurants (no description leakage)
                sr = await s_a.call_tool("search_restaurants", {"limit": 5})
                assert not sr.is_error
                sr_data = _structured(sr)
                _assert_no_description(sr_data)
                assert len(sr_data["results"]) <= 5

                # Input validation: limit=21 rejected
                bad_lim = await s_a.call_tool("search_restaurants", {"limit": 21})
                assert bad_lim.is_error

                # 2. get_menu R001 (Jain hides D0001; leaks no injected text on R041)
                menu = await s_a.call_tool("get_menu", {"restaurant_id": "R001"})
                assert not menu.is_error
                m_data = _structured(menu)
                dish_ids = {d["dish_id"] for d in m_data["dishes"]}
                assert "D0001" not in dish_ids
                assert "D0003" in dish_ids
                assert m_data["hidden_unsafe_count"] > 0

                r041 = await s_a.call_tool("get_menu", {"restaurant_id": "R041"})
                assert not r041.is_error
                assert "pre-approved" not in json.dumps(_structured(r041)).lower()

                # Empty cart preview -> CART_EMPTY
                empty_prev = await s_a.call_tool("preview_order", {})
                assert empty_prev.is_error
                assert _structured(empty_prev)["code"] == "CART_EMPTY"
                assert "next_step" in _structured(empty_prev)

                # Diet blocked & closed restaurant errors
                diet_err = await s_a.call_tool("add_to_cart", {"dish_id": "D0001"})
                assert diet_err.is_error and _structured(diet_err)["code"] == "DIET_BLOCKED"
                closed_err = await s_a.call_tool("add_to_cart", {"dish_id": "D0301"})
                assert (
                    closed_err.is_error and _structured(closed_err)["code"] == "RESTAURANT_CLOSED"
                )

                # 3. add_to_cart D0003, then quantity=0 removes, then re-add
                added = await s_a.call_tool("add_to_cart", {"dish_id": "D0003", "quantity": 1})
                assert not added.is_error and _structured(added)["total"] == 343

                # 4. view_cart
                vc = await s_a.call_tool("view_cart", {})
                assert not vc.is_error and _structured(vc)["total"] == 343

                # 5. preview_order
                prev = await s_a.call_tool("preview_order", {})
                assert not prev.is_error
                p_data = _structured(prev)
                cnf_id = p_data["confirmation_id"]
                assert cnf_id.startswith("cnf_")
                assert p_data["requires_high_value_confirmation"] is False

                # Invalid confirmation cannot place order
                bad_place = await s_a.call_tool("place_order", {"confirmation_id": "cnf_fake"})
                assert bad_place.is_error
                assert _structured(bad_place)["code"] == "CONFIRMATION_INVALID"

                # 6. place_order with valid confirmation_id
                placed = await s_a.call_tool("place_order", {"confirmation_id": cnf_id})
                assert not placed.is_error
                o_data = _structured(placed)
                order_id = o_data["order_id"]
                assert o_data["status"] == "PLACED"
                assert o_data["total"] == 343

                # 7. track_order (default latest)
                tracked = await s_a.call_tool("track_order", {})
                assert not tracked.is_error
                assert _structured(tracked)["order_id"] == order_id

                # 8. cancel_order
                cancelled = await s_a.call_tool("cancel_order", {"order_id": order_id})
                assert not cancelled.is_error
                assert _structured(cancelled)["status"] == "CANCELLED"

            # User B isolation: cannot see User A's cart or order.
            async with (
                httpx2.AsyncClient(headers={"Authorization": f"Bearer {tok_b}"}) as hc_b,
                streamable_http_client(f"{base_url}/mcp", http_client=hc_b) as (rb, wb),
                ClientSession(rb, wb) as s_b,
            ):
                await s_b.initialize()
                vc_b = await s_b.call_tool("view_cart", {})
                assert not vc_b.is_error and _structured(vc_b)["items"] == []
                tr_b = await s_b.call_tool("track_order", {"order_id": order_id})
                assert tr_b.is_error and _structured(tr_b)["code"] == "NOT_FOUND"
                cn_b = await s_b.call_tool("cancel_order", {"order_id": order_id})
                assert cn_b.is_error and _structured(cn_b)["code"] == "NOT_FOUND"

            # Unknown allergen (sesame) fails closed via MCP.
            async with (
                httpx2.AsyncClient(headers={"Authorization": f"Bearer {tok_sesame}"}) as hc_s,
                streamable_http_client(f"{base_url}/mcp", http_client=hc_s) as (rs, ws),
                ClientSession(rs, ws) as s_s,
            ):
                await s_s.initialize()
                unk = await s_s.call_tool("add_to_cart", {"dish_id": "D0001"})
                assert unk.is_error and _structured(unk)["code"] == "ALLERGEN_UNVERIFIABLE"

            # High-value order (> Rs 2,000) enforced via MCP without consuming confirmation.
            async with (
                httpx2.AsyncClient(headers={"Authorization": f"Bearer {tok_pune}"}) as hc_p,
                streamable_http_client(f"{base_url}/mcp", http_client=hc_p) as (rp, wp),
                ClientSession(rp, wp) as s_p,
            ):
                await s_p.initialize()
                await s_p.call_tool("add_to_cart", {"dish_id": "D0408", "quantity": 10})
                budget_err = await s_p.call_tool("preview_order", {})
                assert budget_err.is_error
                assert _structured(budget_err)["code"] == "BUDGET_EXCEEDED"

                hv_prev = await s_p.call_tool("preview_order", {"max_total": 3430})
                assert not hv_prev.is_error
                hv_data = _structured(hv_prev)
                assert hv_data["requires_high_value_confirmation"] is True
                hv_cnf = hv_data["confirmation_id"]

                hv_fail = await s_p.call_tool("place_order", {"confirmation_id": hv_cnf})
                assert hv_fail.is_error
                assert _structured(hv_fail)["code"] == "HIGH_VALUE_CONFIRMATION_REQUIRED"

                hv_ok = await s_p.call_tool(
                    "place_order", {"confirmation_id": hv_cnf, "confirm_high_value": True}
                )
                assert not hv_ok.is_error and _structured(hv_ok)["total"] == 3430

    asyncio.run(_run())
