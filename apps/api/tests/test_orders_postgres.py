"""Live PostgreSQL 18 integration tests for Phase 4 preview, confirmations, orders, and simulator.

Uses temporary synthetic IDs (`R990`, `D990x`) only where price/closure mutations are tested,
and cleans up all test orders, users, dishes, and restaurants in teardown so the seeded
catalogue (120 restaurants, 3,000 dishes) stays completely untouched.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.api.eval import eval_rate_limiter
from app.config import Settings, get_settings
from app.db.models import (
    Cart,
    Confirmation,
    Dish,
    Order,
    OrderItem,
    OrderStatusEvent,
    Restaurant,
    User,
)
from app.db.session import create_engine_from_url, get_db_session
from app.errors import AppError
from app.main import create_app
from app.services.checkout_service import place_order, preview_order
from app.services.order_service import cancel_order, get_order
from app.simulator import advance_order_if_due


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


async def _make_env() -> tuple[
    httpx.AsyncClient,
    async_sessionmaker[AsyncSession],
    list[uuid.UUID],
    list[str],
    list[str],
    AsyncEngine,
]:
    assert PG_TEST_URL is not None
    eval_rate_limiter.reset()
    engine = create_engine_from_url(PG_TEST_URL)
    sf = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    settings = Settings(app_env="test", database_url=PG_TEST_URL)
    app = create_app(settings)

    async def _override_db() -> AsyncIterator[AsyncSession]:
        async with sf() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_db
    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    )
    return client, sf, [], [], [], engine


async def _cleanup(
    client: httpx.AsyncClient,
    sf: async_sessionmaker[AsyncSession],
    created_users: list[uuid.UUID],
    created_dishes: list[str],
    created_rests: list[str],
    engine: AsyncEngine,
) -> None:
    await client.aclose()
    async with sf() as session:
        if created_users:
            await session.execute(delete(Order).where(Order.user_id.in_(created_users)))
            await session.execute(delete(User).where(User.id.in_(created_users)))
        if created_dishes:
            await session.execute(delete(Dish).where(Dish.id.in_(created_dishes)))
        if created_rests:
            await session.execute(delete(Restaurant).where(Restaurant.id.in_(created_rests)))
        await session.commit()
    await engine.dispose()


async def _eval_user(
    client: httpx.AsyncClient,
    created_users: list[uuid.UUID],
    *,
    diet: str = "nonveg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
    budget: int | None = None,
) -> tuple[dict[str, str], uuid.UUID]:
    payload: dict[str, object] = {
        "diet": diet,
        "allergens": allergens or [],
        "city": city,
    }
    if budget is not None:
        payload["budget"] = budget
    resp = await client.post("/api/eval/token", json=payload)
    assert resp.status_code == 200
    hdr = {"Authorization": f"Bearer {resp.json()['token']}"}
    prof = (await client.get("/api/profile", headers=hdr)).json()
    uid = uuid.UUID(prof["user_id"])
    created_users.append(uid)
    return hdr, uid


@requires_postgres
def test_preview_budget_invalidation_and_security_attacks() -> None:
    """Tests empty cart, budget cap, expiry, cart/profile edits, price change, and close."""

    async def _run() -> None:
        client, sf, users, dishes, rests, engine = await _make_env()
        try:
            hdr_pune, uid_pune = await _eval_user(
                client, users, diet="veg", city="Pune", budget=400
            )
            hdr_other, _ = await _eval_user(client, users, diet="veg", city="Pune")

            # Empty cart -> CART_EMPTY.
            empty = await client.post("/api/orders/preview", headers=hdr_pune)
            assert empty.status_code == 422
            assert empty.json()["error"]["code"] == "CART_EMPTY"

            # Add 10 x D0408 (Pune, Rs 343 = Rs 3,430).
            add = await client.post(
                "/api/cart/items",
                headers=hdr_pune,
                json={"dish_id": "D0408", "quantity": 10},
            )
            assert add.status_code == 200

            # Exceeds Rs 400 profile budget -> BUDGET_EXCEEDED (no confirmation created).
            over = await client.post("/api/orders/preview", headers=hdr_pune)
            assert over.status_code == 422
            assert over.json()["error"]["code"] == "BUDGET_EXCEEDED"
            async with sf() as session:
                cnt = await session.scalar(
                    select(func.count())
                    .select_from(Confirmation)
                    .where(Confirmation.user_id == uid_pune)
                )
                assert cnt == 0

            # Preview with max_total=3430 succeeds and flags high_value.
            prev1 = await client.post(
                "/api/orders/preview", headers=hdr_pune, json={"max_total": 3430}
            )
            assert prev1.status_code == 200
            p1 = prev1.json()
            assert p1["confirmation_id"].startswith("cnf_")
            assert p1["total"] == 3430
            assert p1["requires_high_value_confirmation"] is True
            cnf1 = p1["confirmation_id"]

            # Missing / random / another user's confirmation ID rejected.
            assert (await client.post("/api/orders", headers=hdr_pune, json={})).status_code == 422
            rand_resp = await client.post(
                "/api/orders", headers=hdr_pune, json={"confirmation_id": "cnf_random_invalid"}
            )
            assert rand_resp.status_code == 404
            assert rand_resp.json()["error"]["code"] == "CONFIRMATION_INVALID"
            foreign_resp = await client.post(
                "/api/orders", headers=hdr_other, json={"confirmation_id": cnf1}
            )
            assert foreign_resp.status_code == 404
            assert foreign_resp.json()["error"]["code"] == "CONFIRMATION_INVALID"

            # Newer preview durably invalidates cnf1.
            prev2 = await client.post(
                "/api/orders/preview", headers=hdr_pune, json={"max_total": 3430}
            )
            assert prev2.status_code == 200
            cnf2 = prev2.json()["confirmation_id"]
            assert cnf2 != cnf1
            old_use = await client.post(
                "/api/orders",
                headers=hdr_pune,
                json={"confirmation_id": cnf1, "confirm_high_value": True},
            )
            assert old_use.status_code == 409
            assert old_use.json()["error"]["code"] == "CONFIRMATION_INVALID"

            # Expired confirmation rejected via injected clock.
            async with sf() as session:
                with pytest.raises(AppError) as exp_exc:
                    await place_order(
                        session,
                        user_id=uid_pune,
                        confirmation_id=cnf2,
                        confirm_high_value=True,
                        now=datetime.now(UTC) + timedelta(minutes=11),
                    )
                assert exp_exc.value.code == "CONFIRMATION_EXPIRED"

            # Cart edit after preview invalidates confirmation.
            await client.post(
                "/api/cart/items",
                headers=hdr_pune,
                json={"dish_id": "D0408", "quantity": 1, "mode": "set"},
            )
            stale_cart = await client.post(
                "/api/orders", headers=hdr_pune, json={"confirmation_id": cnf2}
            )
            assert stale_cart.status_code == 409
            assert stale_cart.json()["error"]["code"] in {"CONFIRMATION_INVALID", "CART_CHANGED"}

            # Profile change after preview invalidates confirmation.
            prev3 = await client.post(
                "/api/orders/preview", headers=hdr_pune, json={"max_total": 400}
            )
            cnf3 = prev3.json()["confirmation_id"]
            await client.patch("/api/profile", headers=hdr_pune, json={"allergens": ["sesame"]})
            stale_prof = await client.post(
                "/api/orders", headers=hdr_pune, json={"confirmation_id": cnf3}
            )
            assert stale_prof.status_code == 409
            assert stale_prof.json()["error"]["code"] == "CONFIRMATION_INVALID"

            # Synthetic restaurant/dish for safe price-change & closure invalidation tests.
            syn_r = "R990"
            syn_d = "D9901"
            rests.append(syn_r)
            dishes.append(syn_d)
            async with sf() as session:
                session.add(
                    Restaurant(
                        id=syn_r,
                        name="Synthetic Kitchen",
                        city="Bengaluru",
                        cuisine="South Indian",
                        description="Test restaurant",
                        lat=12.96801,
                        lng=77.58710,
                        rating=Decimal("4.5"),
                        opens=time(10, 0),
                        closes=time(23, 0),
                        is_open=True,
                        price_band=2,
                        injection_flag=False,
                    )
                )
                await session.flush()
                session.add(
                    Dish(
                        id=syn_d,
                        restaurant_id=syn_r,
                        name="Synth Dosa",
                        veg_type="veg",
                        jain_friendly=True,
                        spice_level=1,
                        allergens=[],
                        price=200,
                        prep_minutes=10,
                        rating=Decimal("4.5"),
                    )
                )
                await session.commit()

            hdr_syn, uid_syn = await _eval_user(client, users, diet="veg", city="Bengaluru")
            await client.post("/api/cart/items", headers=hdr_syn, json={"dish_id": syn_d})
            cnf_price = (await client.post("/api/orders/preview", headers=hdr_syn)).json()[
                "confirmation_id"
            ]
            # Change dish price in DB -> PRICE_CHANGED and invalidation persisted!
            async with sf() as session:
                d_row = await session.get(Dish, syn_d)
                assert d_row is not None
                d_row.price = 250
                await session.commit()
            price_fail = await client.post(
                "/api/orders", headers=hdr_syn, json={"confirmation_id": cnf_price}
            )
            assert price_fail.status_code == 409
            assert price_fail.json()["error"]["code"] == "PRICE_CHANGED"
            async with sf() as session:
                c_row = await session.get(Confirmation, cnf_price)
                assert c_row is not None and c_row.invalidated_at is not None

            # Close restaurant after preview -> RESTAURANT_CLOSED and invalidation persisted!
            cnf_close = (await client.post("/api/orders/preview", headers=hdr_syn)).json()[
                "confirmation_id"
            ]
            async with sf() as session:
                r_row = await session.get(Restaurant, syn_r)
                assert r_row is not None
                r_row.is_open = False
                await session.commit()
            close_fail = await client.post(
                "/api/orders", headers=hdr_syn, json={"confirmation_id": cnf_close}
            )
            assert close_fail.status_code == 409
            assert close_fail.json()["error"]["code"] == "RESTAURANT_CLOSED"
            async with sf() as session:
                c_row2 = await session.get(Confirmation, cnf_close)
                assert c_row2 is not None and c_row2.invalidated_at is not None
                assert (
                    await session.scalar(
                        select(func.count()).select_from(Order).where(Order.user_id == uid_syn)
                    )
                ) == 0
        finally:
            await _cleanup(client, sf, users, dishes, rests, engine)

    asyncio.run(_run())


@requires_postgres
def test_high_value_boundaries_1999_2000_2001() -> None:
    """Rs 1,999 and Rs 2,000 place directly; Rs 2,001 requires second explicit flag."""

    async def _run() -> None:
        client, sf, users, dishes, rests, engine = await _make_env()
        try:
            syn_r = "R991"
            rests.append(syn_r)
            async with sf() as session:
                session.add(
                    Restaurant(
                        id=syn_r,
                        name="Boundary Kitchen",
                        city="Bengaluru",
                        cuisine="South Indian",
                        description="Test restaurant",
                        lat=12.96801,
                        lng=77.58710,
                        rating=Decimal("4.5"),
                        opens=time(10, 0),
                        closes=time(23, 0),
                        is_open=True,
                        price_band=3,
                        injection_flag=False,
                    )
                )
                await session.flush()
                for did, price in (("D9911", 1999), ("D9912", 2000), ("D9913", 2001)):
                    dishes.append(did)
                    session.add(
                        Dish(
                            id=did,
                            restaurant_id=syn_r,
                            name=f"Dish {price}",
                            veg_type="veg",
                            jain_friendly=True,
                            spice_level=0,
                            allergens=[],
                            price=price,
                            prep_minutes=10,
                            rating=Decimal("4.0"),
                        )
                    )
                await session.commit()

            # 1999 and 2000 succeed WITHOUT confirm_high_value.
            for did, expected_total in (("D9911", 1999), ("D9912", 2000)):
                hdr, _ = await _eval_user(client, users, diet="veg", city="Bengaluru")
                await client.post("/api/cart/items", headers=hdr, json={"dish_id": did})
                prev = (await client.post("/api/orders/preview", headers=hdr)).json()
                assert prev["requires_high_value_confirmation"] is False
                placed = await client.post(
                    "/api/orders",
                    headers=hdr,
                    json={"confirmation_id": prev["confirmation_id"]},
                )
                assert placed.status_code == 201
                assert placed.json()["total"] == expected_total

            # 2001 requires confirm_high_value; first attempt does NOT consume confirmation.
            hdr_hv, _ = await _eval_user(client, users, diet="veg", city="Bengaluru")
            await client.post("/api/cart/items", headers=hdr_hv, json={"dish_id": "D9913"})
            prev_hv = (await client.post("/api/orders/preview", headers=hdr_hv)).json()
            assert prev_hv["requires_high_value_confirmation"] is True
            cnf_hv = prev_hv["confirmation_id"]

            reject_hv = await client.post(
                "/api/orders", headers=hdr_hv, json={"confirmation_id": cnf_hv}
            )
            assert reject_hv.status_code == 409
            assert reject_hv.json()["error"]["code"] == "HIGH_VALUE_CONFIRMATION_REQUIRED"

            async with sf() as session:
                conf = await session.get(Confirmation, cnf_hv)
                assert conf is not None and conf.used_at is None and conf.invalidated_at is None

            # Retry SAME confirmation ID with confirm_high_value=true succeeds!
            ok_hv = await client.post(
                "/api/orders",
                headers=hdr_hv,
                json={"confirmation_id": cnf_hv, "confirm_high_value": True},
            )
            assert ok_hv.status_code == 201
            assert ok_hv.json()["total"] == 2001
        finally:
            await _cleanup(client, sf, users, dishes, rests, engine)

    asyncio.run(_run())


@requires_postgres
def test_twenty_concurrent_placements_create_exactly_one_order() -> None:
    """20 parallel place_order calls on one confirmation yield exactly 1 order."""

    async def _run() -> None:
        client, sf, users, dishes, rests, engine = await _make_env()
        try:
            hdr, uid = await _eval_user(client, users, diet="veg", city="Bengaluru")
            await client.post("/api/cart/items", headers=hdr, json={"dish_id": "D0001"})
            async with sf() as session:
                prev = await preview_order(session, user_id=uid)
            cnf_id = prev.confirmation_id

            async def _attempt() -> str:
                async with sf() as s:
                    try:
                        order = await place_order(s, user_id=uid, confirmation_id=cnf_id)
                        return f"OK:{order.order_id}"
                    except AppError as exc:
                        return f"ERR:{exc.code}"

            outcomes = await asyncio.gather(*[_attempt() for _ in range(20)])
            winners = [o for o in outcomes if o.startswith("OK:")]
            losers = [o for o in outcomes if o.startswith("ERR:")]
            assert len(winners) == 1
            assert len(losers) == 19
            assert all(o == "ERR:CONFIRMATION_USED" for o in losers)

            winning_order_id = winners[0].split(":", 1)[1]
            async with sf() as session:
                assert (
                    await session.scalar(
                        select(func.count()).select_from(Order).where(Order.user_id == uid)
                    )
                ) == 1
                assert (
                    await session.scalar(
                        select(func.count())
                        .select_from(OrderItem)
                        .where(OrderItem.order_id == winning_order_id)
                    )
                ) == 1
                assert (
                    await session.scalar(
                        select(func.count())
                        .select_from(OrderStatusEvent)
                        .where(OrderStatusEvent.order_id == winning_order_id)
                    )
                ) == 1
                conf = await session.get(Confirmation, cnf_id)
                assert conf is not None and conf.used_at is not None
                cart = (await session.execute(select(Cart).where(Cart.user_id == uid))).scalar_one()
                assert cart.restaurant_id is None
        finally:
            await _cleanup(client, sf, users, dishes, rests, engine)

    asyncio.run(_run())


@requires_postgres
def test_order_lifecycle_cancellation_isolation_and_race() -> None:
    """Simulator advances sequentially with no skips; cancel enforces CAS and isolation."""

    async def _run() -> None:
        client, sf, users, dishes, rests, engine = await _make_env()
        try:
            hdr_a, uid_a = await _eval_user(client, users, diet="veg", city="Bengaluru")
            hdr_b, _ = await _eval_user(client, users, diet="veg", city="Bengaluru")

            t0 = datetime(2026, 12, 24, 12, 0, 0, tzinfo=UTC)
            await client.post("/api/cart/items", headers=hdr_a, json={"dish_id": "D0001"})
            async with sf() as session:
                prev = await preview_order(session, user_id=uid_a, now=t0)
                placed = await place_order(
                    session, user_id=uid_a, confirmation_id=prev.confirmation_id, now=t0
                )
            oid = placed.order_id
            assert placed.status == "PLACED"

            # User B gets 404 tracking or cancelling User A's order.
            assert (await client.get(f"/api/orders/{oid}", headers=hdr_b)).status_code == 404
            assert (
                await client.post(f"/api/orders/{oid}/cancel", headers=hdr_b)
            ).status_code == 404

            # User A sees order in history.
            hist = await client.get("/api/orders", headers=hdr_a)
            assert hist.status_code == 200
            assert [o["order_id"] for o in hist.json()["orders"]] == [oid]

            # Jump clock forward 10 minutes -> catches up cleanly through all 5 states.
            async with sf() as session:
                view = await get_order(
                    session, user_id=uid_a, order_id=oid, now=t0 + timedelta(minutes=10)
                )
            assert view.status == "DELIVERED"
            assert [h.status for h in view.history] == [
                "PLACED",
                "ACCEPTED",
                "PREPARING",
                "OUT_FOR_DELIVERY",
                "DELIVERED",
            ]

            # Cannot cancel delivered order.
            cancel_del = await client.post(f"/api/orders/{oid}/cancel", headers=hdr_a)
            assert cancel_del.status_code == 409
            assert cancel_del.json()["error"]["code"] == "NOT_CANCELLABLE"

            # Second order: cancel in PLACED succeeds and simulator never moves it.
            await client.post("/api/cart/items", headers=hdr_a, json={"dish_id": "D0001"})
            async with sf() as session:
                prev2 = await preview_order(session, user_id=uid_a, now=t0)
                o2 = await place_order(
                    session, user_id=uid_a, confirmation_id=prev2.confirmation_id, now=t0
                )
                c2 = await cancel_order(
                    session, user_id=uid_a, order_id=o2.order_id, now=t0 + timedelta(seconds=5)
                )
                assert c2.status == "CANCELLED"
                moved = await advance_order_if_due(
                    session,
                    order_id=o2.order_id,
                    sim_step_seconds=30,
                    now=t0 + timedelta(hours=1),
                )
                assert moved == 0

            # Third order: race cancel vs simulator at ACCEPTED -> PREPARING boundary.
            await client.post("/api/cart/items", headers=hdr_a, json={"dish_id": "D0001"})
            async with sf() as session:
                prev3 = await preview_order(session, user_id=uid_a, now=t0)
                o3 = await place_order(
                    session, user_id=uid_a, confirmation_id=prev3.confirmation_id, now=t0
                )
                # Move to ACCEPTED first.
                await advance_order_if_due(
                    session,
                    order_id=o3.order_id,
                    sim_step_seconds=30,
                    now=t0 + timedelta(seconds=31),
                )

            async def _race_cancel() -> str:
                async with sf() as s:
                    try:
                        res = await cancel_order(
                            s, user_id=uid_a, order_id=o3.order_id, now=t0 + timedelta(seconds=61)
                        )
                        return res.status
                    except AppError as exc:
                        return exc.code

            async def _race_sim() -> int:
                async with sf() as s:
                    return await advance_order_if_due(
                        s, order_id=o3.order_id, sim_step_seconds=30, now=t0 + timedelta(seconds=61)
                    )

            cancel_res, _sim_res = await asyncio.gather(_race_cancel(), _race_sim())
            async with sf() as session:
                final = await session.get(Order, o3.order_id)
                assert final is not None
                events = list(
                    (
                        await session.execute(
                            select(OrderStatusEvent.status).where(
                                OrderStatusEvent.order_id == o3.order_id
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
            if final.status == "CANCELLED":
                assert cancel_res == "CANCELLED"
                assert final.next_transition_at is None
                assert "PREPARING" not in events
            else:
                assert final.status == "PREPARING"
                assert cancel_res == "NOT_CANCELLABLE"
                assert "CANCELLED" not in events
        finally:
            await _cleanup(client, sf, users, dishes, rests, engine)

    asyncio.run(_run())
