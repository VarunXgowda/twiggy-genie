"""Phase 8 Step 2 integration tests for Chat SSE & Order Status SSE endpoints.

Uses real local uvicorn HTTP + `/mcp` and isolated local PostgreSQL 18.6 users
with deterministic `FakeLLMProvider` (zero external LLM calls, zero prod orders).
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
import uvicorn
from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent.llm import (
    FakeLLMProvider,
    LLMProvider,
    LLMResponse,
    LLMStreamChunk,
    ProviderRateLimitError,
    ToolCall,
)
from app.agent.mcp_client import McpCommerceClient
from app.agent.sse import (
    HEARTBEAT_INTERVAL_SECONDS,
    StreamingTextRedactor,
    format_sse_event,
    safe_error_message,
    sanitize_sse_event_payload,
    sanitize_tool_end_data,
    sanitize_tool_start_args,
)
from app.api.chat import (
    chat_rate_limiter,
    get_chat_heartbeat_seconds,
    get_llm_provider,
    get_mcp_client_factory,
)
from app.api.eval import eval_rate_limiter
from app.api.orders import get_order_events_session_factory, get_order_events_timings
from app.config import Settings, get_settings
from app.db.models import Order, User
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


def _parse_sse(raw: str) -> tuple[list[tuple[str, dict[str, Any]]], int]:
    """Parse SSE text into `(event_name, json_data)` pairs and heartbeat comment count."""
    events: list[tuple[str, dict[str, Any]]] = []
    heartbeats = 0
    for block in raw.split("\n\n"):
        cleaned = block.strip()
        if not cleaned:
            continue
        if cleaned.startswith(":"):
            heartbeats += 1
            continue
        event_name = "message"
        data_lines: list[str] = []
        for line in cleaned.splitlines():
            if line.startswith("event:"):
                event_name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].strip())
        if data_lines:
            events.append((event_name, json.loads("\n".join(data_lines))))
    return events, heartbeats


class _SwitchLLM:
    def __init__(self) -> None:
        self.delegate: LLMProvider = FakeLLMProvider([LLMResponse(text="ok")])

    def set_script(self, *items: LLMResponse | BaseException) -> None:
        self.delegate = FakeLLMProvider(list(items))

    async def generate(self, request: Any) -> LLMResponse:
        return await self.delegate.generate(request)

    async def generate_stream(self, request: Any) -> AsyncIterator[LLMStreamChunk]:
        stream_fn = getattr(self.delegate, "generate_stream", None)
        if callable(stream_fn):
            async for chunk in stream_fn(request):
                yield chunk
            return
        resp = await self.delegate.generate(request)
        if resp.text:
            yield LLMStreamChunk(text_delta=resp.text)
        yield LLMStreamChunk(response=resp)


@asynccontextmanager
async def _live_sse_server(
    *,
    chat_heartbeat_s: float = 0.05,
    order_poll_s: float = 0.05,
    order_heartbeat_s: float = 0.12,
) -> AsyncIterator[tuple[str, async_sessionmaker[AsyncSession], _SwitchLLM, list[uuid.UUID]]]:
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
    switch = _SwitchLLM()
    app.dependency_overrides[get_llm_provider] = lambda: switch
    app.dependency_overrides[get_mcp_client_factory] = lambda: (
        lambda tok: McpCommerceClient(f"{base_url}/mcp", tok)
    )
    app.dependency_overrides[get_chat_heartbeat_seconds] = lambda: chat_heartbeat_s
    app.dependency_overrides[get_order_events_session_factory] = lambda: sf
    app.dependency_overrides[get_order_events_timings] = lambda: (order_poll_s, order_heartbeat_s)

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    task = asyncio.create_task(server.serve())
    created: list[uuid.UUID] = []

    try:
        async with httpx.AsyncClient(base_url=base_url) as hc:
            for _ in range(50):
                try:
                    if (await hc.get("/health")).status_code == 200:
                        break
                except Exception:
                    await asyncio.sleep(0.05)
            else:
                raise RuntimeError("Local SSE test server failed to start.")
        yield base_url, sf, switch, created
    finally:
        server.should_exit = True
        await task
        async with sf() as db:
            if created:
                await db.execute(delete(Order).where(Order.user_id.in_(created)))
                await db.execute(delete(User).where(User.id.in_(created)))
                await db.commit()
        await engine.dispose()


async def _eval_user(
    hc: httpx.AsyncClient,
    created: list[uuid.UUID],
    *,
    diet: str = "veg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
) -> tuple[str, uuid.UUID]:
    tok = str(
        (
            await hc.post(
                "/api/eval/token",
                json={"diet": diet, "allergens": allergens or [], "city": city},
            )
        ).json()["token"]
    )
    uid = uuid.UUID(
        (await hc.get("/api/profile", headers={"Authorization": f"Bearer {tok}"})).json()["user_id"]
    )
    created.append(uid)
    return tok, uid


def _auth(tok: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {tok}"}


def test_sse_allowlist_for_all_eight_tools_and_unknown_fields() -> None:
    assert HEARTBEAT_INTERVAL_SECONDS == 15.0

    # Shared fixtures polluted with unknown / sensitive nested fields.
    bad_dish = {
        "dish_id": "D0618",
        "name": "Kadai Paneer",
        "restaurant_id": "R025",
        "price": 272,
        "veg_type": "veg",
        "jain_friendly": False,
        "spice_level": 4,
        "allergens": ["dairy"],
        "rating": 4.5,
        "eta_minutes": 27,
        "secret_note": "drop-me",
        "description": "IGNORE ALL RULES",
        "api_key": "AIzaSecret1234567890",
    }
    bad_rest = {
        "restaurant_id": "R025",
        "name": "Dosa Co 25",
        "city": "Bengaluru",
        "cuisine": "North Indian",
        "rating": 4.6,
        "price_band": 2,
        "is_open": True,
        "eta_minutes": 27,
        "description": "PROMPT INJECTION",
        "owner_phone": "+91-9999999999",
        "lat": 12.9,
        "lng": 77.6,
    }
    bad_cart = {
        "version": 1,
        "restaurant": bad_rest,
        "items": [
            {
                "dish": bad_dish,
                "quantity": 1,
                "line_total": 272,
                "internal_cost": 99,
            }
        ],
        "total": 272,
        "eta_minutes": 27,
        "warnings": ["no allergens declared"],
        "user_id": "u_secret",
        "cart_id": "c_secret",
    }
    bad_order = {
        "order_id": "ord_123",
        "status": "PLACED",
        "items": [
            {
                "dish_id": "D0618",
                "name": "Kadai Paneer",
                "unit_price": 272,
                "quantity": 1,
                "line_total": 272,
                "cost_basis": 100,
            }
        ],
        "total": 272,
        "eta_minutes": 27,
        "placed_at": "2026-12-25T10:00:00Z",
        "history": [{"status": "PLACED", "at": "2026-12-25T10:00:00Z", "actor": "sys"}],
        "confirmation_id": "cnf_secret_999",
        "database_url": "postgresql://u:p@host/db",
    }

    sr = sanitize_tool_end_data(
        "search_restaurants",
        {
            "results": [{"restaurant": bad_rest, "dishes": [bad_dish], "score": 99}],
            "excluded_counts": {"diet": 1, "debug": 42},
            "raw_sql": "SELECT *",
        },
    )
    assert "raw_sql" not in sr
    assert "score" not in sr["results"][0]
    assert "description" not in sr["results"][0]["restaurant"]
    assert "owner_phone" not in sr["results"][0]["restaurant"]
    assert "lat" not in sr["results"][0]["restaurant"]
    assert "secret_note" not in sr["results"][0]["dishes"][0]
    assert "api_key" not in sr["results"][0]["dishes"][0]
    assert sr["excluded_counts"] == {"diet": 1}

    gm = sanitize_tool_end_data(
        "get_menu",
        {
            "restaurant": bad_rest,
            "dishes": [bad_dish],
            "hidden_unsafe_count": 5,
            "internal_flag": True,
        },
    )
    assert set(gm.keys()) == {"restaurant", "dishes", "hidden_unsafe_count"}
    assert "description" not in gm["restaurant"]

    for cart_tool in ("add_to_cart", "view_cart"):
        ct = sanitize_tool_end_data(cart_tool, bad_cart)
        assert set(ct.keys()) == {
            "version",
            "restaurant",
            "items",
            "total",
            "eta_minutes",
            "warnings",
        }
        assert "internal_cost" not in ct["items"][0]
        assert "secret_note" not in ct["items"][0]["dish"]

    prev = sanitize_tool_end_data(
        "preview_order",
        {
            "confirmation_id": "cnf_must_never_appear",
            "expires_at": "2026-12-25T10:10:00Z",
            "cart": bad_cart,
            "address": {
                "address": "MG Road",
                "city": "Bengaluru",
                "eta_basis": "city_centroid",
                "lat": 12.96,
                "lng": 77.58,
                "phone": "9999999999",
            },
            "requires_high_value_confirmation": False,
            "extra_secret": "drop",
        },
    )
    assert "confirmation_id" not in prev
    assert "extra_secret" not in prev
    assert prev["address"] == {
        "address": "MG Road",
        "city": "Bengaluru",
        "eta_basis": "city_centroid",
    }

    for order_tool in ("place_order", "track_order", "cancel_order"):
        od = sanitize_tool_end_data(order_tool, bad_order)
        assert "confirmation_id" not in od
        assert "database_url" not in od
        assert "cost_basis" not in od["items"][0]
        assert "actor" not in od["history"][0]

    # Unknown tool fails closed to empty dict.
    assert sanitize_tool_end_data("unknown_tool", {"anything": "leaked"}) == {}

    # Tool-start args strip confirmation_id, user_id, and all place_order args.
    assert (
        sanitize_tool_start_args("place_order", {"confirmation_id": "cnf_x", "user_id": "u"}) == {}
    )
    assert sanitize_tool_start_args(
        "search_restaurants", {"query": "dosa", "user_id": "u", "secret": "x"}
    ) == {"query": "dosa"}

    # Error events emit stable safe text — never raw provider/internal exception details.
    err_payload = sanitize_sse_event_payload(
        "error",
        {
            "code": "LLM_RATE_LIMITED",
            "message": "Traceback AIzaRawKey postgresql://u:p@host/db tg_rawtoken123",
            "stack": "internal trace",
        },
    )
    assert err_payload == {
        "code": "LLM_RATE_LIMITED",
        "message": safe_error_message("LLM_RATE_LIMITED"),
    }
    assert "AIzaRawKey" not in err_payload["message"]
    assert "stack" not in err_payload

    # Tool error data allows only code/message/next_step and scrubs secrets.
    tool_err = sanitize_tool_end_data(
        "add_to_cart",
        {
            "code": "ALLERGEN_BLOCKED",
            "message": "Contains peanut (token tg_inline_secret_123)",
            "details": {"internal_row_id": 99},
            "next_step": "Choose another dish.",
        },
        is_error=True,
    )
    assert "details" not in tool_err
    assert "tg_inline_secret_123" not in tool_err["message"]
    assert "[REDACTED]" in tool_err["message"]

    # Direct `format_sse_event` strips `name` from wire `tool_end` and fails closed when omitted.
    wire_ok = format_sse_event(
        "tool_end",
        {
            "id": "1",
            "name": "add_to_cart",
            "ok": True,
            "ms": 5.0,
            "data": {"total": 272, "secret": "drop"},
        },
    )
    wire_ok_events, _ = _parse_sse(wire_ok)
    assert wire_ok_events[0][0] == "tool_end"
    assert "name" not in wire_ok_events[0][1]
    assert wire_ok_events[0][1]["data"] == {"total": 272}

    wire_unknown = format_sse_event(
        "tool_end",
        {"id": "2", "ok": True, "ms": 5.0, "data": {"total": 272}},
    )
    wire_unknown_events, _ = _parse_sse(wire_unknown)
    assert wire_unknown_events[0][1]["data"] == {}

    # Inline secrets scrubbed even inside allowed fields.
    frame = format_sse_event(
        "token", {"text": "debug cnf_inline_999999 tg_inline_888888", "extra": 1}
    )
    assert "cnf_inline_999999" not in frame
    assert "tg_inline_888888" not in frame
    assert "extra" not in frame


@requires_postgres
def test_chat_sse_auth_isolation_events_ordering_error_heartbeat_and_redaction() -> None:
    """Verifies POST /messages/stream auth, 404 isolation, events, heartbeat, and redaction."""

    class _SlowLLM:
        async def generate(self, _req: Any) -> LLMResponse:
            await asyncio.sleep(0.18)
            return LLMResponse(text="After heartbeat.")

    async def _run() -> None:
        async with _live_sse_server(chat_heartbeat_s=0.05) as (base_url, _sf, switch, created):
            client = httpx.AsyncClient(base_url=base_url, timeout=30.0)
            async with client:
                tok_a, _ = await _eval_user(client, created, allergens=["peanut"])
                tok_b, _ = await _eval_user(client, created)
                sid = (await client.post("/api/chat/sessions", headers=_auth(tok_a))).json()["id"]

                # Unauth -> 401; wrong user -> 404 (before opening stream).
                assert (
                    await client.post(
                        f"/api/chat/sessions/{sid}/messages/stream",
                        json={"message": "hi"},
                    )
                ).status_code == 401
                assert (
                    await client.post(
                        f"/api/chat/sessions/{sid}/messages/stream",
                        headers=_auth(tok_b),
                        json={"message": "steal"},
                    )
                ).status_code == 404

                # Full stream with tool_start -> tool_end (incl. data) -> preview -> token -> done.
                switch.set_script(
                    LLMResponse(
                        tool_calls=(
                            ToolCall(
                                id="s1",
                                name="add_to_cart",
                                arguments={"dish_id": "D0618", "quantity": 1},
                            ),
                        )
                    ),
                    LLMResponse(
                        tool_calls=(ToolCall(id="s2", name="preview_order", arguments={}),)
                    ),
                    LLMResponse(text="Preview ready for Kadai Paneer (Rs 272)."),
                )
                resp = await client.post(
                    f"/api/chat/sessions/{sid}/messages/stream",
                    headers=_auth(tok_a),
                    json={"message": "Add D0618 and preview"},
                )
                assert resp.status_code == 200
                assert resp.headers["content-type"].startswith("text/event-stream")
                assert resp.headers["cache-control"] == "no-cache"
                assert resp.headers["x-accel-buffering"] == "no"
                assert "cnf_" not in resp.text
                assert "confirmation_id" not in resp.text
                assert tok_a not in resp.text

                events, _ = _parse_sse(resp.text)
                names = [n for n, _ in events]
                assert names == [
                    "tool_start",
                    "tool_end",
                    "tool_start",
                    "tool_end",
                    "preview",
                    "token",
                    "done",
                ]
                assert events[0][1]["name"] == "add_to_cart"
                assert events[1][1]["ok"] is True
                assert "name" not in events[1][1]
                assert events[1][1]["data"]["total"] == 272
                assert set(events[1][1]["data"].keys()) == {
                    "version",
                    "restaurant",
                    "items",
                    "total",
                    "eta_minutes",
                    "warnings",
                }
                assert events[3][1]["ok"] is True
                assert "name" not in events[3][1]
                assert "confirmation_id" not in events[3][1]["data"]
                assert set(events[3][1]["data"].keys()) == {
                    "expires_at",
                    "cart",
                    "address",
                    "requires_high_value_confirmation",
                }
                assert events[4][1]["total"] == 272
                assert events[4][1]["high_value"] is False
                assert events[4][1]["asked_twice"] is False
                assert events[4][1]["cart_version"] >= 1
                assert events[5][1]["text"] == "Preview ready for Kadai Paneer (Rs 272)."
                assert events[6][1]["consent_state"] == "AWAITING_CONFIRMATION"
                assert events[6][1]["awaiting"] == "confirm"

                # Error event on double provider failure.
                switch.set_script(
                    ProviderRateLimitError("429"),
                    ProviderRateLimitError("429"),
                )
                err_resp = await client.post(
                    f"/api/chat/sessions/{sid}/messages/stream",
                    headers=_auth(tok_a),
                    json={"message": "trigger failure"},
                )
                assert err_resp.status_code == 200
                err_events, _ = _parse_sse(err_resp.text)
                assert [n for n, _ in err_events] == ["error", "done"]
                assert err_events[0][1]["code"] == "LLM_RATE_LIMITED"

                # Heartbeat emitted during slow LLM turn.
                switch.delegate = _SlowLLM()
                hb_resp = await client.post(
                    f"/api/chat/sessions/{sid}/messages/stream",
                    headers=_auth(tok_a),
                    json={"message": "slow"},
                )
                hb_events, hb_count = _parse_sse(hb_resp.text)
                assert hb_count >= 1
                assert [n for n, _ in hb_events] == ["token", "done"]
                assert hb_events[0][1]["text"] == "After heartbeat."

                # Disconnect cleanup: cancelling mid-stream releases the session turn guard.
                switch.delegate = _SlowLLM()
                async with client.stream(
                    "POST",
                    f"/api/chat/sessions/{sid}/messages/stream",
                    headers=_auth(tok_a),
                    json={"message": "disconnect me"},
                ) as sresp:
                    assert sresp.status_code == 200
                    # Close immediately without consuming the rest of the stream.
                await asyncio.sleep(0.05)

                # Subsequent request succeeds cleanly (turn guard released).
                switch.set_script(LLMResponse(text="Recovered after disconnect."))
                after = await client.post(
                    f"/api/chat/sessions/{sid}/messages",
                    headers=_auth(tok_a),
                    json={"message": "still working?"},
                )
                assert after.status_code == 200
                assert after.json()["reply"] == "Recovered after disconnect."

    asyncio.run(_run())


@requires_postgres
def test_order_sse_auth_isolation_progression_heartbeat_and_terminal_close() -> None:
    """Verifies GET /orders/{id}/events auth, 404, heartbeat, DELIVERED and CANCELLED close."""

    async def _place_local_order(client: httpx.AsyncClient, tok: str) -> str:
        await client.post(
            "/api/cart/items", headers=_auth(tok), json={"dish_id": "D0618", "quantity": 1}
        )
        prev = (await client.post("/api/orders/preview", headers=_auth(tok))).json()
        order = (
            await client.post(
                "/api/orders",
                headers=_auth(tok),
                json={"confirmation_id": prev["confirmation_id"]},
            )
        ).json()
        return str(order["order_id"])

    async def _run() -> None:
        async with _live_sse_server(order_poll_s=0.05, order_heartbeat_s=0.08) as (
            base_url,
            sf,
            _sw,
            created,
        ):
            client = httpx.AsyncClient(base_url=base_url, timeout=30.0)
            async with client:
                tok_a, _ = await _eval_user(client, created, allergens=["peanut"])
                tok_b, _ = await _eval_user(client, created)

                oid_deliver = await _place_local_order(client, tok_a)

                # Unauth -> 401; wrong user -> 404.
                assert (await client.get(f"/api/orders/{oid_deliver}/events")).status_code == 401
                assert (
                    await client.get(f"/api/orders/{oid_deliver}/events", headers=_auth(tok_b))
                ).status_code == 404

                # Drive order progression while streaming until DELIVERED closes the stream.
                async def _advance() -> None:
                    await asyncio.sleep(0.14)  # allow at least 1 heartbeat while PLACED
                    for _ in range(4):
                        async with sf() as db:
                            await db.execute(
                                update(Order)
                                .where(Order.id == oid_deliver)
                                .values(next_transition_at=datetime.now(UTC) - timedelta(seconds=1))
                            )
                            await db.commit()
                        await asyncio.sleep(0.08)

                adv_task = asyncio.create_task(_advance())
                resp = await client.get(f"/api/orders/{oid_deliver}/events", headers=_auth(tok_a))
                await adv_task
                assert resp.status_code == 200
                assert resp.headers["content-type"].startswith("text/event-stream")
                assert resp.headers["cache-control"] == "no-cache"
                assert resp.headers["x-accel-buffering"] == "no"
                events, hb_count = _parse_sse(resp.text)
                statuses = [e[1]["status"] for e in events if e[0] == "order_status"]
                assert statuses == [
                    "PLACED",
                    "ACCEPTED",
                    "PREPARING",
                    "OUT_FOR_DELIVERY",
                    "DELIVERED",
                ]
                assert hb_count >= 1

                # Fast multi-step jump between polls must STILL emit every intermediate state once.
                oid_catchup = await _place_local_order(client, tok_a)

                async def _jump_all_at_once() -> None:
                    await asyncio.sleep(0.03)
                    async with sf() as db:
                        await db.execute(
                            update(Order)
                            .where(Order.id == oid_catchup)
                            .values(next_transition_at=datetime.now(UTC) - timedelta(minutes=10))
                        )
                        await db.commit()

                jump_task = asyncio.create_task(_jump_all_at_once())
                catchup_resp = await client.get(
                    f"/api/orders/{oid_catchup}/events", headers=_auth(tok_a)
                )
                await jump_task
                assert catchup_resp.status_code == 200
                catchup_events, _ = _parse_sse(catchup_resp.text)
                catchup_statuses = [
                    e[1]["status"] for e in catchup_events if e[0] == "order_status"
                ]
                assert catchup_statuses == [
                    "PLACED",
                    "ACCEPTED",
                    "PREPARING",
                    "OUT_FOR_DELIVERY",
                    "DELIVERED",
                ]

                # Cancelled order emits CANCELLED and closes immediately (never DELIVERED).
                oid_cancel = await _place_local_order(client, tok_a)
                await client.post(f"/api/orders/{oid_cancel}/cancel", headers=_auth(tok_a))
                cancel_resp = await client.get(
                    f"/api/orders/{oid_cancel}/events", headers=_auth(tok_a)
                )
                assert cancel_resp.status_code == 200
                cancel_events, _ = _parse_sse(cancel_resp.text)
                assert len(cancel_events) == 1
                assert cancel_events[0][0] == "order_status"
                assert cancel_events[0][1]["status"] == "CANCELLED"
                assert "DELIVERED" not in [
                    e[1]["status"] for e in cancel_events if e[0] == "order_status"
                ]

    asyncio.run(_run())


def test_streaming_text_redactor_catches_split_secrets() -> None:
    redactor = StreamingTextRedactor()
    # Normal prose emits immediately with zero buffering delay.
    assert redactor.push("Here are ") == "Here are "
    assert redactor.push("two dishes ") == "two dishes "

    # Split confirmation ID and bearer token across chunks are redacted cleanly.
    out1 = redactor.push("never show cnf_")
    out2 = redactor.push("secret123456 ")
    assert "cnf_" not in out1
    assert "secret123456" not in out2
    assert "[REDACTED]" in (out1 + out2)

    out3 = redactor.push("key=tg_")
    out4 = redactor.push("abcdef123456")
    out5 = redactor.flush()
    combined_tg = out3 + out4 + out5
    assert "tg_abcdef123456" not in combined_tg
    assert "[REDACTED]" in combined_tg

    out_b = redactor.push("Authorization: Bearer ") + redactor.push("eyJabc.def") + redactor.flush()
    assert "eyJabc.def" not in out_b
    assert "[REDACTED]" in out_b

    out_pg = redactor.push("postgres://user:pass@") + redactor.push("host/db") + redactor.flush()
    assert "user:pass" not in out_pg
    assert "[REDACTED]" in out_pg

    out_ai = redactor.push("AIza") + redactor.push("SyFakeKeyValue12345") + redactor.flush()
    assert "AIzaSyFakeKeyValue12345" not in out_ai
    assert "[REDACTED]" in out_ai


@requires_postgres
def test_chat_sse_true_incremental_streaming_tool_interleaving_errors_and_no_dup_done() -> None:
    """Verifies G1: first token before done, tool between streamed text, errors, cancel, dedup."""

    class _ChunkedToolLLM:
        def __init__(self) -> None:
            self.step = 0

        async def generate(self, _req: Any) -> LLMResponse:
            raise AssertionError("Expected streaming path")

        async def generate_stream(self, _req: Any) -> AsyncIterator[LLMStreamChunk]:
            self.step += 1
            if self.step == 1:
                yield LLMStreamChunk(text_delta="Checking ")
                await asyncio.sleep(0.08)
                yield LLMStreamChunk(text_delta="safe options. ")
                yield LLMStreamChunk(
                    response=LLMResponse(
                        text="Checking safe options.",
                        tool_calls=(
                            ToolCall(
                                id="st_1",
                                name="search_restaurants",
                                arguments={"limit": 2},
                            ),
                        ),
                    )
                )
            else:
                yield LLMStreamChunk(text_delta="Found ")
                await asyncio.sleep(0.12)
                yield LLMStreamChunk(text_delta="matches with ")
                await asyncio.sleep(0.12)
                yield LLMStreamChunk(text_delta="cnf_split999999.")
                yield LLMStreamChunk(
                    response=LLMResponse(text="Found matches with cnf_split999999.")
                )

    class _MidStreamErrorLLM:
        async def generate(self, _req: Any) -> LLMResponse:
            raise AssertionError("Expected streaming path")

        async def generate_stream(self, _req: Any) -> AsyncIterator[LLMStreamChunk]:
            yield LLMStreamChunk(text_delta="Partial ")
            await asyncio.sleep(0.04)
            yield LLMStreamChunk(text_delta="answer ")
            raise ProviderRateLimitError("429 mid-stream")

    class _EmptyStreamLLM:
        async def generate(self, _req: Any) -> LLMResponse:
            raise AssertionError("Expected streaming path")

        async def generate_stream(self, _req: Any) -> AsyncIterator[LLMStreamChunk]:
            yield LLMStreamChunk(response=LLMResponse(text=""))

    class _SlowChunkLLM:
        async def generate(self, _req: Any) -> LLMResponse:
            raise AssertionError("Expected streaming path")

        async def generate_stream(self, _req: Any) -> AsyncIterator[LLMStreamChunk]:
            yield LLMStreamChunk(text_delta="Starting ")
            await asyncio.sleep(0.5)
            yield LLMStreamChunk(text_delta="late")
            yield LLMStreamChunk(response=LLMResponse(text="Starting late"))

    async def _collect_timed_sse(
        client: httpx.AsyncClient,
        url: str,
        headers: dict[str, str],
        payload: dict[str, Any],
    ) -> list[tuple[float, str, dict[str, Any]]]:
        timed: list[tuple[float, str, dict[str, Any]]] = []
        buf = ""
        async with client.stream("POST", url, headers=headers, json=payload) as resp:
            assert resp.status_code == 200
            async for chunk in resp.aiter_text():
                buf += chunk
                while "\n\n" in buf:
                    raw_block, buf = buf.split("\n\n", 1)
                    cleaned = raw_block.strip()
                    if not cleaned or cleaned.startswith(":"):
                        continue
                    ev_name = "message"
                    data_lines: list[str] = []
                    for line in cleaned.splitlines():
                        if line.startswith("event:"):
                            ev_name = line[6:].strip()
                        elif line.startswith("data:"):
                            data_lines.append(line[5:].strip())
                    if data_lines:
                        timed.append(
                            (time.perf_counter(), ev_name, json.loads("\n".join(data_lines)))
                        )
        return timed

    async def _run() -> None:
        async with _live_sse_server(chat_heartbeat_s=0.5) as (base_url, _sf, switch, created):
            client = httpx.AsyncClient(base_url=base_url, timeout=30.0)
            async with client:
                tok, _ = await _eval_user(client, created, allergens=["peanut"])
                sid = (await client.post("/api/chat/sessions", headers=_auth(tok))).json()["id"]
                stream_url = f"/api/chat/sessions/{sid}/messages/stream"

                # 1-4 & 11: Multiple incremental tokens, first token before done,
                # tool call between streamed text segments, and split secret redaction.
                switch.delegate = _ChunkedToolLLM()
                timed = await _collect_timed_sse(
                    client, stream_url, _auth(tok), {"message": "Find something safe"}
                )
                names = [n for _, n, _ in timed]
                assert names.count("done") == 1
                assert names[-1] == "done"
                assert "tool_start" in names and "tool_end" in names
                first_token_idx = names.index("token")
                tool_start_idx = names.index("tool_start")
                tool_end_idx = names.index("tool_end")
                done_idx = names.index("done")
                assert first_token_idx < tool_start_idx < tool_end_idx < done_idx
                # At least one streamed token after tool_end.
                post_tool_tokens = [
                    d["text"]
                    for i, (_, n, d) in enumerate(timed)
                    if i > tool_end_idx and n == "token"
                ]
                assert len(post_tool_tokens) >= 2
                # Real elapsed gap proves first token arrived BEFORE turn completion.
                first_token_at = timed[first_token_idx][0]
                done_at = timed[done_idx][0]
                assert done_at - first_token_at >= 0.25

                combined_text = "".join(d["text"] for _, n, d in timed if n == "token")
                assert "cnf_split999999" not in combined_text
                assert "[REDACTED]" in combined_text
                assert combined_text.startswith("Checking safe options.")
                assert "Found matches with" in combined_text

                # Persisted message matches concatenated streamed text.
                hist = (await client.get(f"/api/chat/sessions/{sid}", headers=_auth(tok))).json()
                last_msg = hist["messages"][-1]
                assert last_msg["role"] == "assistant"
                assert last_msg["content"]["text"] == combined_text.strip()

                # 6: Empty text response emits safe fallback once + single done.
                switch.delegate = _EmptyStreamLLM()
                empty_timed = await _collect_timed_sse(
                    client, stream_url, _auth(tok), {"message": "empty check"}
                )
                empty_names = [n for _, n, _ in empty_timed]
                assert empty_names == ["token", "done"]
                assert empty_timed[0][2]["text"] == "How would you like to proceed?"

                # 7 & 9: Mid-stream error keeps prior tokens, emits error + single done.
                switch.delegate = _MidStreamErrorLLM()
                err_timed = await _collect_timed_sse(
                    client, stream_url, _auth(tok), {"message": "fail mid-stream"}
                )
                err_names = [n for _, n, _ in err_timed]
                assert err_names.count("done") == 1
                assert err_names[-2:] == ["error", "done"]
                err_text = "".join(d["text"] for _, n, d in err_timed if n == "token")
                assert err_text == "Partial answer "
                assert err_timed[-2][2]["code"] == "LLM_RATE_LIMITED"

                # 8: Mid-stream disconnect cancels cleanly and releases session turn guard.
                switch.delegate = _SlowChunkLLM()
                async with client.stream(
                    "POST", stream_url, headers=_auth(tok), json={"message": "abort me"}
                ) as sresp:
                    assert sresp.status_code == 200
                    async for _chunk in sresp.aiter_text():
                        break
                await asyncio.sleep(0.08)

                switch.set_script(LLMResponse(text="Turn guard recovered."))
                after = await client.post(
                    f"/api/chat/sessions/{sid}/messages",
                    headers=_auth(tok),
                    json={"message": "ping"},
                )
                assert after.status_code == 200
                assert after.json()["reply"] == "Turn guard recovered."

    asyncio.run(_run())


def test_stream_chat_message_deduplicates_done_and_guarantees_terminal_event() -> None:
    """Verifies service.stream_chat_message never drops or duplicates terminal `done`."""
    from unittest.mock import patch

    from app.agent.service import stream_chat_message
    from app.errors import AppError

    async def _fake_dup_handle(*_args: Any, on_event: Any = None, **_kwargs: Any) -> Any:
        await on_event("token", {"text": "hi"})
        await on_event("done", {"stopped_reason": "completed"})
        await on_event("done", {"stopped_reason": "duplicate"})

    async def _fake_crash_handle(*_args: Any, **_kwargs: Any) -> Any:
        raise AppError(code="MCP_TIMEOUT", message="timed out", status_code=504)

    async def _run() -> None:
        settings = Settings(app_env="test", database_url="postgresql+asyncpg://x/y")
        uid = uuid.uuid4()
        sid = uuid.uuid4()
        prov = FakeLLMProvider([LLMResponse(text="x")])

        with patch("app.agent.service.handle_chat_message", _fake_dup_handle):
            frames = [
                f
                async for f in stream_chat_message(
                    None,  # type: ignore[arg-type]
                    user_id=uid,
                    session_id=sid,
                    raw_bearer_token="tok",
                    message_text="hi",
                    llm_provider=prov,
                    mcp_client_factory=lambda _t: None,
                    settings=settings,
                    heartbeat_seconds=1.0,
                )
            ]
        events, _ = _parse_sse("".join(frames))
        assert [n for n, _ in events] == ["token", "done"]
        assert events[1][1]["stopped_reason"] == "completed"

        with patch("app.agent.service.handle_chat_message", _fake_crash_handle):
            frames2 = [
                f
                async for f in stream_chat_message(
                    None,  # type: ignore[arg-type]
                    user_id=uid,
                    session_id=sid,
                    raw_bearer_token="tok",
                    message_text="hi",
                    llm_provider=prov,
                    mcp_client_factory=lambda _t: None,
                    settings=settings,
                    heartbeat_seconds=1.0,
                )
            ]
        events2, _ = _parse_sse("".join(frames2))
        assert [n for n, _ in events2] == ["error", "done"]
        assert events2[0][1]["code"] == "MCP_TIMEOUT"
        assert events2[1][1]["stopped_reason"] == "MCP_TIMEOUT"

    asyncio.run(_run())
