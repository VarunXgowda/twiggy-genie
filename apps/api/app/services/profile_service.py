"""User profile service enforcing strict user_id ownership and PATCH semantics."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Cart, Confirmation, Profile
from app.errors import AppError
from app.services.profile_rules import normalize_city


async def get_profile(session: AsyncSession, *, user_id: uuid.UUID) -> Profile:
    """Return the authenticated user's profile or raise NOT_FOUND."""
    stmt = select(Profile).where(Profile.user_id == user_id)
    profile = (await session.execute(stmt)).scalar_one_or_none()
    if profile is None:
        raise AppError(
            code="NOT_FOUND",
            message="Profile not found.",
            status_code=404,
        )
    return profile


async def patch_profile(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    fields_set: set[str],
    name: str | None = None,
    diet: str | None = None,
    allergens: list[str] | None = None,
    address: str | None = None,
    city: str | None = None,
    default_budget: int | None = None,
) -> Profile:
    """Update only fields explicitly provided in PATCH; bump cart version if changed."""
    profile = await get_profile(session, user_id=user_id)
    changed = False

    if "name" in fields_set:
        if name is None:
            raise AppError(
                code="VALIDATION_ERROR",
                message="Field 'name' cannot be null.",
                status_code=422,
            )
        profile.name = name.strip()
        changed = True

    if "diet" in fields_set:
        if diet is None:
            raise AppError(
                code="VALIDATION_ERROR",
                message="Field 'diet' cannot be null.",
                status_code=422,
            )
        profile.diet = diet
        changed = True

    if "allergens" in fields_set:
        if allergens is None:
            raise AppError(
                code="VALIDATION_ERROR",
                message="Field 'allergens' cannot be null.",
                status_code=422,
            )
        profile.allergens = list(allergens)
        changed = True

    if "address" in fields_set:
        if address is None:
            raise AppError(
                code="VALIDATION_ERROR",
                message="Field 'address' cannot be null.",
                status_code=422,
            )
        profile.address = address.strip()
        changed = True

    if "city" in fields_set:
        if city is None:
            raise AppError(
                code="VALIDATION_ERROR",
                message="Field 'city' cannot be null.",
                status_code=422,
            )
        canonical_city, lat, lng = normalize_city(city)
        profile.city = canonical_city
        profile.lat = lat
        profile.lng = lng
        changed = True

    if "default_budget" in fields_set:
        # Explicit null clears the budget cap; omitted field leaves it untouched.
        profile.default_budget = default_budget
        changed = True

    if changed:
        profile.updated_at = datetime.now(UTC)
        # Blueprint Sections 6 & 9: profile changes bump cart version and void pending previews.
        await session.execute(
            update(Cart)
            .where(Cart.user_id == user_id)
            .values(version=Cart.version + 1, updated_at=profile.updated_at)
        )
        await session.execute(
            update(Confirmation)
            .where(
                Confirmation.user_id == user_id,
                Confirmation.used_at.is_(None),
                Confirmation.invalidated_at.is_(None),
            )
            .values(invalidated_at=profile.updated_at)
        )
        await session.commit()
        await session.refresh(profile)

    return profile
