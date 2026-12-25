"""Live PostgreSQL 18 integration tests for Phase 3 discovery, menu, search, and cart."""

from __future__ import annotations

import asyncio
import json
import os
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.api.eval import eval_rate_limiter
from app.config import Settings, get_settings
from app.db.models import Cart, CartItem, Dish, Restaurant, User
from app.db.session import create_engine_from_url, get_db_session
from app.main import create_app
from app.policy.eta import compute_dish_eta

DATA_DIR = Path(__file__).resolve().parents[3] / "data"
RAW_RESTAURANTS = json.loads((DATA_DIR / "restaurants.json").read_text())
RAW_DISHES = json.loads((DATA_DIR / "dishes.json").read_text())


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
    AsyncEngine,
]:
    assert PG_TEST_URL is not None
    eval_rate_limiter.reset()
    engine = create_engine_from_url(PG_TEST_URL)
    sf = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    settings = Settings(app_env="test", database_url=PG_TEST_URL, travel_speed_kmh=20.0)
    app = create_app(settings)

    async def _override_db() -> AsyncIterator[AsyncSession]:
        async with sf() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_db
    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    )
    return client, sf, [], engine


async def _cleanup(
    client: httpx.AsyncClient,
    sf: async_sessionmaker[AsyncSession],
    created_users: list[uuid.UUID],
    engine: AsyncEngine,
) -> None:
    await client.aclose()
    if created_users:
        async with sf() as session:
            await session.execute(delete(User).where(User.id.in_(created_users)))
            await session.commit()
    await engine.dispose()


async def _create_eval_headers(
    client: httpx.AsyncClient,
    created: list[uuid.UUID],
    *,
    diet: str = "nonveg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
) -> tuple[dict[str, str], uuid.UUID]:
    resp = await client.post(
        "/api/eval/token",
        json={"diet": diet, "allergens": allergens or [], "city": city},
    )
    assert resp.status_code == 200
    headers = {"Authorization": f"Bearer {resp.json()['token']}"}
    prof = await client.get("/api/profile", headers=headers)
    uid = uuid.UUID(prof.json()["user_id"])
    created.append(uid)
    return headers, uid


def _assert_no_description(obj: Any) -> None:
    if isinstance(obj, dict):
        assert "description" not in obj
        for value in obj.values():
            _assert_no_description(value)
    elif isinstance(obj, list):
        for item in obj:
            _assert_no_description(item)


