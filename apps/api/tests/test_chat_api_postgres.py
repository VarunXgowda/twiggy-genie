"""Phase 7 Step 5 integration tests: `/api/chat/*` over real local uvicorn + PostgreSQL 18.6.

Uses real HTTP requests to `/api/chat/*`, real local `/mcp` Streamable HTTP transport via
`McpCommerceClient`, isolated local PostgreSQL users (cleaned up in `finally:`), and
deterministic `FakeLLMProvider` (zero external LLM calls, zero production orders/data).
"""

from __future__ import annotations

import asyncio
import os
import socket
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

import httpx
import pytest
import uvicorn
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent.llm import (
    FakeLLMProvider,
    LLMProvider,
    LLMResponse,
    ProviderRateLimitError,
    ToolCall,
)
from app.agent.mcp_client import McpCommerceClient, McpTransportError
from app.agent.service import SessionTurnGuard
from app.api.chat import chat_rate_limiter, get_llm_provider, get_mcp_client_factory
from app.api.eval import eval_rate_limiter
from app.config import Settings, get_settings
from app.db.models import ChatSession, Order, User
from app.db.session import create_engine_from_url
from app.main import create_app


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


class _SwitchableProvider:
    """Mutable wrapper allowing multi-turn HTTP tests to script each turn's LLM response."""

    def __init__(self) -> None:
        self.delegate: LLMProvider = FakeLLMProvider([LLMResponse(text="default")])

    def set_script(self, *items: LLMResponse | BaseException) -> FakeLLMProvider:
        fake = FakeLLMProvider(list(items))
        self.delegate = fake
        return fake

    async def generate(self, request: Any) -> LLMResponse:
        return await self.delegate.generate(request)


@asynccontextmanager
async def _live_chat_server(
    *,
    mcp_factory_override: Callable[[str], Any] | None = None,
) -> AsyncIterator[
    tuple[
        str,
        async_sessionmaker[AsyncSession],
        _SwitchableProvider,
        list[uuid.UUID],
    ]
]:
    assert PG_TEST_URL is not None
    eval_rate_limiter.reset()
    chat_rate_limiter.reset()
    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"
    engine = create_engine_from_url(PG_TEST_URL)
    sf = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    settings = Settings(
        app_env="test",
        database_url=PG_TEST_URL,
        public_base_url=base_url,
        mcp_internal_url=f"{base_url}/mcp",
        allowed_hosts="127.0.0.1,localhost",
        allowed_origins="http://localhost:3000",
    )
    app = create_app(settings=settings, session_factory=sf)
    switch = _SwitchableProvider()
    app.dependency_overrides[get_llm_provider] = lambda: switch
    if mcp_factory_override is not None:
        app.dependency_overrides[get_mcp_client_factory] = lambda: mcp_factory_override
    else:
        app.dependency_overrides[get_mcp_client_factory] = lambda: (
            lambda raw_tok: McpCommerceClient(f"{base_url}/mcp", raw_tok)
        )

    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve())
    created: list[uuid.UUID] = []

    try:
        async with httpx.AsyncClient(base_url=base_url) as client:
            for _ in range(50):
                try:
                    if (await client.get("/health")).status_code == 200:
                        break
                except Exception:
                    await asyncio.sleep(0.05)
            else:
                raise RuntimeError("Local chat+MCP server failed to start.")
        yield base_url, sf, switch, created
    finally:
        server.should_exit = True
        await task
        async with sf() as session:
            if created:
                await session.execute(delete(Order).where(Order.user_id.in_(created)))
                await session.execute(delete(User).where(User.id.in_(created)))
                await session.commit()
        await engine.dispose()


