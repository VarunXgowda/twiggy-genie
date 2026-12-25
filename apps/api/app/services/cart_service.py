"""User-isolated cart service with PostgreSQL row locking and server-side pricing.

Blueprint Sections 6, 7.3, and 11:
- One cart per user (`carts.user_id` unique).
- Writes acquire `SELECT ... FOR UPDATE` on the user's cart row to eliminate lost updates.
- Every addition revalidates open status, diet, canonical/unknown allergens against DB state.
- Rejected mutations roll back and leave items and `cart.version` untouched.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import Cart, CartItem, Confirmation, Dish, Profile, Restaurant
from app.errors import AppError
from app.policy.eta import CartEtaEstimate, compute_cart_eta
from app.policy.rules import build_effective_constraints, evaluate_dish_policy
from app.services.catalog_service import RestaurantView, resolve_user_location, to_restaurant_view
from app.services.profile_service import get_profile

MAX_ITEM_QUANTITY = 20

_POLICY_HTTP_STATUS: dict[str, int] = {
    "RESTAURANT_CLOSED": 409,
    "DIET_BLOCKED": 422,
    "ALLERGEN_BLOCKED": 422,
    "ALLERGEN_UNVERIFIABLE": 422,
}


@dataclass(frozen=True)
class CartItemView:
    dish_id: str
    name: str
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    unit_price: int
    quantity: int
    line_total: int
    prep_minutes: int
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class CartView:
    cart_id: uuid.UUID | None
    version: int
    restaurant: RestaurantView | None
    items: list[CartItemView]
    subtotal: int
    total: int
    eta: CartEtaEstimate | None
    warnings: list[str] = field(default_factory=list)


async def _ensure_and_lock_cart(session: AsyncSession, *, user_id: uuid.UUID) -> Cart:
    """Atomically ensure the user's cart row exists and lock it FOR UPDATE."""
    insert_stmt = (
        pg_insert(Cart)
        .values(
            id=uuid.uuid4(),
            user_id=user_id,
            restaurant_id=None,
            version=0,
            extra_allergens=[],
            diet_override=None,
            max_total=None,
            updated_at=datetime.now(UTC),
        )
        .on_conflict_do_nothing(index_elements=[Cart.user_id])
    )
    await session.execute(insert_stmt)
    locked = (
        await session.execute(select(Cart).where(Cart.user_id == user_id).with_for_update())
    ).scalar_one()
    return locked


async def _build_cart_view(
    session: AsyncSession,
    *,
    profile: Profile,
    cart: Cart | None,
) -> CartView:
    """Compute cart items, integer-rupee subtotal, warnings, and max-prep ETA from DB."""
    if cart is None or cart.restaurant_id is None:
        return CartView(
            cart_id=cart.id if cart is not None else None,
            version=cart.version if cart is not None else 0,
            restaurant=None,
            items=[],
            subtotal=0,
            total=0,
            eta=None,
            warnings=[],
        )

    rest = await session.get(Restaurant, cart.restaurant_id)
    if rest is None:
        return CartView(
            cart_id=cart.id,
            version=cart.version,
            restaurant=None,
            items=[],
            subtotal=0,
            total=0,
            eta=None,
            warnings=[],
        )

    rows = (
        await session.execute(
            select(CartItem, Dish)
            .join(Dish, Dish.id == CartItem.dish_id)
            .where(CartItem.cart_id == cart.id)
            .order_by(CartItem.dish_id.asc())
        )
    ).all()

    if not rows:
        return CartView(
            cart_id=cart.id,
            version=cart.version,
            restaurant=None,
            items=[],
            subtotal=0,
            total=0,
            eta=None,
            warnings=[],
        )

    constraints = build_effective_constraints(
        profile_diet=profile.diet,
        profile_allergens=profile.allergens,
        extra_allergens=cart.extra_allergens,
        diet_override=cart.diet_override,
    )

    items: list[CartItemView] = []
    warnings: list[str] = []
    seen_warnings: set[str] = set()
    prep_list: list[int] = []
    subtotal = 0

    for ci, dish in rows:
        decision = evaluate_dish_policy(
            dish_id=dish.id,
            veg_type=dish.veg_type,
            jain_friendly=dish.jain_friendly,
            allergens=dish.allergens,
            restaurant_is_open=rest.is_open,
            constraints=constraints,
            check_open=True,
        )
        item_warnings = list(decision.warnings)
        if not decision.allowed and decision.message:
            item_warnings.append(decision.message)

        for msg in item_warnings:
            if msg not in seen_warnings:
                seen_warnings.add(msg)
                warnings.append(msg)

        line_total = dish.price * ci.quantity
        subtotal += line_total
        prep_list.append(dish.prep_minutes)
        items.append(
            CartItemView(
                dish_id=dish.id,
                name=dish.name,
                veg_type=dish.veg_type,  # type: ignore[arg-type]
                jain_friendly=dish.jain_friendly,
                spice_level=dish.spice_level,
                allergens=list(dish.allergens),
                unit_price=dish.price,
                quantity=ci.quantity,
                line_total=line_total,
                prep_minutes=dish.prep_minutes,
                warnings=item_warnings,
            )
        )

    _city, user_lat, user_lng, eta_basis = resolve_user_location(profile)
    eta = compute_cart_eta(
        user_lat=user_lat,
        user_lng=user_lng,
        restaurant_lat=rest.lat,
        restaurant_lng=rest.lng,
        item_prep_minutes=prep_list,
        eta_basis=eta_basis,
        speed_kmh=get_settings().travel_speed_kmh,
    )
    return CartView(
        cart_id=cart.id,
        version=cart.version,
        restaurant=to_restaurant_view(rest),
        items=items,
        subtotal=subtotal,
        total=subtotal,
        eta=eta,
        warnings=warnings,
    )


