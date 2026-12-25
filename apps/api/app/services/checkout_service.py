"""Checkout preview and atomic confirmation-bound order placement (blueprint Section 9).

Guarantees:
- Confirmation IDs carry 192 bits of CSPRNG entropy (`cnf_` + 24 random bytes).
- Preview durably invalidates prior unused confirmations for the same user.
- Placement locks `confirmations` then `carts` in consistent order to prevent deadlocks.
- Price changes and closed restaurants durably commit confirmation invalidation before failing.
- High-value orders (strictly above Rs 2,000) reject without consuming the confirmation.
"""

from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import (
    Cart,
    CartItem,
    Confirmation,
    Dish,
    Order,
    OrderItem,
    OrderStatusEvent,
    Profile,
    Restaurant,
)
from app.errors import AppError
from app.policy.eta import CartEtaEstimate, compute_cart_eta
from app.policy.rules import build_effective_constraints, evaluate_dish_policy
from app.services.cart_service import CartItemView, CartView
from app.services.catalog_service import resolve_user_location, to_restaurant_view
from app.services.order_service import OrderView, build_order_view
from app.services.profile_service import get_profile

HIGH_VALUE_THRESHOLD = 2000

_POLICY_HTTP_STATUS: dict[str, int] = {
    "RESTAURANT_CLOSED": 409,
    "DIET_BLOCKED": 422,
    "ALLERGEN_BLOCKED": 422,
    "ALLERGEN_UNVERIFIABLE": 422,
}


@dataclass(frozen=True)
class PreviewResult:
    confirmation_id: str
    expires_at: datetime
    cart: CartView
    address_snapshot: dict[str, Any]
    requires_high_value_confirmation: bool
    warnings: list[str] = field(default_factory=list)


def generate_confirmation_id() -> str:
    """Generate `cnf_` + 192 cryptographically secure random bits (24 bytes)."""
    return f"cnf_{secrets.token_urlsafe(24)}"


def generate_order_id() -> str:
    """Generate an opaque unpredictable order identifier."""
    return f"ord_{secrets.token_urlsafe(16)}"


def _build_address_snapshot(profile: Profile) -> dict[str, Any]:
    _city, lat, lng, basis = resolve_user_location(profile)
    return {
        "address": profile.address,
        "city": profile.city,
        "lat": lat,
        "lng": lng,
        "eta_basis": basis,
    }


async def preview_order(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    max_total: int | None = None,
    now: datetime | None = None,
) -> PreviewResult:
    """Validate the current cart, freeze a snapshot, and issue a 10-minute confirmation ID."""
    cfg = get_settings()
    current_time = now if now is not None else datetime.now(UTC)
    profile = await get_profile(session, user_id=user_id)

    cart = (
        await session.execute(select(Cart).where(Cart.user_id == user_id).with_for_update())
    ).scalar_one_or_none()
    if cart is None or cart.restaurant_id is None:
        raise AppError(
            code="CART_EMPTY",
            message="Your cart is empty.",
            status_code=422,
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
        raise AppError(
            code="CART_EMPTY",
            message="Your cart is empty.",
            status_code=422,
        )

    rest = await session.get(Restaurant, cart.restaurant_id)
    if rest is None or not rest.is_open:
        raise AppError(
            code="RESTAURANT_CLOSED",
            message="The restaurant for your cart is currently closed.",
            status_code=409,
            details={"restaurant_id": cart.restaurant_id},
        )

    constraints = build_effective_constraints(
        profile_diet=profile.diet,
        profile_allergens=profile.allergens,
        extra_allergens=cart.extra_allergens,
        diet_override=cart.diet_override,
    )

    items: list[CartItemView] = []
    snapshot_items: list[dict[str, Any]] = []
    warnings: list[str] = []
    seen_warnings: set[str] = set()
    prep_list: list[int] = []
    total = 0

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
        if not decision.allowed:
            code = decision.code or "DIET_BLOCKED"
            raise AppError(
                code=code,
                message=decision.message or f"Dish {dish.id} is no longer eligible.",
                status_code=_POLICY_HTTP_STATUS.get(code, 422),
                details=decision.details,
            )

        for msg in decision.warnings:
            if msg not in seen_warnings:
                seen_warnings.add(msg)
                warnings.append(msg)

        line_total = dish.price * ci.quantity
        total += line_total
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
                warnings=list(decision.warnings),
            )
        )
        snapshot_items.append(
            {
                "dish_id": dish.id,
                "name": dish.name,
                "unit_price": dish.price,
                "quantity": ci.quantity,
            }
        )

    effective_budget = max_total if max_total is not None else profile.default_budget
    if effective_budget is not None and total > effective_budget:
        raise AppError(
            code="BUDGET_EXCEEDED",
            message=(f"Order total Rs {total} exceeds budget cap Rs {effective_budget}."),
            status_code=422,
            details={"total": total, "budget": effective_budget},
        )

    _city, user_lat, user_lng, eta_basis = resolve_user_location(profile)
    eta: CartEtaEstimate = compute_cart_eta(
        user_lat=user_lat,
        user_lng=user_lng,
        restaurant_lat=rest.lat,
        restaurant_lng=rest.lng,
        item_prep_minutes=prep_list,
        eta_basis=eta_basis,
        speed_kmh=cfg.travel_speed_kmh,
    )
    address_snapshot = _build_address_snapshot(profile)
    high_value = total > HIGH_VALUE_THRESHOLD
    expires_at = current_time + timedelta(seconds=cfg.confirmation_ttl_seconds)
    confirmation_id = generate_confirmation_id()

    # Durably invalidate any previous unused confirmations for this user.
    await session.execute(
        update(Confirmation)
        .where(
            Confirmation.user_id == user_id,
            Confirmation.used_at.is_(None),
            Confirmation.invalidated_at.is_(None),
        )
        .values(invalidated_at=current_time)
    )

    session.add(
        Confirmation(
            id=confirmation_id,
            user_id=user_id,
            cart_id=cart.id,
            cart_version=cart.version,
            snapshot={
                "restaurant_id": rest.id,
                "items": snapshot_items,
                "total": total,
                "eta_minutes": eta.eta_minutes,
                "address": address_snapshot,
                "max_total": max_total,
                "effective_budget": effective_budget,
            },
            total=total,
            high_value=high_value,
            expires_at=expires_at,
            created_at=current_time,
        )
    )
    await session.commit()

    cart_view = CartView(
        cart_id=cart.id,
        version=cart.version,
        restaurant=to_restaurant_view(rest),
        items=items,
        subtotal=total,
        total=total,
        eta=eta,
        warnings=warnings,
    )
    return PreviewResult(
        confirmation_id=confirmation_id,
        expires_at=expires_at,
        cart=cart_view,
        address_snapshot=address_snapshot,
        requires_high_value_confirmation=high_value,
        warnings=warnings,
    )


