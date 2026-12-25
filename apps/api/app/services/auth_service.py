"""Authentication service: signup, login, logout, and eval user/token provisioning."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.passwords import hash_password, verify_password
from app.auth.tokens import AuthContext, IssuedToken, issue_token, revoke_token
from app.db.models import Profile, User
from app.errors import AppError
from app.services.profile_rules import normalize_city, normalize_email


async def signup_user(
    session: AsyncSession,
    *,
    email: str,
    password: str,
    name: str = "",
    diet: str = "nonveg",
    allergens: list[str] | None = None,
    address: str = "",
    city: str = "Bengaluru",
    default_budget: int | None = None,
) -> tuple[User, Profile]:
    """Create a user and profile atomically, relying on DB unique index for concurrency safety."""
    normalized_email = normalize_email(email)
    canonical_city, lat, lng = normalize_city(city)
    password_hash = hash_password(password)
    now = datetime.now(UTC)

    user = User(
        id=uuid.uuid4(),
        email=normalized_email,
        password_hash=password_hash,
        is_eval=False,
        created_at=now,
    )
    profile = Profile(
        user_id=user.id,
        name=name.strip(),
        diet=diet,
        allergens=list(allergens) if allergens else [],
        address=address.strip(),
        city=canonical_city,
        lat=lat,
        lng=lng,
        default_budget=default_budget,
        updated_at=now,
    )

    session.add(user)
    session.add(profile)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise AppError(
            code="EMAIL_TAKEN",
            message="An account with this email already exists.",
            status_code=409,
        ) from exc

    return user, profile


async def login_user(
    session: AsyncSession,
    *,
    email: str,
    password: str,
    ttl_days: int,
) -> tuple[User, IssuedToken]:
    """Verify credentials with Argon2id and issue a fresh opaque bearer token."""
    normalized_email = normalize_email(email)
    stmt = select(User).where(User.email == normalized_email, User.is_eval.is_(False))
    user = (await session.execute(stmt)).scalar_one_or_none()

    # Always run Argon2id verification to avoid leaking account existence via timing.
    password_ok = verify_password(password, user.password_hash if user is not None else None)
    if user is None or not password_ok:
        raise AppError(
            code="UNAUTHENTICATED",
            message="Invalid email or password.",
            status_code=401,
            headers={"WWW-Authenticate": "Bearer"},
        )

    issued = await issue_token(session, user_id=user.id, kind="session", ttl_days=ttl_days)
    await session.commit()
    return user, issued


async def logout_current_token(session: AsyncSession, auth: AuthContext) -> None:
    """Revoke only the bearer token presented in the current authenticated request."""
    await revoke_token(session, user_id=auth.user_id, token_hash=auth.token_hash)
    await session.commit()


async def create_eval_user_with_token(
    session: AsyncSession,
    *,
    diet: str,
    allergens: list[str],
    city: str,
    budget: int | None,
    ttl_days: int,
) -> tuple[User, Profile, IssuedToken]:
    """Create a fresh profiled eval user and issue an opaque bearer token (blueprint C1)."""
    canonical_city, lat, lng = normalize_city(city)
    now = datetime.now(UTC)

    user = User(
        id=uuid.uuid4(),
        email=None,
        password_hash=None,
        is_eval=True,
        created_at=now,
    )
    profile = Profile(
        user_id=user.id,
        name="Eval User",
        diet=diet,
        allergens=list(allergens),
        # No address is provided in the eval contract; never invent a real delivery address.
        address="",
        city=canonical_city,
        lat=lat,
        lng=lng,
        default_budget=budget,
        updated_at=now,
    )

    session.add(user)
    session.add(profile)
    # Flush parent user row before inserting dependent profile/token rows.
    await session.flush()
    issued = await issue_token(session, user_id=user.id, kind="eval", ttl_days=ttl_days, now=now)
    await session.commit()
    return user, profile, issued
