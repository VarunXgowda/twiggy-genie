"""Checkout preview, order placement, history, tracking, and cancellation routes."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent.sse import (
    HEARTBEAT_COMMENT,
    HEARTBEAT_INTERVAL_SECONDS,
    ORDER_POLL_INTERVAL_SECONDS,
    SSE_HEADERS,
    format_sse_event,
)
from app.api.commerce_mappers import to_cart_response
from app.api.order_schemas import (
    OrderItemResponse,
    OrderListResponse,
    OrderPreviewRequest,
    OrderPreviewResponse,
    OrderResponse,
    OrderStatusEventResponse,
    PlaceOrderRequest,
)
from app.auth.dependencies import get_current_auth
from app.auth.tokens import AuthContext
from app.db.session import get_db_session, get_default_session_factory
from app.services.checkout_service import place_order, preview_order
from app.services.order_service import OrderView, cancel_order, get_order, list_orders

router = APIRouter(prefix="/api/orders", tags=["orders"])

_TERMINAL_ORDER_STATUSES: frozenset[str] = frozenset({"DELIVERED", "CANCELLED"})


def get_order_events_session_factory() -> async_sessionmaker[AsyncSession]:
    """Session factory for short per-poll order SSE reads (overridable in tests)."""
    return get_default_session_factory()


def get_order_events_timings() -> tuple[float, float]:
    """Return `(poll_seconds, heartbeat_seconds)` for order SSE (overridable in tests)."""
    return ORDER_POLL_INTERVAL_SECONDS, HEARTBEAT_INTERVAL_SECONDS


def _to_order_response(view: OrderView) -> OrderResponse:
    return OrderResponse(
        order_id=view.order_id,
        restaurant_id=view.restaurant_id,
        status=view.status,
        items=[
            OrderItemResponse(
                dish_id=item.dish_id,
                name=item.name,
                unit_price=item.unit_price,
                quantity=item.quantity,
                line_total=item.line_total,
            )
            for item in view.items
        ],
        total=view.total,
        eta_minutes=view.eta_minutes,
        address=view.address_snapshot,
        placed_at=view.placed_at,
        history=[OrderStatusEventResponse(status=ev.status, at=ev.at) for ev in view.history],
    )


@router.post("/preview", response_model=OrderPreviewResponse)
async def create_order_preview(
    payload: OrderPreviewRequest | None = None,
    auth: AuthContext = Depends(get_current_auth),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> OrderPreviewResponse:
    """Validate cart and freeze a 10-minute checkout preview with a confirmation ID."""
    req = payload or OrderPreviewRequest()
    result = await preview_order(
        session,
        user_id=auth.user_id,
        max_total=req.max_total,
    )
    cart_resp = to_cart_response(result.cart)
    assert cart_resp.eta_minutes is not None
    return OrderPreviewResponse(
        confirmation_id=result.confirmation_id,
        expires_at=result.expires_at,
        cart=cart_resp,
        address=result.address_snapshot,
        total=result.cart.total,
        eta_minutes=cart_resp.eta_minutes,
        requires_high_value_confirmation=result.requires_high_value_confirmation,
        warnings=result.warnings,
    )


@router.post("", response_model=OrderResponse, status_code=status.HTTP_201_CREATED)
async def create_order(
    payload: PlaceOrderRequest,
    auth: AuthContext = Depends(get_current_auth),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> OrderResponse:
    """Place exactly one order from a valid, unexpired, unused confirmation ID."""
    order = await place_order(
        session,
        user_id=auth.user_id,
        confirmation_id=payload.confirmation_id,
        confirm_high_value=payload.confirm_high_value,
    )
    return _to_order_response(order)


@router.get("", response_model=OrderListResponse)
async def read_orders(
    limit: int = Query(default=20, ge=1, le=100),
    auth: AuthContext = Depends(get_current_auth),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> OrderListResponse:
    """List the authenticated user's order history newest-first."""
    orders = await list_orders(session, user_id=auth.user_id, limit=limit)
    return OrderListResponse(orders=[_to_order_response(o) for o in orders])


