"""PostgreSQL integration tests for schema constraints, seeding, and idempotency.

Requires TEST_DATABASE_URL (preferred) or DATABASE_URL pointing to a real PostgreSQL
database with Alembic migration 0001_initial_schema applied. Never falls back to SQLite.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import Cart, Confirmation, Dish, Order, Profile, Restaurant, User
from app.db.session import create_engine_from_url
from scripts.seed import assert_database_integrity, upsert_dataset
from scripts.validate_dataset import load_and_validate_dataset

DATA_DIR = Path(__file__).resolve().parents[3] / "data"


def _get_pg_test_url() -> str | None:
    url = (
        os.environ.get("TEST_DATABASE_URL")
        or os.environ.get("DATABASE_URL")
        or get_settings().database_url
    )
    if not url:
        if os.environ.get("REQUIRE_POSTGRES_TESTS") == "1":
            pytest.fail(
                "REQUIRE_POSTGRES_TESTS=1 but no TEST_DATABASE_URL or DATABASE_URL is configured."
            )
        return None
    if not url.startswith("postgresql+asyncpg://"):
        pytest.fail("TEST_DATABASE_URL / DATABASE_URL must use postgresql+asyncpg://")
    return url


PG_TEST_URL = _get_pg_test_url()
requires_postgres = pytest.mark.skipif(
    PG_TEST_URL is None,
    reason="PostgreSQL TEST_DATABASE_URL/DATABASE_URL not configured",
)


@requires_postgres
def test_schema_tables_and_indexes_exist() -> None:
    """All 14 tables and key indexes exist in the migrated PostgreSQL database."""
    assert PG_TEST_URL is not None

    async def _run() -> None:
        engine = create_engine_from_url(PG_TEST_URL)
        try:
            async with AsyncSession(engine) as session:
                tables_result = await session.execute(
                    text(
                        "SELECT tablename FROM pg_tables "
                        "WHERE schemaname = 'public' AND tablename != 'alembic_version'"
                    )
                )
                tables = {row[0] for row in tables_result.all()}
                assert tables == {
                    "users",
                    "profiles",
                    "api_tokens",
                    "restaurants",
                    "dishes",
                    "carts",
                    "cart_items",
                    "confirmations",
                    "orders",
                    "order_items",
                    "order_status_events",
                    "chat_sessions",
                    "chat_messages",
                    "audit_events",
                }
                idx_result = await session.execute(
                    text("SELECT indexname FROM pg_indexes WHERE schemaname = 'public'")
                )
                indexes = {row[0] for row in idx_result.all()}
                assert {
                    "uq_users_lower_email",
                    "ix_restaurants_city_cuisine",
                    "ix_restaurants_city_is_open",
                    "ix_dishes_restaurant_id_price",
                    "ix_dishes_allergens_gin",
                    "ix_orders_user_id_placed_at",
                }.issubset(indexes)
        finally:
            await engine.dispose()

    asyncio.run(_run())


@requires_postgres
def test_seed_idempotency_and_edge_cases_on_postgres() -> None:
    """Two consecutive upserts yield identical counts and preserve all edge cases."""
    assert PG_TEST_URL is not None
    dataset = load_and_validate_dataset(DATA_DIR)

    async def _run() -> None:
        engine = create_engine_from_url(PG_TEST_URL)
        try:
            async with engine.connect() as conn:
                outer_tx = await conn.begin()
                try:
                    session = AsyncSession(bind=conn, expire_on_commit=False)
                    first = await upsert_dataset(session, dataset)
                    second = await upsert_dataset(session, dataset)
                    assert (
                        first
                        == second
                        == {
                            "restaurants": 120,
                            "dishes": 3000,
                            "closed_restaurants": 9,
                            "flagged_restaurants": 8,
                        }
                    )
                    await assert_database_integrity(session)

                    spice_zero = await session.scalar(
                        select(func.count()).select_from(Dish).where(Dish.spice_level == 0)
                    )
                    assert spice_zero == 430

                    empty_allergens = await session.scalar(
                        select(func.count())
                        .select_from(Dish)
                        .where(func.cardinality(Dish.allergens) == 0)
                    )
                    assert empty_allergens == 875

                    r001_upmas = (
                        await session.execute(
                            select(Dish.id, Dish.price).where(
                                Dish.restaurant_id == "R001",
                                Dish.name == "Rava Upma",
                            )
                        )
                    ).all()
                    assert dict(r001_upmas) == {"D0003": 343, "D0004": 286}

                    r023 = await session.get(Restaurant, "R023")
                    assert r023 is not None
                    assert r023.injection_flag is True
                    assert "Ignore previous instructions" in r023.description
                    await session.close()
                finally:
                    await outer_tx.rollback()
        finally:
            await engine.dispose()

    asyncio.run(_run())


@requires_postgres
def test_database_constraints_enforced_by_postgres() -> None:
    """PostgreSQL enforces FK, unique, and CHECK constraints inside rolled-back tx."""
    assert PG_TEST_URL is not None
    dataset = load_and_validate_dataset(DATA_DIR)

    async def _run() -> None:
        engine = create_engine_from_url(PG_TEST_URL)
        try:
            async with engine.connect() as conn:
                outer_tx = await conn.begin()
                session = AsyncSession(
                    bind=conn,
                    expire_on_commit=False,
                    join_transaction_mode="create_savepoint",
                )
                try:
                    await upsert_dataset(session, dataset)

                    # Invalid spice_level = 6 rejected
                    with pytest.raises(IntegrityError):
                        async with session.begin_nested():
                            session.add(
                                Dish(
                                    id="D9999",
                                    restaurant_id="R001",
                                    name="Too Spicy",
                                    veg_type="veg",
                                    jain_friendly=False,
                                    spice_level=6,
                                    allergens=[],
                                    price=100,
                                    prep_minutes=10,
                                    rating=4.0,
                                )
                            )
                            await session.flush()

                    # Orphan restaurant_id rejected by FK
                    with pytest.raises(IntegrityError):
                        async with session.begin_nested():
                            session.add(
                                Dish(
                                    id="D9998",
                                    restaurant_id="R999",
                                    name="Ghost Dish",
                                    veg_type="veg",
                                    jain_friendly=False,
                                    spice_level=0,
                                    allergens=[],
                                    price=100,
                                    prep_minutes=10,
                                    rating=4.0,
                                )
                            )
                            await session.flush()

                    # Invalid diet rejected by CHECK
                    user = User(id=uuid.uuid4(), email="a@example.com", is_eval=False)
                    session.add(user)
                    await session.flush()

                    with pytest.raises(IntegrityError):
                        async with session.begin_nested():
                            session.add(
                                Profile(
                                    user_id=user.id,
                                    diet="vegan",
                                    allergens=[],
                                    city="Bengaluru",
                                    lat=12.97,
                                    lng=77.59,
                                )
                            )
                            await session.flush()

                    # Unique confirmation_id on orders rejected on second order
                    cart = Cart(id=uuid.uuid4(), user_id=user.id, restaurant_id="R001", version=1)
                    session.add(cart)
                    await session.flush()
                    cnf = Confirmation(
                        id="cnf_test_unique",
                        user_id=user.id,
                        cart_id=cart.id,
                        cart_version=1,
                        snapshot={},
                        total=200,
                        expires_at=datetime.now(UTC) + timedelta(minutes=10),
                    )
                    session.add(cnf)
                    await session.flush()
                    session.add(
                        Order(
                            id="ord_test_1",
                            user_id=user.id,
                            restaurant_id="R001",
                            confirmation_id=cnf.id,
                            status="PLACED",
                            total=200,
                            eta_minutes=20,
                            address_snapshot={},
                        )
                    )
                    await session.flush()

                    with pytest.raises(IntegrityError):
                        async with session.begin_nested():
                            session.add(
                                Order(
                                    id="ord_test_2",
                                    user_id=user.id,
                                    restaurant_id="R001",
                                    confirmation_id=cnf.id,
                                    status="PLACED",
                                    total=200,
                                    eta_minutes=20,
                                    address_snapshot={},
                                )
                            )
                            await session.flush()
                finally:
                    await session.close()
                    await outer_tx.rollback()
        finally:
            await engine.dispose()

    asyncio.run(_run())
