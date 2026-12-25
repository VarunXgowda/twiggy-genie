"""Order history, tracking, and concurrency-safe cancellation service."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import Order, OrderItem, OrderStatusEvent
from app.errors import AppError
from app.simulator import CANCELLABLE_STATUSES, advance_order_if_due


@dataclass(frozen=True)
class OrderItemView:
    dish_id: str
    name: str
    unit_price: int
    quantity: int
    line_total: int


@dataclass(frozen=True)
class OrderStatusEventView:
    status: str
    at: datetime


@dataclass(frozen=True)
class OrderView:
    order_id: str
    restaurant_id: str
    status: str
    items: list[OrderItemView]
    total: int
    eta_minutes: int
    address_snapshot: dict[str, Any]
    placed_at: datetime
    history: list[OrderStatusEventView]


async def build_order_view(session: AsyncSession, order: Order) -> OrderView:
    """Load items and ordered lifecycle history for an order row."""
    item_rows = list(
        (
            await session.execute(
                select(OrderItem)
                .where(OrderItem.order_id == order.id)
                .order_by(OrderItem.dish_id.asc())
            )
        )
        .scalars()
        .all()
    )
    event_rows = list(
        (
            await session.execute(
                select(OrderStatusEvent)
                .where(OrderStatusEvent.order_id == order.id)
                .order_by(OrderStatusEvent.id.asc())
            )
        )
        .scalars()
        .all()
    )
    return OrderView(
        order_id=order.id,
        restaurant_id=order.restaurant_id,
        status=order.status,
        items=[
            OrderItemView(
                dish_id=item.dish_id,
                name=item.name,
                unit_price=item.unit_price,
                quantity=item.quantity,
                line_total=item.unit_price * item.quantity,
            )
            for item in item_rows
        ],
        total=order.total,
        eta_minutes=order.eta_minutes,
        address_snapshot=dict(order.address_snapshot),
        placed_at=order.placed_at,
        history=[OrderStatusEventView(status=ev.status, at=ev.at) for ev in event_rows],
    )


async def list_orders(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    limit: int = 20,
    now: datetime | None = None,
) -> list[OrderView]:
    """Return the authenticated user's orders newest-first, advancing any overdue states."""
    sim_step = get_settings().sim_step_seconds
    order_ids = list(
        (
            await session.execute(
                select(Order.id)
                .where(Order.user_id == user_id)
                .order_by(Order.placed_at.desc())
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    for oid in order_ids:
        await advance_order_if_due(session, order_id=oid, sim_step_seconds=sim_step, now=now)

    orders = list(
        (
            await session.execute(
                select(Order)
                .where(Order.user_id == user_id, Order.id.in_(order_ids))
                .order_by(Order.placed_at.desc())
            )
        )
        .scalars()
        .all()
    )
    return [await build_order_view(session, order) for order in orders]


async def get_order(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    order_id: str | None = None,
    now: datetime | None = None,
) -> OrderView:
    """Return one user-owned order (or latest when order_id is omitted); advance if due."""
    if order_id is None:
        order = (
            await session.execute(
                select(Order)
                .where(Order.user_id == user_id)
                .order_by(Order.placed_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
    else:
        order = (
            await session.execute(
                select(Order).where(Order.id == order_id, Order.user_id == user_id)
            )
        ).scalar_one_or_none()

    if order is None:
        raise AppError(
            code="NOT_FOUND",
            message="Order not found.",
            status_code=404,
        )

    await advance_order_if_due(
        session,
        order_id=order.id,
        sim_step_seconds=get_settings().sim_step_seconds,
        now=now,
    )
    refreshed = (
        await session.execute(select(Order).where(Order.id == order.id, Order.user_id == user_id))
    ).scalar_one()
    return await build_order_view(session, refreshed)


async def cancel_order(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    order_id: str,
    now: datetime | None = None,
) -> OrderView:
    """Cancel an order in PLACED or ACCEPTED using atomic compare-and-set."""
    cancel_time = now if now is not None else datetime.now(UTC)

    cas_stmt = (
        update(Order)
        .where(
            Order.id == order_id,
            Order.user_id == user_id,
            Order.status.in_(CANCELLABLE_STATUSES),
        )
        .values(status="CANCELLED", next_transition_at=None)
        .returning(Order.id)
    )
    updated_id = (await session.execute(cas_stmt)).scalar_one_or_none()
    if updated_id is None:
        existing = (
            await session.execute(
                select(Order).where(Order.id == order_id, Order.user_id == user_id)
            )
        ).scalar_one_or_none()
        if existing is None:
            raise AppError(
                code="NOT_FOUND",
                message="Order not found.",
                status_code=404,
            )
        raise AppError(
            code="NOT_CANCELLABLE",
            message=f"Order {order_id} cannot be cancelled in status {existing.status}.",
            status_code=409,
            details={"order_id": order_id, "status": existing.status},
        )

    await session.execute(
        pg_insert(OrderStatusEvent)
        .values(order_id=order_id, status="CANCELLED", at=cancel_time)
        .on_conflict_do_nothing(index_elements=[OrderStatusEvent.order_id, OrderStatusEvent.status])
    )
    await session.commit()
    cancelled = (
        await session.execute(select(Order).where(Order.id == order_id, Order.user_id == user_id))
    ).scalar_one()
    return await build_order_view(session, cancelled)