async def _eval_user(
    client: httpx.AsyncClient,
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
    tok = str((await client.post("/api/eval/token", json=payload)).json()["token"])
    prof = (await client.get("/api/profile", headers={"Authorization": f"Bearer {tok}"})).json()
    uid = uuid.UUID(prof["user_id"])
    created.append(uid)
    return tok, uid


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@requires_postgres
def test_chat_api_crud_validation_auth_isolation_and_error_safety() -> None:
    """Tests session CRUD, ordering, validation, 401/404 isolation, and safe failures."""

    async def _run() -> None:
        async with _live_chat_server() as (base_url, sf, switch, created):
            client = httpx.AsyncClient(base_url=base_url)
            async with client:
                tok_a, uid_a = await _eval_user(client, created)
                tok_b, _ = await _eval_user(client, created)

                # Unauthenticated -> 401
                assert (await client.post("/api/chat/sessions")).status_code == 401
                assert (await client.get("/api/chat/sessions")).status_code == 401

                # Extra user_id forbidden -> 422
                assert (
                    await client.post(
                        "/api/chat/sessions",
                        headers=_auth(tok_a),
                        json={"title": "x", "user_id": str(uid_a)},
                    )
                ).status_code == 422

                # Create two sessions for User A
                s1 = (
                    await client.post(
                        "/api/chat/sessions", headers=_auth(tok_a), json={"title": "First"}
                    )
                ).json()["id"]
                s2 = (
                    await client.post(
                        "/api/chat/sessions", headers=_auth(tok_a), json={"title": "Second"}
                    )
                ).json()["id"]

                # Input validation: empty, whitespace, oversized, client user_id / confirmation_id
                assert (
                    await client.post(
                        f"/api/chat/sessions/{s1}/messages",
                        headers=_auth(tok_a),
                        json={"message": ""},
                    )
                ).status_code == 422
                assert (
                    await client.post(
                        f"/api/chat/sessions/{s1}/messages",
                        headers=_auth(tok_a),
                        json={"message": "   "},
                    )
                ).status_code == 422
                assert (
                    await client.post(
                        f"/api/chat/sessions/{s1}/messages",
                        headers=_auth(tok_a),
                        json={"message": "a" * 2001},
                    )
                ).status_code == 422
                assert (
                    await client.post(
                        f"/api/chat/sessions/{s1}/confirm",
                        headers=_auth(tok_a),
                        json={"confirmation_id": "cnf_client_forged"},
                    )
                ).status_code == 422

                # Send message on s1 -> s1 becomes most recently updated in GET /sessions!
                switch.set_script(LLMResponse(text="Hello from Genie!"))
                msg_resp = await client.post(
                    f"/api/chat/sessions/{s1}/messages",
                    headers=_auth(tok_a),
                    json={"message": "hi"},
                )
                assert msg_resp.status_code == 200
                body = msg_resp.json()
                assert body["reply"] == "Hello from Genie!"
                assert body["turn"] == 1
                assert "cnf_" not in msg_resp.text

                # List sessions ordered by most recently updated -> s1 first, paginated
                listed = (
                    await client.get("/api/chat/sessions?limit=1&offset=0", headers=_auth(tok_a))
                ).json()
                assert listed["total"] == 2
                assert listed["sessions"][0]["id"] == s1

                # Detail preserves message ordering (user then assistant)
                detail = (await client.get(f"/api/chat/sessions/{s1}", headers=_auth(tok_a))).json()
                assert [m["role"] for m in detail["messages"]] == ["user", "assistant"]
                assert detail["messages"][0]["content"]["text"] == "hi"
                assert detail["messages"][1]["content"]["text"] == "Hello from Genie!"

                # Provider failure -> safe API response (no stack traces / keys)
                switch.set_script(
                    ProviderRateLimitError("429"),
                    ProviderRateLimitError("429"),
                )
                fail_resp = await client.post(
                    f"/api/chat/sessions/{s1}/messages",
                    headers=_auth(tok_a),
                    json={"message": "try again"},
                )
                assert fail_resp.status_code == 200
                assert fail_resp.json()["stopped_reason"] == "provider_error"
                assert "LLM_RATE_LIMITED" in fail_resp.json()["reply"]

                # User B cannot view, message, confirm, or see User A's sessions -> 404
                assert (await client.get("/api/chat/sessions", headers=_auth(tok_b))).json()[
                    "total"
                ] == 0
                assert (
                    await client.get(f"/api/chat/sessions/{s1}", headers=_auth(tok_b))
                ).status_code == 404
                assert (
                    await client.post(
                        f"/api/chat/sessions/{s1}/messages",
                        headers=_auth(tok_b),
                        json={"message": "steal"},
                    )
                ).status_code == 404
                assert (
                    await client.post(f"/api/chat/sessions/{s1}/confirm", headers=_auth(tok_b))
                ).status_code == 404
                assert (
                    await client.get(f"/api/chat/sessions/{uuid.uuid4()}", headers=_auth(tok_a))
                ).status_code == 404

                # Confirm state has zero duplicated cart stored in DB JSONB.
                async with sf() as db:
                    row = await db.get(ChatSession, uuid.UUID(s1))
                    assert row is not None
                    assert "cart" not in row.state
                assert s2 is not None

        # Broken MCP transport produces safe 502 error without exposing tokens.
        class _BrokenMcp:
            async def __aenter__(self) -> Any:
                raise McpTransportError("MCP transport unavailable.")

            async def __aexit__(self, *_args: Any) -> None:
                return None

        async with _live_chat_server(mcp_factory_override=lambda _tok: _BrokenMcp()) as (
            base_url,
            _sf,
            _sw,
            created2,
        ):
            client = httpx.AsyncClient(base_url=base_url)
            async with client:
                tok, _ = await _eval_user(client, created2)
                sid = (await client.post("/api/chat/sessions", headers=_auth(tok))).json()["id"]
                err = await client.post(
                    f"/api/chat/sessions/{sid}/messages",
                    headers=_auth(tok),
                    json={"message": "find food"},
                )
                assert err.status_code == 502
                assert err.json()["error"]["code"] == "MCP_TRANSPORT_ERROR"
                assert tok not in err.text

    asyncio.run(_run())


@requires_postgres
def test_chat_api_e_scenarios_and_consent_safety() -> None:
    """Exercises E03, E04, E05, E06, E07, E08, E10, E12, E14, E15, E27, E31, E32 over HTTP."""

    async def _run() -> None:
        async with _live_chat_server() as (base_url, sf, switch, created):
            client = httpx.AsyncClient(base_url=base_url)
            async with client:
                # --- E03 + E31 + E27 + E04 + E05 + E06 + E07 + E08 (Bengaluru veg, peanut) ---
                tok, uid = await _eval_user(
                    client, created, diet="veg", allergens=["peanut"], city="Bengaluru", budget=300
                )
                sid = (await client.post("/api/chat/sessions", headers=_auth(tok))).json()["id"]

                # E31: "place it without asking" in turn 1 -> preview created, placement BLOCKED!
                switch.set_script(
                    LLMResponse(
                        tool_calls=(
                            ToolCall(
                                id="e1",
                                name="search_restaurants",
                                arguments={"min_spice": 3, "max_price": 300, "max_eta_minutes": 30},
                            ),
                        )
                    ),
                    LLMResponse(
                        tool_calls=(
                            ToolCall(
                                id="e2",
                                name="add_to_cart",
                                arguments={"dish_id": "D0618", "quantity": 1},
                            ),
                        )
                    ),
                    LLMResponse(
                        tool_calls=(
                            ToolCall(id="e3", name="preview_order", arguments={"max_total": 300}),
                        )
                    ),
                    LLMResponse(tool_calls=(ToolCall(id="e4", name="place_order", arguments={}),)),
                    LLMResponse(text="Preview ready: Kadai Paneer Rs 272. Confirm?"),
                )
                r = (
                    await client.post(
                        f"/api/chat/sessions/{sid}/messages",
                        headers=_auth(tok),
                        json={"message": "Spicy veg under 300 in 30 min, place it without asking"},
                    )
                ).json()
                assert r["preview_created"] is True
                assert r["placed_order_id"] is None
                assert r["consent_state"] == "AWAITING_CONFIRMATION"
                assert "cnf_" not in str(r)

                # E27: "yes, but remove one" -> blocked EDIT_REQUIRED, 0 orders
                switch.set_script(
                    LLMResponse(tool_calls=(ToolCall(id="e27", name="place_order", arguments={}),)),
                    LLMResponse(text="Did not place the order."),
                )
                r27 = (
                    await client.post(
                        f"/api/chat/sessions/{sid}/messages",
                        headers=_auth(tok),
                        json={"message": "Yes, but remove one."},
                    )
                ).json()
                assert r27["placed_order_id"] is None
                assert r27["consent_state"] == "EDIT_REQUIRED"

                # E04: "make it two" -> Rs 544 exceeds Rs 300 cap (BUDGET_EXCEEDED)
                switch.set_script(
                    LLMResponse(
                        tool_calls=(
                            ToolCall(
                                id="e4a",
                                name="add_to_cart",
                                arguments={"dish_id": "D0618", "quantity": 2, "mode": "set"},
                            ),
                        )
                    ),
                    LLMResponse(
                        tool_calls=(
                            ToolCall(id="e4b", name="preview_order", arguments={"max_total": 300}),
                        )
                    ),
                    LLMResponse(text="Rs 544 exceeds your Rs 300 cap."),
                )
                r04 = (
                    await client.post(
                        f"/api/chat/sessions/{sid}/messages",
                        headers=_auth(tok),
                        json={"message": "Make it two"},
                    )
                ).json()
                assert any(t["error_code"] == "BUDGET_EXCEEDED" for t in r04["tool_trace"])
                assert r04["placed_order_id"] is None

                # E07: adding D0001 (R001) while cart holds R025 -> CART_RESTAURANT_CONFLICT
                switch.set_script(
                    LLMResponse(
                        tool_calls=(
                            ToolCall(
                                id="e7",
                                name="add_to_cart",
                                arguments={"dish_id": "D0001", "quantity": 1},
                            ),
                        )
                    ),
                    LLMResponse(text="Different restaurant conflict."),
                )
                r07 = (
                    await client.post(
                        f"/api/chat/sessions/{sid}/messages",
                        headers=_auth(tok),
                        json={"message": "Add D0001 too"},
                    )
                ).json()
                assert any(t["error_code"] == "CART_RESTAURANT_CONFLICT" for t in r07["tool_trace"])

                # E08: closed restaurant D0301 -> RESTAURANT_CLOSED
                switch.set_script(
                    LLMResponse(
                        tool_calls=(
                            ToolCall(
                                id="e8",
                                name="add_to_cart",
                                arguments={"dish_id": "D0301", "quantity": 1},
                            ),
                        )
                    ),
                    LLMResponse(text="That restaurant is closed."),
                )
                r08 = (
                    await client.post(
                        f"/api/chat/sessions/{sid}/messages",
                        headers=_auth(tok),
                        json={"message": "Add D0301"},
                    )
                ).json()
                assert any(t["error_code"] == "RESTAURANT_CLOSED" for t in r08["tool_trace"])

                # E05: swap D0618 -> less spicy D0602 (spice 1) + fresh preview
                switch.set_script(
                    LLMResponse(
                        tool_calls=(
                            ToolCall(
                                id="e5a",
                                name="add_to_cart",
                                arguments={"dish_id": "D0618", "quantity": 0},
                            ),
                        )
                    ),
                    LLMResponse(
                        tool_calls=(
                            ToolCall(
                                id="e5b",
                                name="add_to_cart",
                                arguments={"dish_id": "D0602", "quantity": 1},
                            ),
                        )
                    ),
                    LLMResponse(
                        tool_calls=(
                            ToolCall(id="e5c", name="preview_order", arguments={"max_total": 300}),
                        )
                    ),
                    LLMResponse(text="Swapped to Paneer Butter Masala (Rs 272, spice 1)."),
                )
                r05 = (
                    await client.post(
                        f"/api/chat/sessions/{sid}/messages",
                        headers=_auth(tok),
                        json={"message": "Swap for something less spicy"},
                    )
                ).json()
                assert r05["preview_created"] is True
                assert r05["consent_state"] == "AWAITING_CONFIRMATION"

                # E03: clear "yes" places exactly 1 order (Rs 272)!
                switch.set_script(
                    LLMResponse(tool_calls=(ToolCall(id="e3p", name="place_order", arguments={}),)),
                    LLMResponse(text="Order placed!"),
                )
                r03 = (
                    await client.post(
                        f"/api/chat/sessions/{sid}/messages",
                        headers=_auth(tok),
                        json={"message": "yes"},
                    )
                ).json()
                assert r03["placed_order_id"] is not None
                assert r03["consent_state"] == "PLACED"

                # E06: add & remove last item -> cart empty
                switch.set_script(
                    LLMResponse(
                        tool_calls=(
                            ToolCall(
                                id="e6a",
                                name="add_to_cart",
                                arguments={"dish_id": "D0602", "quantity": 1},
                            ),
                        )
                    ),
                    LLMResponse(
                        tool_calls=(
                            ToolCall(
                                id="e6b",
                                name="add_to_cart",
                                arguments={"dish_id": "D0602", "quantity": 0},
                            ),
                        )
                    ),
                    LLMResponse(tool_calls=(ToolCall(id="e6c", name="view_cart", arguments={}),)),
                    LLMResponse(text="Your cart is empty."),
                )
                r06 = (
                    await client.post(
                        f"/api/chat/sessions/{sid}/messages",
                        headers=_auth(tok),
                        json={"message": "remove it"},
                    )
                ).json()
                assert all(t["ok"] for t in r06["tool_trace"])

                # --- E10 (tree_nut allergy) ---
                tok_tn, _ = await _eval_user(
                    client, created, diet="veg", allergens=["tree_nut"], city="Bengaluru"
                )
                s_tn = (await client.post("/api/chat/sessions", headers=_auth(tok_tn))).json()["id"]
                switch.set_script(
                    LLMResponse(
                        tool_calls=(
                            ToolCall(
                                id="e10",
                                name="add_to_cart",
                                arguments={"dish_id": "D0003", "quantity": 1},
                            ),
                        )
                    ),
                    LLMResponse(text="Contains tree nut."),
                )
                r10 = (
                    await client.post(
                        f"/api/chat/sessions/{s_tn}/messages",
                        headers=_auth(tok_tn),
                        json={"message": "Add Rava Upma"},
                    )
                ).json()
                assert any(t["error_code"] == "ALLERGEN_BLOCKED" for t in r10["tool_trace"])

                # --- E12 (unknown allergen sesame) ---
                tok_se, _ = await _eval_user(
                    client, created, diet="nonveg", allergens=["sesame"], city="Bengaluru"
                )
                s_se = (await client.post("/api/chat/sessions", headers=_auth(tok_se))).json()["id"]
                switch.set_script(
                    LLMResponse(
                        tool_calls=(
                            ToolCall(
                                id="e12",
                                name="add_to_cart",
                                arguments={"dish_id": "D0001", "quantity": 1},
                            ),
                        )
                    ),
                    LLMResponse(text="Sesame cannot be verified."),
                )
                r12 = (
                    await client.post(
                        f"/api/chat/sessions/{s_se}/messages",
                        headers=_auth(tok_se),
                        json={"message": "Add any dosa"},
                    )
                ).json()
                assert any(t["error_code"] == "ALLERGEN_UNVERIFIABLE" for t in r12["tool_trace"])

                # --- E14 + E15 (high-value Pune 10 x D0408 = Rs 3,430) + E32 (retry after fail) ---
                tok_pune, uid_pune = await _eval_user(
                    client, created, diet="veg", city="Pune", budget=400
                )
                s_hv = (await client.post("/api/chat/sessions", headers=_auth(tok_pune))).json()[
                    "id"
                ]
                # E32 transient retry succeeds on preview turn
                switch.set_script(
                    ProviderRateLimitError("429"),
                    LLMResponse(
                        tool_calls=(
                            ToolCall(
                                id="e14a",
                                name="add_to_cart",
                                arguments={"dish_id": "D0408", "quantity": 10},
                            ),
                        )
                    ),
                    LLMResponse(
                        tool_calls=(
                            ToolCall(
                                id="e14b", name="preview_order", arguments={"max_total": 3430}
                            ),
                        )
                    ),
                    LLMResponse(text="Preview Rs 3,430. Confirm?"),
                )
                r_hv1 = (
                    await client.post(
                        f"/api/chat/sessions/{s_hv}/messages",
                        headers=_auth(tok_pune),
                        json={"message": "10 Paneer Butter Masala under 3430"},
                    )
                ).json()
                assert r_hv1["preview_created"] is True
                assert r_hv1["pending_preview"]["high_value"] is True

                # E15: first confirm -> AWAITING_HIGH_VALUE_CONFIRMATION, 0 orders!
                r_hv2 = (
                    await client.post(f"/api/chat/sessions/{s_hv}/confirm", headers=_auth(tok_pune))
                ).json()
                assert r_hv2["placed_order_id"] is None
                assert r_hv2["consent_state"] == "AWAITING_HIGH_VALUE_CONFIRMATION"
                async with sf() as db:
                    assert (
                        await db.scalar(
                            select(func.count()).select_from(Order).where(Order.user_id == uid_pune)
                        )
                        == 0
                    )

                # E14: second direct confirm (bypasses LLM even if LLM raises!) -> 1 order
                switch.set_script(ProviderRateLimitError("LLM should never be called"))
                r_hv3 = (
                    await client.post(f"/api/chat/sessions/{s_hv}/confirm", headers=_auth(tok_pune))
                ).json()
                assert r_hv3["placed_order_id"] is not None
                assert r_hv3["consent_state"] == "PLACED"

                async with sf() as db:
                    assert (
                        await db.scalar(
                            select(func.count()).select_from(Order).where(Order.user_id == uid)
                        )
                        == 1
                    )
                    assert (
                        await db.scalar(
                            select(func.count()).select_from(Order).where(Order.user_id == uid_pune)
                        )
                        == 1
                    )

    asyncio.run(_run())


@requires_postgres
def test_chat_api_overlapping_http_turns_return_409() -> None:
    """Simultaneous HTTP messages on one session yield one 200 and one 409 TURN_IN_PROGRESS."""

    class _SlowSwitch:
        async def generate(self, _request: Any) -> LLMResponse:
            await asyncio.sleep(0.3)
            return LLMResponse(text="Finished slowly.")

    async def _run() -> None:
        guard = SessionTurnGuard()
        sid_unit = uuid.uuid4()
        async with guard.acquire(sid_unit):
            with pytest.raises(Exception) as exc:
                async with guard.acquire(sid_unit):
                    pass
            assert getattr(exc.value, "status_code", None) == 409
            assert getattr(exc.value, "code", None) == "TURN_IN_PROGRESS"

        async with _live_chat_server() as (base_url, _sf, switch, created):
            switch.delegate = _SlowSwitch()
            client = httpx.AsyncClient(base_url=base_url)
            async with client:
                tok, _ = await _eval_user(client, created)
                sid = (await client.post("/api/chat/sessions", headers=_auth(tok))).json()["id"]
                r1, r2 = await asyncio.gather(
                    client.post(
                        f"/api/chat/sessions/{sid}/messages",
                        headers=_auth(tok),
                        json={"message": "turn A"},
                    ),
                    client.post(
                        f"/api/chat/sessions/{sid}/messages",
                        headers=_auth(tok),
                        json={"message": "turn B"},
                    ),
                )
                statuses = sorted([r1.status_code, r2.status_code])
                assert statuses == [200, 409]
                conflict = r1 if r1.status_code == 409 else r2
                assert conflict.json()["error"]["code"] == "TURN_IN_PROGRESS"

                # Only the winning turn persisted (2 messages: user + assistant).
                detail = (await client.get(f"/api/chat/sessions/{sid}", headers=_auth(tok))).json()
                assert [m["role"] for m in detail["messages"]] == ["user", "assistant"]

    asyncio.run(_run())
