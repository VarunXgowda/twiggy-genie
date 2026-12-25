"""Deterministic, concurrency-safe order lifecycle simulator (blueprint Sections 3.8 & 7.3)."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import Order, OrderStatusEvent

logger = logging.getLogger("twiggy.simulator")

NEXT_ORDER_STATUS: dict[str, str] = {
    "PLACED": "ACCEPTED",
    "ACCEPTED": "PREPARING",
    "PREPARING": "OUT_FOR_DELIVERY",
    "OUT_FOR_DELIVERY": "DELIVERED",
}

CANCELLABLE_STATUSES: tuple[str, ...] = ("PLACED", "ACCEPTED")
TERMINAL_STATUSES: frozenset[str] = frozenset({"DELIVERED", "CANCELLED"})


async def _step_order_once(
    session: AsyncSession,
    *,
    order_id: str,
    sim_step_seconds: int,
    now: datetime,
) -> bool:
    """Advance a single order by at most one state using compare-and-set.

    Returns True only when this caller actually performed a transition.
    """
    row = (
        await session.execute(
            select(Order.status, Order.next_transition_at).where(Order.id == order_id)
        )
    ).one_or_none()
    if row is None:
        return False

    current_status, next_at = row
    next_status = NEXT_ORDER_STATUS.get(current_status)
    if next_status is None or next_at is None or next_at > now:
        return False

    new_next_at: datetime | None = (
        next_at + timedelta(seconds=sim_step_seconds) if next_status in NEXT_ORDER_STATUS else None
    )

    cas_stmt = (
        update(Order)
        .where(
            Order.id == order_id,
            Order.status == current_status,
            Order.next_transition_at == next_at,
            Order.next_transition_at <= now,
        )
        .values(status=next_status, next_transition_at=new_next_at)
        .returning(Order.id)
    )
    updated_id = (await session.execute(cas_stmt)).scalar_one_or_none()
    if updated_id is None:
        # Another worker or cancellation won the race cleanly.
        return False

    event_stmt = (
        pg_insert(OrderStatusEvent)
        .values(order_id=order_id, status=next_status, at=next_at)
        .on_conflict_do_nothing(index_elements=[OrderStatusEvent.order_id, OrderStatusEvent.status])
    )
    await session.execute(event_stmt)
    return True


async def advance_order_if_due(
    session: AsyncSession,
    *,
    order_id: str,
    sim_step_seconds: int,
    now: datetime | None = None,
) -> int:
    """Advance one order through every overdue transition sequentially without skipping."""
    check_time = now if now is not None else datetime.now(UTC)
    transitions = 0
    # Bound iterations to the maximum number of lifecycle hops.
    for _ in range(len(NEXT_ORDER_STATUS)):
        advanced = await _step_order_once(
            session,
            order_id=order_id,
            sim_step_seconds=sim_step_seconds,
            now=check_time,
        )
        if not advanced:
            break
        transitions += 1
    if transitions:
        await session.commit()
    return transitions


async def advance_overdue_orders(
    session: AsyncSession,
    *,
    sim_step_seconds: int,
    now: datetime | None = None,
    limit: int = 100,
) -> int:
    """Advance all currently overdue non-terminal orders by one or more due steps."""
    check_time = now if now is not None else datetime.now(UTC)
    due_ids = list(
        (
            await session.execute(
                select(Order.id)
                .where(
                    Order.status.in_(tuple(NEXT_ORDER_STATUS.keys())),
                    Order.next_transition_at.is_not(None),
                    Order.next_transition_at <= check_time,
                )
                .order_by(Order.next_transition_at.asc())
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    total = 0
    for order_id in due_ids:
        total += await advance_order_if_due(
            session,
            order_id=order_id,
            sim_step_seconds=sim_step_seconds,
            now=check_time,
        )
    return total


async def run_simulator_loop(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    sim_step_seconds: int,
    stop_event: asyncio.Event,
    poll_seconds: float | None = None,
) -> None:
    """Background loop advancing overdue orders until stop_event is set."""
    interval = poll_seconds if poll_seconds is not None else max(1.0, min(sim_step_seconds, 5.0))
    while not stop_event.is_set():
        try:
            async with session_factory() as session:
                await advance_overdue_orders(session, sim_step_seconds=sim_step_seconds)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Order simulator tick failed")
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval)
        except TimeoutError:
            continue
