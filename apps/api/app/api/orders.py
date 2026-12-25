"""Checkout preview, order placement, history, tracking, and cancellation routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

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
from app.db.session import get_db_session
from app.services.checkout_service import place_order, preview_order
from app.services.order_service import OrderView, cancel_order, get_order, list_orders

router = APIRouter(prefix="/api/orders", tags=["orders"])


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


@router.post("/{order_id}/cancel", response_model=OrderResponse)
async def cancel_user_order(
    order_id: str,
    auth: AuthContext = Depends(get_current_auth),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> OrderResponse:
    """Cancel an order in PLACED or ACCEPTED status using compare-and-set."""
    order = await cancel_order(session, user_id=auth.user_id, order_id=order_id)
    return _to_order_response(order)