async def place_order(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    confirmation_id: str,
    confirm_high_value: bool = False,
    now: datetime | None = None,
) -> OrderView:
    """Atomically validate a confirmation and place exactly one order (Section 9)."""
    cfg = get_settings()
    current_time = now if now is not None else datetime.now(UTC)

    # Step 1: lock confirmation row by (id, user_id). Missing/foreign -> CONFIRMATION_INVALID.
    conf = (
        await session.execute(
            select(Confirmation)
            .where(Confirmation.id == confirmation_id, Confirmation.user_id == user_id)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if conf is None:
        raise AppError(
            code="CONFIRMATION_INVALID",
            message="Confirmation ID is invalid or does not belong to you.",
            status_code=404,
        )

    # Step 2: reject used, invalidated, or expired confirmations.
    if conf.used_at is not None:
        existing_order_id = await session.scalar(
            select(Order.id).where(Order.confirmation_id == conf.id)
        )
        raise AppError(
            code="CONFIRMATION_USED",
            message="This confirmation has already been used to place an order.",
            status_code=409,
            details={"order_id": existing_order_id} if existing_order_id else {},
        )
    if conf.invalidated_at is not None:
        raise AppError(
            code="CONFIRMATION_INVALID",
            message="This confirmation is no longer valid. Please preview your order again.",
            status_code=409,
            details={"reason": "invalidated"},
        )
    if conf.expires_at <= current_time:
        raise AppError(
            code="CONFIRMATION_EXPIRED",
            message="This confirmation has expired. Please preview your order again.",
            status_code=409,
            details={"expires_at": conf.expires_at.isoformat()},
        )

    # Step 3: lock cart row (consistent lock order: confirmation -> cart).
    cart = (
        await session.execute(select(Cart).where(Cart.user_id == user_id).with_for_update())
    ).scalar_one_or_none()
    if cart is None or cart.version != conf.cart_version or cart.restaurant_id is None:
        raise AppError(
            code="CART_CHANGED",
            message="Your cart changed after preview. Please preview your order again.",
            status_code=409,
        )

    # Step 4: verify restaurant is still open; commit invalidation if closed.
    rest = await session.get(Restaurant, cart.restaurant_id)
    if rest is None or not rest.is_open:
        conf.invalidated_at = current_time
        await session.commit()
        raise AppError(
            code="RESTAURANT_CLOSED",
            message="The restaurant is now closed. Please preview another order.",
            status_code=409,
            details={"restaurant_id": cart.restaurant_id},
        )

    # Step 5: re-run diet and allergen policy against current profile and DB dishes.
    profile = await get_profile(session, user_id=user_id)
    rows = (
        await session.execute(
            select(CartItem, Dish)
            .join(Dish, Dish.id == CartItem.dish_id)
            .where(CartItem.cart_id == cart.id)
            .order_by(CartItem.dish_id.asc())
        )
    ).all()
    if not rows:
        raise AppError(code="CART_CHANGED", message="Your cart is now empty.", status_code=409)

    constraints = build_effective_constraints(
        profile_diet=profile.diet,
        profile_allergens=profile.allergens,
        extra_allergens=cart.extra_allergens,
        diet_override=cart.diet_override,
    )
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
        if not decision.allowed:
            code = decision.code or "DIET_BLOCKED"
            raise AppError(
                code=code,
                message=decision.message or f"Dish {ci.dish_id} is no longer eligible.",
                status_code=_POLICY_HTTP_STATUS.get(code, 422),
                details=decision.details,
            )

    # Step 6: compare current DB prices & items against preview snapshot; commit invalidation.
    snap_items_raw: list[dict[str, Any]] = list(conf.snapshot.get("items", []))
    snap_by_dish = {str(item["dish_id"]): item for item in snap_items_raw}
    current_dish_ids = {dish.id for _ci, dish in rows}
    if current_dish_ids != set(snap_by_dish.keys()):
        conf.invalidated_at = current_time
        await session.commit()
        raise AppError(
            code="CART_CHANGED",
            message="Cart items changed after preview. Please preview again.",
            status_code=409,
        )

    recomputed_total = 0
    prep_list: list[int] = []
    for ci, dish in rows:
        snap_item = snap_by_dish[dish.id]
        if int(snap_item["unit_price"]) != dish.price:
            conf.invalidated_at = current_time
            await session.commit()
            raise AppError(
                code="PRICE_CHANGED",
                message=(
                    f"Price for {dish.id} changed from Rs {snap_item['unit_price']} "
                    f"to Rs {dish.price}. Please preview again."
                ),
                status_code=409,
                details={
                    "dish_id": dish.id,
                    "old_price": int(snap_item["unit_price"]),
                    "new_price": dish.price,
                },
            )
        if int(snap_item["quantity"]) != ci.quantity:
            conf.invalidated_at = current_time
            await session.commit()
            raise AppError(
                code="CART_CHANGED",
                message="Cart quantities changed after preview. Please preview again.",
                status_code=409,
            )
        recomputed_total += dish.price * ci.quantity
        prep_list.append(dish.prep_minutes)

    # Step 7: recheck effective budget cap.
    snap_max_total: int | None = conf.snapshot.get("max_total")
    effective_budget = snap_max_total if snap_max_total is not None else profile.default_budget
    if effective_budget is not None and recomputed_total > effective_budget:
        raise AppError(
            code="BUDGET_EXCEEDED",
            message=(
                f"Order total Rs {recomputed_total} exceeds budget cap Rs {effective_budget}."
            ),
            status_code=422,
            details={"total": recomputed_total, "budget": effective_budget},
        )

    # Step 8: enforce high-value confirmation WITHOUT consuming confirmation ID.
    if (recomputed_total > HIGH_VALUE_THRESHOLD or conf.high_value) and not confirm_high_value:
        raise AppError(
            code="HIGH_VALUE_CONFIRMATION_REQUIRED",
            message=(
                f"Orders above Rs {HIGH_VALUE_THRESHOLD} require confirm_high_value=true "
                f"(order total is Rs {recomputed_total})."
            ),
            status_code=409,
            details={
                "confirmation_id": conf.id,
                "total": recomputed_total,
                "threshold": HIGH_VALUE_THRESHOLD,
            },
        )

    # Step 9: create order, items, initial status event, consume confirmation, clear cart.
    _city, user_lat, user_lng, eta_basis = resolve_user_location(profile)
    eta = compute_cart_eta(
        user_lat=user_lat,
        user_lng=user_lng,
        restaurant_lat=rest.lat,
        restaurant_lng=rest.lng,
        item_prep_minutes=prep_list,
        eta_basis=eta_basis,
        speed_kmh=cfg.travel_speed_kmh,
    )
    address_snapshot = dict(conf.snapshot.get("address") or _build_address_snapshot(profile))
    order_id = generate_order_id()

    order = Order(
        id=order_id,
        user_id=user_id,
        restaurant_id=rest.id,
        confirmation_id=conf.id,
        status="PLACED",
        total=recomputed_total,
        eta_minutes=eta.eta_minutes,
        address_snapshot=address_snapshot,
        placed_at=current_time,
        next_transition_at=current_time + timedelta(seconds=cfg.sim_step_seconds),
    )
    session.add(order)
    await session.flush()

    for ci, dish in rows:
        session.add(
            OrderItem(
                order_id=order_id,
                dish_id=dish.id,
                name=dish.name,
                unit_price=dish.price,
                quantity=ci.quantity,
            )
        )
    session.add(OrderStatusEvent(order_id=order_id, status="PLACED", at=current_time))

    conf.used_at = current_time
    await session.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
    cart.restaurant_id = None
    cart.extra_allergens = []
    cart.diet_override = None
    cart.max_total = None
    cart.version += 1
    cart.updated_at = current_time

    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        existing_id = await session.scalar(select(Order.id).where(Order.confirmation_id == conf.id))
        raise AppError(
            code="CONFIRMATION_USED",
            message="This confirmation has already been used to place an order.",
            status_code=409,
            details={"order_id": existing_id} if existing_id else {},
        ) from exc

    return await build_order_view(session, order)
