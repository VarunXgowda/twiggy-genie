"""PostgreSQL 18 integration tests for Phase 2 auth, tokens, profile, and eval endpoint.

Creates isolated test users per test and deletes them explicitly in teardown so the
seeded catalogue (120 restaurants, 3,000 dishes) stays untouched and zero test rows remain.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.api.auth import auth_rate_limiter
from app.api.eval import eval_rate_limiter
from app.auth.tokens import hash_token
from app.config import Settings, get_settings
from app.db.models import ApiToken, Cart, Dish, Profile, Restaurant, User
from app.db.session import create_engine_from_url, get_db_session
from app.main import create_app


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


async def _make_test_env() -> tuple[
    httpx.AsyncClient,
    async_sessionmaker[AsyncSession],
    list[uuid.UUID],
    AsyncEngine,
]:
    assert PG_TEST_URL is not None
    auth_rate_limiter.reset()
    eval_rate_limiter.reset()
    engine = create_engine_from_url(PG_TEST_URL)
    session_factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    settings = Settings(app_env="test", database_url=PG_TEST_URL, token_ttl_days=90)
    app = create_app(settings)

    async def _override_db() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_db
    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    )
    created_users: list[uuid.UUID] = []
    return client, session_factory, created_users, engine


async def _cleanup(
    client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    created_users: list[uuid.UUID],
    engine: AsyncEngine,
) -> None:
    await client.aclose()
    if created_users:
        async with session_factory() as session:
            await session.execute(delete(User).where(User.id.in_(created_users)))
            await session.commit()
    await engine.dispose()


@requires_postgres
def test_signup_validation_argon2id_and_concurrency() -> None:
    """Signup hashes passwords with Argon2id and enforces unique email under concurrency."""

    async def _run() -> None:
        client, sf, created, engine = await _make_test_env()
        try:
            tag = uuid.uuid4().hex[:10]
            email = f"User_{tag}@Example.COM"
            pw = "SecurePass!2026"

            # Weak password and invalid email rejected.
            weak = await client.post("/api/auth/signup", json={"email": email, "password": "short"})
            assert weak.status_code == 422
            bad_email = await client.post(
                "/api/auth/signup", json={"email": "not-an-email", "password": pw}
            )
            assert bad_email.status_code == 422

            # Concurrent duplicate signup: exactly one 201 and one 409.
            r1, r2 = await asyncio.gather(
                client.post(
                    "/api/auth/signup",
                    json={"email": email, "password": pw, "city": "bangalore", "diet": "veg"},
                ),
                client.post(
                    "/api/auth/signup",
                    json={"email": email.lower(), "password": pw, "city": "Pune", "diet": "jain"},
                ),
            )
            statuses = sorted([r1.status_code, r2.status_code])
            assert statuses == [201, 409]
            winner = r1 if r1.status_code == 201 else r2
            body = winner.json()
            assert "password_hash" not in body["user"]
            assert "token" not in body
            user_id = uuid.UUID(body["user"]["id"])
            created.append(user_id)
            assert body["user"]["email"] == email.lower()
            expected_city = "Bengaluru" if r1.status_code == 201 else "Pune"
            assert body["profile"]["city"] == expected_city

            # Verify stored hash is Argon2id (never plaintext) and only 1 user/profile exist.
            async with sf() as session:
                db_user = await session.get(User, user_id)
                assert db_user is not None
                assert db_user.password_hash is not None
                assert db_user.password_hash.startswith("$argon2id$")
                assert db_user.password_hash != pw
                cnt = await session.scalar(
                    select(func.count())
                    .select_from(User)
                    .where(func.lower(User.email) == email.lower())
                )
                assert cnt == 1

            # Case-insensitive duplicate rejected sequentially.
            dup = await client.post(
                "/api/auth/signup", json={"email": email.upper(), "password": pw}
            )
            assert dup.status_code == 409
            assert dup.json()["error"]["code"] == "EMAIL_TAKEN"
        finally:
            await _cleanup(client, sf, created, engine)

    asyncio.run(_run())


@requires_postgres
def test_login_token_lifecycle_expiry_and_revocation() -> None:
    """Login issues hashed opaque tokens; expiry and single-token logout work cleanly."""

    async def _run() -> None:
        client, sf, created, engine = await _make_test_env()
        try:
            tag = uuid.uuid4().hex[:10]
            email = f"login_{tag}@example.com"
            pw = "CorrectHorse!9"

            signup = await client.post(
                "/api/auth/signup", json={"email": email, "password": pw, "city": "Mumbai"}
            )
            assert signup.status_code == 201
            user_id = uuid.UUID(signup.json()["user"]["id"])
            created.append(user_id)

            # Wrong password & unknown account return identical generic 401.
            bad_pw = await client.post(
                "/api/auth/login", json={"email": email, "password": "wrong-password"}
            )
            unknown = await client.post(
                "/api/auth/login",
                json={"email": f"nobody_{tag}@example.com", "password": "wrong-password"},
            )
            assert bad_pw.status_code == 401
            assert unknown.status_code == 401
            assert bad_pw.json()["error"]["message"] == unknown.json()["error"]["message"]

            # Issue two independent tokens for the same user.
            l1 = await client.post("/api/auth/login", json={"email": email, "password": pw})
            l2 = await client.post("/api/auth/login", json={"email": email, "password": pw})
            assert l1.status_code == 200 and l2.status_code == 200
            tok1 = l1.json()["token"]
            tok2 = l2.json()["token"]
            assert tok1 != tok2
            assert tok1.startswith("tg_")

            # Raw token is NOT stored in PostgreSQL; only SHA-256 hash is stored.
            async with sf() as session:
                by_raw = await session.get(ApiToken, tok1)
                assert by_raw is None
                by_hash = await session.get(ApiToken, hash_token(tok1))
                assert by_hash is not None
                assert by_hash.user_id == user_id
                assert by_hash.kind == "session"

            # Malformed and invalid tokens return 401.
            assert (await client.get("/api/profile")).status_code == 401
            assert (
                await client.get("/api/profile", headers={"Authorization": "Bearer tg_invalid"})
            ).status_code == 401
            assert (
                await client.get("/api/profile", headers={"Authorization": "Token abc"})
            ).status_code == 401

            # Both valid tokens work.
            assert (
                await client.get("/api/profile", headers={"Authorization": f"Bearer {tok1}"})
            ).status_code == 200
            assert (
                await client.get("/api/profile", headers={"Authorization": f"Bearer {tok2}"})
            ).status_code == 200

            # Logout revokes ONLY tok1; tok2 stays valid; repeated logout returns 401.
            lo1 = await client.post("/api/auth/logout", headers={"Authorization": f"Bearer {tok1}"})
            assert lo1.status_code == 200
            assert (
                await client.get("/api/profile", headers={"Authorization": f"Bearer {tok1}"})
            ).status_code == 401
            assert (
                await client.post("/api/auth/logout", headers={"Authorization": f"Bearer {tok1}"})
            ).status_code == 401
            assert (
                await client.get("/api/profile", headers={"Authorization": f"Bearer {tok2}"})
            ).status_code == 200

            # Expired token is rejected.
            expired_tok = f"tg_expired_{uuid.uuid4().hex}"
            async with sf() as session:
                session.add(
                    ApiToken(
                        token_hash=hash_token(expired_tok),
                        user_id=user_id,
                        kind="session",
                        expires_at=datetime.now(UTC) - timedelta(seconds=1),
                    )
                )
                await session.commit()
            assert (
                await client.get("/api/profile", headers={"Authorization": f"Bearer {expired_tok}"})
            ).status_code == 401
        finally:
            await _cleanup(client, sf, created, engine)

    asyncio.run(_run())


@requires_postgres
def test_profile_patch_validation_isolation_and_cart_version_bump() -> None:
    """Profile enforces validation, PATCH semantics, user isolation, and cart version bump."""

    async def _run() -> None:
        client, sf, created, engine = await _make_test_env()
        try:
            tag = uuid.uuid4().hex[:10]
            # Create User A and User B.
            sa = await client.post(
                "/api/auth/signup",
                json={
                    "email": f"a_{tag}@example.com",
                    "password": "PasswordA!1",
                    "city": "Bengaluru",
                    "diet": "veg",
                    "allergens": ["peanut"],
                    "default_budget": 500,
                },
            )
            sb = await client.post(
                "/api/auth/signup",
                json={
                    "email": f"b_{tag}@example.com",
                    "password": "PasswordB!1",
                    "city": "Delhi",
                    "diet": "jain",
                    "allergens": ["dairy"],
                },
            )
            uid_a = uuid.UUID(sa.json()["user"]["id"])
            uid_b = uuid.UUID(sb.json()["user"]["id"])
            created.extend([uid_a, uid_b])

            tok_a = (
                await client.post(
                    "/api/auth/login",
                    json={"email": f"a_{tag}@example.com", "password": "PasswordA!1"},
                )
            ).json()["token"]
            tok_b = (
                await client.post(
                    "/api/auth/login",
                    json={"email": f"b_{tag}@example.com", "password": "PasswordB!1"},
                )
            ).json()["token"]
            hdr_a = {"Authorization": f"Bearer {tok_a}"}
            hdr_b = {"Authorization": f"Bearer {tok_b}"}

            # Attach a cart to User A to verify profile edit bumps cart.version.
            async with sf() as session:
                session.add(Cart(id=uuid.uuid4(), user_id=uid_a, version=2))
                await session.commit()

            # Mass-assignment attempt (e.g. user_id) is rejected.
            mass = await client.patch("/api/profile", headers=hdr_a, json={"user_id": str(uid_b)})
            assert mass.status_code == 422

            # Invalid fields rejected (unknown allergens are preserved per D5, not rejected).
            assert (
                await client.patch("/api/profile", headers=hdr_a, json={"diet": "vegan"})
            ).status_code == 422
            assert (
                await client.patch("/api/profile", headers=hdr_a, json={"allergens": ["  "]})
            ).status_code == 422
            assert (
                await client.patch("/api/profile", headers=hdr_a, json={"city": "Kolkata"})
            ).status_code == 422
            assert (
                await client.patch("/api/profile", headers=hdr_a, json={"default_budget": -50})
            ).status_code == 422
            assert (
                await client.patch("/api/profile", headers=hdr_a, json={"default_budget": 0})
            ).status_code == 422
            assert (
                await client.patch("/api/profile", headers=hdr_a, json={"city": None})
            ).status_code == 422

            # Unknown allergens persist cleanly for future fail-closed policy enforcement (D5).
            unknown_patch = await client.patch(
                "/api/profile",
                headers=hdr_a,
                json={"allergens": ["Sesame", "milk", "fish"]},
            )
            assert unknown_patch.status_code == 200
            assert unknown_patch.json()["allergens"] == ["sesame", "dairy", "fish"]

            # PATCH preserves omitted fields and recomputes centroid on city change.
            patched = await client.patch(
                "/api/profile",
                headers=hdr_a,
                json={"city": "pune", "allergens": ["milk", "peanut"]},
            )
            assert patched.status_code == 200
            p = patched.json()
            assert p["user_id"] == str(uid_a)
            assert p["city"] == "Pune"
            assert p["diet"] == "veg"
            assert p["default_budget"] == 500
            assert p["allergens"] == ["dairy", "peanut"]
            assert p["lat"] == pytest.approx(18.51159)

            # Explicit null clears default_budget only.
            cleared = await client.patch(
                "/api/profile", headers=hdr_a, json={"default_budget": None}
            )
            assert cleared.status_code == 200
            assert cleared.json()["default_budget"] is None
            assert cleared.json()["city"] == "Pune"

            # Verify cart version bumped three times (2 -> 5).
            async with sf() as session:
                cart = (
                    await session.execute(select(Cart).where(Cart.user_id == uid_a))
                ).scalar_one()
                assert cart.version == 5

            # Isolation: User B's profile unchanged, and revoking User A does not affect User B.
            prof_b = (await client.get("/api/profile", headers=hdr_b)).json()
            assert prof_b["user_id"] == str(uid_b)
            assert prof_b["city"] == "Delhi"
            assert prof_b["diet"] == "jain"
            await client.post("/api/auth/logout", headers=hdr_a)
            assert (await client.get("/api/profile", headers=hdr_a)).status_code == 401
            assert (await client.get("/api/profile", headers=hdr_b)).status_code == 200
        finally:
            await _cleanup(client, sf, created, engine)

    asyncio.run(_run())


@requires_postgres
def test_eval_token_exact_contract_and_isolation() -> None:
    """POST /api/eval/token preserves exact contract, creates fresh users, and validates inputs."""

    async def _run() -> None:
        client, sf, created, engine = await _make_test_env()
        try:
            payload = {
                "diet": "veg",
                "allergens": ["peanut", "milk"],
                "city": "Bangalore",
                "budget": 500,
            }
            r1 = await client.post("/api/eval/token", json=payload)
            r2 = await client.post("/api/eval/token", json=payload)
            assert r1.status_code == 200 and r2.status_code == 200
            # Exact response shape: {"token": "..."} only.
            assert set(r1.json().keys()) == {"token"}
            assert set(r2.json().keys()) == {"token"}
            t1 = r1.json()["token"]
            t2 = r2.json()["token"]
            assert t1 != t2

            p1 = (
                await client.get("/api/profile", headers={"Authorization": f"Bearer {t1}"})
            ).json()
            p2 = (
                await client.get("/api/profile", headers={"Authorization": f"Bearer {t2}"})
            ).json()
            uid1, uid2 = uuid.UUID(p1["user_id"]), uuid.UUID(p2["user_id"])
            created.extend([uid1, uid2])
            assert uid1 != uid2
            assert p1["city"] == "Bengaluru"
            assert p1["allergens"] == ["peanut", "dairy"]
            assert p1["default_budget"] == 500
            assert p1["address"] == ""

            # Optional budget omitted works.
            r3 = await client.post(
                "/api/eval/token",
                json={"diet": "jain", "allergens": [], "city": "Chennai"},
            )
            assert r3.status_code == 200
            p3 = (
                await client.get(
                    "/api/profile", headers={"Authorization": f"Bearer {r3.json()['token']}"}
                )
            ).json()
            created.append(uuid.UUID(p3["user_id"]))
            assert p3["default_budget"] is None
            assert p3["diet"] == "jain"

            # Eval user cannot log in via password; token hash stored with exact 90-day TTL.
            async with sf() as session:
                u1 = await session.get(User, uid1)
                assert u1 is not None and u1.is_eval is True and u1.email is None
                assert await session.get(ApiToken, t1) is None
                tok_row = await session.get(ApiToken, hash_token(t1))
                assert tok_row is not None
                assert tok_row.kind == "eval"
                assert tok_row.revoked_at is None
                assert (tok_row.expires_at - tok_row.created_at) == timedelta(days=90)

            # Eval token respects revocation and expiry identically to session tokens.
            assert (
                await client.post("/api/auth/logout", headers={"Authorization": f"Bearer {t2}"})
            ).status_code == 200
            assert (
                await client.get("/api/profile", headers={"Authorization": f"Bearer {t2}"})
            ).status_code == 401

            expired_eval_tok = f"tg_eval_exp_{uuid.uuid4().hex}"
            async with sf() as session:
                session.add(
                    ApiToken(
                        token_hash=hash_token(expired_eval_tok),
                        user_id=uid1,
                        kind="eval",
                        expires_at=datetime.now(UTC) - timedelta(seconds=1),
                    )
                )
                await session.commit()
            assert (
                await client.get(
                    "/api/profile", headers={"Authorization": f"Bearer {expired_eval_tok}"}
                )
            ).status_code == 401

            # Unknown allergens are stored (D5) so future policy fails closed.
            r_unknown = await client.post(
                "/api/eval/token",
                json={"diet": "veg", "allergens": ["sesame", "FISH"], "city": "Pune"},
            )
            assert r_unknown.status_code == 200
            assert set(r_unknown.json().keys()) == {"token"}
            p_unknown = (
                await client.get(
                    "/api/profile",
                    headers={"Authorization": f"Bearer {r_unknown.json()['token']}"},
                )
            ).json()
            created.append(uuid.UUID(p_unknown["user_id"]))
            assert p_unknown["allergens"] == ["sesame", "fish"]
            async with sf() as session:
                db_prof = await session.get(Profile, uuid.UUID(p_unknown["user_id"]))
                assert db_prof is not None
                assert db_prof.allergens == ["sesame", "fish"]

            # Invalid payloads rejected with 422.
            for bad in (
                {"diet": "vegan", "allergens": [], "city": "Pune"},
                {"diet": "veg", "allergens": [], "city": "UnknownCity"},
                {"diet": "veg", "allergens": [""], "city": "Pune"},
                {"diet": "veg", "allergens": [], "city": "Pune", "budget": -10},
                {"diet": "veg", "allergens": [], "city": "Pune", "budget": 0},
                {"diet": "veg", "allergens": [], "city": "Pune", "budget": 100.5},
                {"diet": "veg", "allergens": [], "city": "Pune", "budget": True},
            ):
                resp = await client.post("/api/eval/token", json=bad)
                assert resp.status_code == 422, f"Expected 422 for {bad}, got {resp.status_code}"

            # DB constraint check: duplicate token_hash and orphan FK rejected.
            async with sf() as session:
                with pytest.raises(IntegrityError):
                    session.add(
                        ApiToken(
                            token_hash=hash_token(t1),
                            user_id=uid1,
                            kind="eval",
                            expires_at=datetime.now(UTC) + timedelta(days=1),
                        )
                    )
                    await session.flush()
                await session.rollback()

                with pytest.raises(IntegrityError):
                    session.add(
                        Profile(
                            user_id=uuid.uuid4(),
                            diet="veg",
                            allergens=[],
                            city="Pune",
                            lat=18.51,
                            lng=73.87,
                        )
                    )
                    await session.flush()
                await session.rollback()

            # Confirm Phase 1 catalogue untouched.
            async with sf() as session:
                assert (await session.scalar(select(func.count()).select_from(Restaurant))) == 120
                assert (await session.scalar(select(func.count()).select_from(Dish))) == 3000
        finally:
            await _cleanup(client, sf, created, engine)

    asyncio.run(_run())


@requires_postgres
def test_eval_token_rate_limit_returns_429() -> None:
    """Rate limiter blocks requests beyond configured per-IP threshold with 429."""

    async def _run() -> None:
        client, sf, created, engine = await _make_test_env()
        try:
            # Fill the limiter directly to avoid creating 60 real DB rows during the test.
            eval_rate_limiter.reset()
            for _ in range(eval_rate_limiter.max_requests):
                assert eval_rate_limiter.allow("eval_token:127.0.0.1") is True

            resp = await client.post(
                "/api/eval/token",
                json={"diet": "veg", "allergens": [], "city": "Bengaluru"},
            )
            assert resp.status_code == 429
            assert resp.json()["error"]["code"] == "RATE_LIMITED"
            assert "Retry-After" in resp.headers
        finally:
            eval_rate_limiter.reset()
            await _cleanup(client, sf, created, engine)

    asyncio.run(_run())