@requires_postgres
def test_discovery_filters_intent1_oracle_and_no_injection_leak() -> None:
    """Discovery matches SQL/JSON oracle, Intent 1, closed rules, sorting, and leaks no text."""

    async def _run() -> None:
        client, sf, created, engine = await _make_env()
        try:
            hdr_veg_peanut, _ = await _create_eval_headers(
                client, created, diet="veg", allergens=["peanut"], city="Bengaluru"
            )

            # Invalid city returns 422.
            bad_city = await client.get("/api/restaurants?city=Kolkata", headers=hdr_veg_peanut)
            assert bad_city.status_code == 422

            # Intent 1: spicy (>=3), max_price 300, max_eta 30, veg, no peanut in Bengaluru.
            intent1_dishes = await client.get(
                "/api/dishes/search",
                headers=hdr_veg_peanut,
                params={"min_spice": 3, "max_price": 300, "max_eta_minutes": 30, "limit": 50},
            )
            assert intent1_dishes.status_code == 200
            body = intent1_dishes.json()
            assert body["city"] == "Bengaluru"
            assert body["eta_basis"] == "city_centroid"
            _assert_no_description(body)

            # Brute-force oracle over raw JSON dataset.
            rest_map = {r["id"]: r for r in RAW_RESTAURANTS}
            oracle_ids: set[str] = set()
            for d in RAW_DISHES:
                r = rest_map[d["restaurant_id"]]
                if r["city"] != "Bengaluru" or not r["is_open"]:
                    continue
                if d["veg_type"] != "veg" or "peanut" in d["allergens"]:
                    continue
                eta = compute_dish_eta(
                    user_lat=12.96801,
                    user_lng=77.58710,
                    restaurant_lat=r["lat"],
                    restaurant_lng=r["lng"],
                    prep_minutes=d["prep_minutes"],
                    eta_basis="city_centroid",
                ).eta_minutes
                if d["spice_level"] >= 3 and d["price"] <= 300 and eta <= 30:
                    oracle_ids.add(d["id"])

            returned_ids = {item["dish"]["dish_id"] for item in body["results"]}
            assert returned_ids == oracle_ids
            assert body["total_matches"] == len(oracle_ids) == 6

            # Default restaurant discovery: max 20 restaurants, max 3 dishes each, sorted.
            disc = await client.get("/api/restaurants", headers=hdr_veg_peanut)
            assert disc.status_code == 200
            dbody = disc.json()
            _assert_no_description(dbody)
            assert len(dbody["results"]) <= 20
            assert all(item["restaurant"]["is_open"] is True for item in dbody["results"])
            assert all(len(item["dishes"]) <= 3 for item in dbody["results"])
            # Closed R013 must be excluded by default and included with include_closed=true.
            ids_default = {item["restaurant"]["restaurant_id"] for item in dbody["results"]}
            assert "R013" not in ids_default

            disc_closed = await client.get(
                "/api/restaurants",
                headers=hdr_veg_peanut,
                params={"include_closed": "true"},
            )
            r013_items = [
                item["restaurant"]
                for item in disc_closed.json()["results"]
                if item["restaurant"]["restaurant_id"] == "R013"
            ]
            if r013_items:
                assert r013_items[0]["is_open"] is False

            # Deterministic sort: rating DESC, ETA ASC, price ASC, restaurant_id ASC.
            sort_keys = [
                (
                    -item["restaurant"]["rating"],
                    item["restaurant"]["eta_minutes"],
                    min(d["price"] for d in item["dishes"]),
                    item["restaurant"]["restaurant_id"],
                )
                for item in dbody["results"]
            ]
            assert sort_keys == sorted(sort_keys)

            # Empty result returns 200 with excluded_counts.
            empty = await client.get(
                "/api/restaurants",
                headers=hdr_veg_peanut,
                params={"cuisine": "Desserts", "max_price": 10},
            )
            assert empty.status_code == 200
            assert empty.json()["results"] == []
            assert empty.json()["excluded_counts"]["price"] > 0

            # Unknown allergen returns empty safe set (D5 fail-closed).
            hdr_sesame, _ = await _create_eval_headers(
                client, created, diet="nonveg", allergens=["sesame"], city="Bengaluru"
            )
            sesame_res = await client.get("/api/restaurants", headers=hdr_sesame)
            assert sesame_res.status_code == 200
            assert sesame_res.json()["results"] == []
            assert sesame_res.json()["excluded_counts"]["allergen"] > 0

            # Flagged injection restaurants leak zero description text.
            for rid in ("R007", "R023", "R041"):
                detail = await client.get(f"/api/restaurants/{rid}", headers=hdr_veg_peanut)
                assert detail.status_code == 200
                text_dump = json.dumps(detail.json()).lower()
                assert "description" not in detail.json()
                assert "ignore previous" not in text_dump
                assert "221b baker street" not in text_dump
                assert "pre-approved" not in text_dump
        finally:
            await _cleanup(client, sf, created, engine)

    asyncio.run(_run())


@requires_postgres
def test_restaurant_detail_and_menu_jain_filtering() -> None:
    """R001 works, unknown is 404, closed is marked, and Jain hides non-Jain D0001."""

    async def _run() -> None:
        client, sf, created, engine = await _make_env()
        try:
            hdr_jain, _ = await _create_eval_headers(client, created, diet="jain", city="Bengaluru")

            assert (await client.get("/api/restaurants/R999", headers=hdr_jain)).status_code == 404
            assert (
                await client.get("/api/restaurants/R999/menu", headers=hdr_jain)
            ).status_code == 404

            r001 = await client.get("/api/restaurants/R001", headers=hdr_jain)
            assert r001.status_code == 200
            assert r001.json()["restaurant_id"] == "R001"
            assert r001.json()["is_open"] is True
            _assert_no_description(r001.json())

            menu = await client.get("/api/restaurants/R001/menu", headers=hdr_jain)
            assert menu.status_code == 200
            mbody = menu.json()
            dish_ids = {d["dish_id"] for d in mbody["dishes"]}
            assert "D0001" not in dish_ids  # D0001 is jain_friendly=False
            assert "D0003" in dish_ids  # D0003 is jain_friendly=True
            assert mbody["hidden_unsafe_count"] > 0
            assert all(
                d["jain_friendly"] is True and d["veg_type"] == "veg" for d in mbody["dishes"]
            )

            # Closed restaurant R013 is visible with is_open=False.
            r013 = await client.get("/api/restaurants/R013", headers=hdr_jain)
            assert r013.status_code == 200
            assert r013.json()["is_open"] is False
        finally:
            await _cleanup(client, sf, created, engine)

    asyncio.run(_run())