async def get_cart(session: AsyncSession, *, user_id: uuid.UUID) -> CartView:
    """Return the authenticated user's cart (empty view if no cart exists yet)."""
    profile = await get_profile(session, user_id=user_id)
    cart = (await session.execute(select(Cart).where(Cart.user_id == user_id))).scalar_one_or_none()
    return await _build_cart_view(session, profile=profile, cart=cart)


async def change_cart_item(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    dish_id: str,
    quantity: int,
    mode: Literal["add", "set"] = "add",
    replace_cart: bool = False,
    exclude_allergens: list[str] | None = None,
    diet_override: str | None = None,
) -> CartView:
    """Mutate the user's cart safely inside a locked transaction with policy revalidation."""
    profile = await get_profile(session, user_id=user_id)
    cart = await _ensure_and_lock_cart(session, user_id=user_id)

    # Quantity 0 removes the dish from the cart (no-op if absent).
    if quantity == 0:
        existing = await session.get(CartItem, (cart.id, dish_id))
        if existing is not None:
            await session.delete(existing)
            await session.flush()
            remaining = list(
                (await session.execute(select(CartItem).where(CartItem.cart_id == cart.id)))
                .scalars()
                .all()
            )
            if not remaining:
                cart.restaurant_id = None
                cart.extra_allergens = []
                cart.diet_override = None
                cart.max_total = None
            cart.version += 1
            cart.updated_at = datetime.now(UTC)
            await session.execute(
                update(Confirmation)
                .where(
                    Confirmation.user_id == user_id,
                    Confirmation.used_at.is_(None),
                    Confirmation.invalidated_at.is_(None),
                )
                .values(invalidated_at=cart.updated_at)
            )
            await session.commit()
        return await _build_cart_view(session, profile=profile, cart=cart)

    dish_row = (
        await session.execute(
            select(Dish, Restaurant)
            .join(Restaurant, Restaurant.id == Dish.restaurant_id)
            .where(Dish.id == dish_id)
        )
    ).one_or_none()
    if dish_row is None:
        raise AppError(
            code="NOT_FOUND",
            message=f"Dish {dish_id} not found.",
            status_code=404,
        )
    dish, restaurant = dish_row

    # Tighten-only: never discard profile or existing cart restrictions.
    merged_extra_allergens = sorted(set(cart.extra_allergens) | set(exclude_allergens or ()))
    effective_override = diet_override if diet_override is not None else cart.diet_override
    constraints = build_effective_constraints(
        profile_diet=profile.diet,
        profile_allergens=profile.allergens,
        extra_allergens=merged_extra_allergens,
        diet_override=effective_override,
    )

    # Policy MUST pass before replacing cart or modifying any item.
    decision = evaluate_dish_policy(
        dish_id=dish.id,
        veg_type=dish.veg_type,
        jain_friendly=dish.jain_friendly,
        allergens=dish.allergens,
        restaurant_is_open=restaurant.is_open,
        constraints=constraints,
        check_open=True,
    )
    if not decision.allowed:
        code = decision.code or "DIET_BLOCKED"
        raise AppError(
            code=code,
            message=decision.message or f"Dish {dish.id} is not eligible.",
            status_code=_POLICY_HTTP_STATUS.get(code, 422),
            details=decision.details,
        )

    existing_items = list(
        (await session.execute(select(CartItem).where(CartItem.cart_id == cart.id))).scalars().all()
    )
    has_other_restaurant = (
        bool(existing_items)
        and cart.restaurant_id is not None
        and cart.restaurant_id != dish.restaurant_id
    )
    if has_other_restaurant and not replace_cart:
        raise AppError(
            code="CART_RESTAURANT_CONFLICT",
            message=(
                f"Your cart already contains items from {cart.restaurant_id}. "
                "Set replace_cart=true to switch restaurants."
            ),
            status_code=409,
            details={
                "current_restaurant_id": cart.restaurant_id,
                "requested_restaurant_id": dish.restaurant_id,
            },
        )

    # If tightening allergens or diet on the same restaurant, revalidate existing items too.
    if not has_other_restaurant and (exclude_allergens or diet_override is not None):
        for ci in existing_items:
            if ci.dish_id == dish.id:
                continue
            other_dish = await session.get(Dish, ci.dish_id)
            if other_dish is not None:
                check = evaluate_dish_policy(
                    dish_id=other_dish.id,
                    veg_type=other_dish.veg_type,
                    jain_friendly=other_dish.jain_friendly,
                    allergens=other_dish.allergens,
                    restaurant_is_open=restaurant.is_open,
                    constraints=constraints,
                    check_open=True,
                )
                if not check.allowed:
                    code = check.code or "DIET_BLOCKED"
                    raise AppError(
                        code=code,
                        message=check.message or f"Existing cart item {other_dish.id} conflicts.",
                        status_code=_POLICY_HTTP_STATUS.get(code, 422),
                        details=check.details,
                    )

    if has_other_restaurant and replace_cart:
        await session.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
        await session.flush()
        target_item: CartItem | None = None
    else:
        target_item = next((ci for ci in existing_items if ci.dish_id == dish.id), None)

    new_quantity = (
        quantity if (mode == "set" or target_item is None) else target_item.quantity + quantity
    )
    if new_quantity > MAX_ITEM_QUANTITY:
        raise AppError(
            code="VALIDATION_ERROR",
            message=f"Item quantity cannot exceed {MAX_ITEM_QUANTITY}.",
            status_code=422,
            details={"dish_id": dish.id, "requested_quantity": new_quantity},
        )

    if target_item is None:
        session.add(CartItem(cart_id=cart.id, dish_id=dish.id, quantity=new_quantity))
    else:
        target_item.quantity = new_quantity

    cart.restaurant_id = dish.restaurant_id
    cart.extra_allergens = merged_extra_allergens
    # Record tightened diet override cleanly (keep the narrower of existing vs requested).
    if diet_override is not None:
        if cart.diet_override == "jain" or diet_override == "jain":
            cart.diet_override = "jain"
        elif (
            len(constraints.allowed_veg_types) == 1
            and "veg" in constraints.allowed_veg_types
            and profile.diet != "veg"
        ):
            cart.diet_override = "veg"
        elif (
            constraints.allowed_veg_types == frozenset({"veg", "egg"}) and profile.diet == "nonveg"
        ):
            cart.diet_override = "eggetarian"

    cart.version += 1
    cart.updated_at = datetime.now(UTC)
    await session.execute(
        update(Confirmation)
        .where(
            Confirmation.user_id == user_id,
            Confirmation.used_at.is_(None),
            Confirmation.invalidated_at.is_(None),
        )
        .values(invalidated_at=cart.updated_at)
    )
    await session.commit()
    return await _build_cart_view(session, profile=profile, cart=cart)


async def clear_cart(session: AsyncSession, *, user_id: uuid.UUID) -> CartView:
    """Clear all items and session restrictions from the authenticated user's cart."""
    profile = await get_profile(session, user_id=user_id)
    cart = (
        await session.execute(select(Cart).where(Cart.user_id == user_id).with_for_update())
    ).scalar_one_or_none()
    if cart is None:
        return await _build_cart_view(session, profile=profile, cart=None)

    await session.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
    cart.restaurant_id = None
    cart.extra_allergens = []
    cart.diet_override = None
    cart.max_total = None
    cart.version += 1
    cart.updated_at = datetime.now(UTC)
    await session.execute(
        update(Confirmation)
        .where(
            Confirmation.user_id == user_id,
            Confirmation.used_at.is_(None),
            Confirmation.invalidated_at.is_(None),
        )
        .values(invalidated_at=cart.updated_at)
    )
    await session.commit()
    return await _build_cart_view(session, profile=profile, cart=cart)