@router.get("/{order_id}", response_model=OrderResponse)
async def read_order(
    order_id: str,
    auth: AuthContext = Depends(get_current_auth),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> OrderResponse:
    """Track one order belonging to the authenticated user (advancing overdue states)."""
    order = await get_order(session, user_id=auth.user_id, order_id=order_id)
    return _to_order_response(order)


@router.get("/{order_id}/events")
async def stream_order_events(
    order_id: str,
    request: Request,
    auth: AuthContext = Depends(get_current_auth),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
    session_factory: async_sessionmaker[AsyncSession] = Depends(  # noqa: B008
        get_order_events_session_factory
    ),
    timings: tuple[float, float] = Depends(get_order_events_timings),  # noqa: B008
) -> StreamingResponse:
    """Stream order lifecycle SSE events via existing `get_order` until terminal state."""
    # Verify auth and ownership BEFORE opening the SSE stream (404 for cross-user/missing).
    initial_order = await get_order(session, user_id=auth.user_id, order_id=order_id)
    poll_seconds, heartbeat_seconds = timings

    def _event_payload(
        view: OrderView,
        *,
        status_override: str | None = None,
        history_slice: list[OrderStatusEventResponse] | None = None,
    ) -> dict[str, object]:
        history_items = (
            [{"status": ev.status, "at": ev.at.isoformat()} for ev in view.history]
            if history_slice is None
            else [{"status": ev.status, "at": ev.at} for ev in history_slice]
        )
        return {
            "order_id": view.order_id,
            "status": status_override if status_override is not None else view.status,
            "history": history_items,
        }

    async def _stream() -> AsyncIterator[str]:
        # Emit initial snapshot once (preserves single-event close on already-terminal orders).
        emitted_statuses: set[str] = {ev.status for ev in initial_order.history}
        emitted_statuses.add(initial_order.status)
        yield format_sse_event("order_status", _event_payload(initial_order))
        if initial_order.status in _TERMINAL_ORDER_STATUSES:
            return

        loop = asyncio.get_running_loop()
        last_emit_at = loop.time()

        try:
            while not await request.is_disconnected():
                await asyncio.sleep(poll_seconds)
                if await request.is_disconnected():
                    break
                async with session_factory() as poll_db:
                    current = await get_order(poll_db, user_id=auth.user_id, order_id=order_id)

                # Emit every newly recorded history status in exact DB order so fast
                # transitions between polls never skip intermediate lifecycle states.
                emitted_any = False
                running_history: list[OrderStatusEventResponse] = []
                for ev in current.history:
                    running_history.append(OrderStatusEventResponse(status=ev.status, at=ev.at))
                    if ev.status in emitted_statuses:
                        continue
                    emitted_statuses.add(ev.status)
                    emitted_any = True
                    last_emit_at = loop.time()
                    yield format_sse_event(
                        "order_status",
                        _event_payload(
                            current,
                            status_override=ev.status,
                            history_slice=list(running_history),
                        ),
                    )
                    if ev.status in _TERMINAL_ORDER_STATUSES:
                        return

                if not emitted_any and current.status not in emitted_statuses:
                    emitted_statuses.add(current.status)
                    emitted_any = True
                    last_emit_at = loop.time()
                    yield format_sse_event("order_status", _event_payload(current))
                    if current.status in _TERMINAL_ORDER_STATUSES:
                        return

                if not emitted_any:
                    elapsed_since_beat = loop.time() - last_emit_at
                    if elapsed_since_beat >= heartbeat_seconds:
                        last_emit_at = loop.time()
                        yield HEARTBEAT_COMMENT
        except asyncio.CancelledError:
            return

    return StreamingResponse(
        _stream(),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )


@router.post("/{order_id}/cancel", response_model=OrderResponse)
async def cancel_user_order(
    order_id: str,
    auth: AuthContext = Depends(get_current_auth),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> OrderResponse:
    """Cancel an order in PLACED or ACCEPTED status using compare-and-set."""
    order = await cancel_order(session, user_id=auth.user_id, order_id=order_id)
    return _to_order_response(order)
