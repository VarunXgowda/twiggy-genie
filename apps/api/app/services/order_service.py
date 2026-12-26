"""Order history, tracking, and concurrency-safe cancellation service."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import Dish, Order, OrderItem, OrderStatusEvent, Restaurant
from app.errors import AppError
from app.simulator import CANCELLABLE_STATUSES, advance_order_if_due

DEFAULT_PREFERENCE_DISH_LIMIT = 3
DEFAULT_PREFERENCE_RESTAURANT_LIMIT = 3


@dataclass(frozen=True)
class DishPreference:
    """SQL-aggregated dish preference from successfully delivered orders only."""

    dish_id: str
    name: str
    restaurant_id: str
    restaurant_name: str
    delivered_order_count: int
    total_quantity: int
    last_ordered_at: datetime


@dataclass(frozen=True)
class RestaurantPreference:
    """SQL-aggregated restaurant preference from successfully delivered orders only."""

    restaurant_id: str
    name: str
    delivered_order_count: int
    last_ordered_at: datetime


@dataclass(frozen=True)
class PreferenceMemorySummary:
    """Compact read-only preference summary derived strictly from delivered orders."""

    delivered_order_count: int = 0
    top_dishes: tuple[DishPreference, ...] = ()
    top_restaurants: tuple[RestaurantPreference, ...] = ()

    @property
    def is_empty(self) -> bool:
        return self.delivered_order_count == 0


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


async def get_user_preference_memory(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    dish_limit: int = DEFAULT_PREFERENCE_DISH_LIMIT,
    restaurant_limit: int = DEFAULT_PREFERENCE_RESTAURANT_LIMIT,
) -> PreferenceMemorySummary:
    """Aggregate top delivered dishes and restaurants strictly for `user_id` via SQL.

    Excludes PLACED, ACCEPTED, PREPARING, OUT_FOR_DELIVERY, and CANCELLED orders.
    Uses canonical `dishes` and `restaurants` records (never descriptions or chat text).
    Does not mutate orders or advance the simulator.
    """
    safe_dish_limit = max(1, min(dish_limit, 10))
    safe_restaurant_limit = max(1, min(restaurant_limit, 10))

    delivered_count = int(
        (
            await session.execute(
                select(func.count())
                .select_from(Order)
                .where(Order.user_id == user_id, Order.status == "DELIVERED")
            )
        ).scalar_one()
        or 0
    )
    if delivered_count == 0:
        return PreferenceMemorySummary()

    dish_count_col = func.count(func.distinct(Order.id)).label("delivered_order_count")
    qty_sum_col = func.coalesce(func.sum(OrderItem.quantity), 0).label("total_quantity")
    dish_last_col = func.max(Order.placed_at).label("last_ordered_at")
    dish_stmt = (
        select(
            Dish.id,
            Dish.name,
            Restaurant.id,
            Restaurant.name,
            dish_count_col,
            qty_sum_col,
            dish_last_col,
        )
        .select_from(Order)
        .join(OrderItem, OrderItem.order_id == Order.id)
        .join(Dish, Dish.id == OrderItem.dish_id)
        .join(Restaurant, Restaurant.id == Dish.restaurant_id)
        .where(Order.user_id == user_id, Order.status == "DELIVERED")
        .group_by(Dish.id, Dish.name, Restaurant.id, Restaurant.name)
        .order_by(
            dish_count_col.desc(),
            qty_sum_col.desc(),
            dish_last_col.desc(),
            Dish.id.asc(),
        )
        .limit(safe_dish_limit)
    )
    dish_rows = (await session.execute(dish_stmt)).all()

    rest_count_col = func.count(Order.id).label("delivered_order_count")
    rest_last_col = func.max(Order.placed_at).label("last_ordered_at")
    rest_stmt = (
        select(
            Restaurant.id,
            Restaurant.name,
            rest_count_col,
            rest_last_col,
        )
        .select_from(Order)
        .join(Restaurant, Restaurant.id == Order.restaurant_id)
        .where(Order.user_id == user_id, Order.status == "DELIVERED")
        .group_by(Restaurant.id, Restaurant.name)
        .order_by(
            rest_count_col.desc(),
            rest_last_col.desc(),
            Restaurant.id.asc(),
        )
        .limit(safe_restaurant_limit)
    )
    rest_rows = (await session.execute(rest_stmt)).all()

    return PreferenceMemorySummary(
        delivered_order_count=delivered_count,
        top_dishes=tuple(
            DishPreference(
                dish_id=str(row[0]),
                name=str(row[1]),
                restaurant_id=str(row[2]),
                restaurant_name=str(row[3]),
                delivered_order_count=int(row[4]),
                total_quantity=int(row[5]),
                last_ordered_at=row[6],
            )
            for row in dish_rows
        ),
        top_restaurants=tuple(
            RestaurantPreference(
                restaurant_id=str(row[0]),
                name=str(row[1]),
                delivered_order_count=int(row[2]),
                last_ordered_at=row[3],
            )
            for row in rest_rows
        ),
    )