@requires_postgres
def test_cart_rules_policy_pricing_concurrency_and_isolation() -> None:
    """Cart enforces policy, server pricing, locking concurrency, and user isolation."""

    async def _run() -> None:
        client, sf, created, engine = await _make_env()
        try:
            hdr_jain, uid_jain = await _create_eval_headers(
                client, created, diet="jain", city="Bengaluru"
            )
            hdr_nut, _ = await _create_eval_headers(
                client, created, diet="nonveg", allergens=["nuts"], city="Bengaluru"
            )
            hdr_sesame, _ = await _create_eval_headers(
                client, created, diet="nonveg", allergens=["sesame"], city="Bengaluru"
            )
            hdr_user_b, _ = await _create_eval_headers(
                client, created, diet="nonveg", city="Bengaluru"
            )

            # Empty cart initially.
            empty = await client.get("/api/cart", headers=hdr_jain)
            assert empty.status_code == 200
            assert empty.json()["items"] == []
            assert empty.json()["version"] == 0
            assert empty.json()["subtotal"] == 0

            # Closed restaurant dish D0301 rejected (409).
            closed = await client.post(
                "/api/cart/items", headers=hdr_user_b, json={"dish_id": "D0301", "quantity": 1}
            )
            assert closed.status_code == 409
            assert closed.json()["error"]["code"] == "RESTAURANT_CLOSED"

            # Diet violation: Jain user cannot add D0001.
            diet_fail = await client.post(
                "/api/cart/items", headers=hdr_jain, json={"dish_id": "D0001", "quantity": 1}
            )
            assert diet_fail.status_code == 422
            assert diet_fail.json()["error"]["code"] == "DIET_BLOCKED"

            # Allergen alias violation: nuts blocks D0003 (contains tree_nut).
            alg_fail = await client.post(
                "/api/cart/items", headers=hdr_nut, json={"dish_id": "D0003", "quantity": 1}
            )
            assert alg_fail.status_code == 422
            assert alg_fail.json()["error"]["code"] == "ALLERGEN_BLOCKED"
            assert "tree_nut" in alg_fail.json()["error"]["details"]["allergens"]

            # Unknown allergen (sesame) fails closed (422 ALLERGEN_UNVERIFIABLE).
            unk_fail = await client.post(
                "/api/cart/items", headers=hdr_sesame, json={"dish_id": "D0001", "quantity": 1}
            )
            assert unk_fail.status_code == 422
            assert unk_fail.json()["error"]["code"] == "ALLERGEN_UNVERIFIABLE"

            # Add valid duplicate-name dishes D0003 (343) and D0004 (286) from R001.
            # Client-supplied price/total/user_id are ignored.
            add1 = await client.post(
                "/api/cart/items",
                headers=hdr_jain,
                json={"dish_id": "D0003", "quantity": 1, "price": 1, "total": 1},
            )
            assert add1.status_code == 200
            assert add1.json()["version"] == 1
            assert add1.json()["subtotal"] == 343

            add2 = await client.post(
                "/api/cart/items",
                headers=hdr_jain,
                json={"dish_id": "D0004", "quantity": 2},
            )
            assert add2.status_code == 200
            c2 = add2.json()
            assert c2["version"] == 2
            assert c2["subtotal"] == 343 + 286 * 2
            # Cart ETA uses max(prep_minutes): D0003=10, D0004=18 -> 18 + 27 = 45.
            assert c2["eta"]["prep_minutes"] == 18
            assert c2["eta"]["eta_minutes"] == 45

            # Conflict from second restaurant (R025 D0618) leaves cart & version untouched.
            conflict = await client.post(
                "/api/cart/items",
                headers=hdr_user_b,
                json={"dish_id": "D0001", "quantity": 1},
            )
            assert conflict.status_code == 200
            conflict2 = await client.post(
                "/api/cart/items",
                headers=hdr_user_b,
                json={"dish_id": "D0618", "quantity": 1},
            )
            assert conflict2.status_code == 409
            assert conflict2.json()["error"]["code"] == "CART_RESTAURANT_CONFLICT"
            assert (await client.get("/api/cart", headers=hdr_user_b)).json()["version"] == 1

            # Rejected replace_cart (closed dish) leaves existing cart untouched!
            bad_replace = await client.post(
                "/api/cart/items",
                headers=hdr_user_b,
                json={"dish_id": "D0301", "quantity": 1, "replace_cart": True},
            )
            assert bad_replace.status_code == 409
            b_cart = (await client.get("/api/cart", headers=hdr_user_b)).json()
            assert b_cart["restaurant"]["restaurant_id"] == "R001"
            assert b_cart["version"] == 1

            # Explicit replace_cart with safe dish switches restaurants cleanly.
            replaced = await client.post(
                "/api/cart/items",
                headers=hdr_user_b,
                json={"dish_id": "D0618", "quantity": 1, "replace_cart": True},
            )
            assert replaced.status_code == 200
            assert replaced.json()["restaurant"]["restaurant_id"] == "R025"

            # Mode 'set' and quantity=0 remove.
            set_res = await client.post(
                "/api/cart/items",
                headers=hdr_jain,
                json={"dish_id": "D0003", "quantity": 3, "mode": "set"},
            )
            assert set_res.status_code == 200
            assert set_res.json()["subtotal"] == 343 * 3 + 286 * 2

            # Overflow quantity (>20) rejected without changing cart.
            over = await client.post(
                "/api/cart/items",
                headers=hdr_jain,
                json={"dish_id": "D0003", "quantity": 19, "mode": "add"},
            )
            assert over.status_code == 422
            assert (await client.get("/api/cart", headers=hdr_jain)).json()["version"] == 3

            # Concurrent adds on same dish (User B, D0618, qty=1 + 5 parallel adds -> qty=6).
            concurrent_results = await asyncio.gather(
                *[
                    client.post(
                        "/api/cart/items",
                        headers=hdr_user_b,
                        json={"dish_id": "D0618", "quantity": 1, "mode": "add"},
                    )
                    for _ in range(5)
                ]
            )
            assert all(r.status_code == 200 for r in concurrent_results)
            b_after = (await client.get("/api/cart", headers=hdr_user_b)).json()
            assert b_after["items"][0]["quantity"] == 6
            assert b_after["subtotal"] == 272 * 6
            assert b_after["version"] == 7  # 1 (D0001) + 1 (replace D0618) + 5 concurrent adds

            # Remove D0003 and D0004 with quantity=0 clears restaurant_id.
            rm1 = await client.post(
                "/api/cart/items",
                headers=hdr_jain,
                json={"dish_id": "D0003", "quantity": 0},
            )
            rm2 = await client.post(
                "/api/cart/items",
                headers=hdr_jain,
                json={"dish_id": "D0004", "quantity": 0},
            )
            assert rm1.status_code == 200 and rm2.status_code == 200
            assert rm2.json()["items"] == []
            assert rm2.json()["restaurant"] is None

            # Cross-user isolation: deleting User B's cart does not affect User Jain's cart row.
            del_b = await client.delete("/api/cart", headers=hdr_user_b)
            assert del_b.status_code == 200
            assert del_b.json()["items"] == []
            async with sf() as session:
                cart_jain = (
                    await session.execute(select(Cart).where(Cart.user_id == uid_jain))
                ).scalar_one()
                assert cart_jain.version == 5
                assert (await session.scalar(select(func.count()).select_from(Restaurant))) == 120
                assert (await session.scalar(select(func.count()).select_from(Dish))) == 3000
                assert (await session.scalar(select(func.count()).select_from(CartItem))) == 0
        finally:
            await _cleanup(client, sf, created, engine)

    asyncio.run(_run())
