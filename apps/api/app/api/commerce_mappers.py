"""Shared mapping helpers from commerce service dataclasses to API response DTOs."""

from __future__ import annotations

from app.api.commerce_schemas import (
    CartItemResponse,
    CartResponse,
    DishSummaryResponse,
    EtaBreakdownResponse,
    ExcludedCountsResponse,
    RestaurantSummaryResponse,
)
from app.policy.eta import CartEtaEstimate, EtaEstimate
from app.services.cart_service import CartView
from app.services.catalog_service import ExcludedCounts, RestaurantView, SafeDishView


def to_eta_response(eta: EtaEstimate | CartEtaEstimate | None) -> EtaBreakdownResponse | None:
    if eta is None:
        return None
    return EtaBreakdownResponse(
        distance_km=eta.distance_km,
        travel_minutes=eta.travel_minutes,
        prep_minutes=eta.prep_minutes,
        eta_minutes=eta.eta_minutes,
        eta_basis=eta.eta_basis,
    )


def to_restaurant_response(view: RestaurantView) -> RestaurantSummaryResponse:
    return RestaurantSummaryResponse(
        restaurant_id=view.restaurant_id,
        name=view.name,
        city=view.city,
        cuisine=view.cuisine,
        rating=view.rating,
        opens=view.opens,
        closes=view.closes,
        is_open=view.is_open,
        price_band=view.price_band,
        eta_minutes=view.eta.eta_minutes if view.eta is not None else None,
        eta=to_eta_response(view.eta),
    )


def to_dish_response(view: SafeDishView) -> DishSummaryResponse:
    eta_resp = to_eta_response(view.eta)
    assert eta_resp is not None
    return DishSummaryResponse(
        dish_id=view.dish_id,
        restaurant_id=view.restaurant_id,
        name=view.name,
        veg_type=view.veg_type,
        jain_friendly=view.jain_friendly,
        spice_level=view.spice_level,
        allergens=view.allergens,
        price=view.price,
        prep_minutes=view.prep_minutes,
        rating=view.rating,
        eta_minutes=view.eta.eta_minutes,
        eta=eta_resp,
        warnings=view.warnings,
    )


def to_excluded_counts_response(counts: ExcludedCounts) -> ExcludedCountsResponse:
    return ExcludedCountsResponse(
        diet=counts.diet,
        allergen=counts.allergen,
        price=counts.price,
        eta=counts.eta,
        spice=counts.spice,
        veg_only=counts.veg_only,
        query=counts.query,
    )


def to_cart_response(view: CartView) -> CartResponse:
    return CartResponse(
        cart_id=view.cart_id,
        version=view.version,
        restaurant=to_restaurant_response(view.restaurant) if view.restaurant is not None else None,
        items=[
            CartItemResponse(
                dish_id=item.dish_id,
                name=item.name,
                veg_type=item.veg_type,
                jain_friendly=item.jain_friendly,
                spice_level=item.spice_level,
                allergens=item.allergens,
                unit_price=item.unit_price,
                quantity=item.quantity,
                line_total=item.line_total,
                prep_minutes=item.prep_minutes,
                warnings=item.warnings,
            )
            for item in view.items
        ],
        subtotal=view.subtotal,
        total=view.total,
        eta_minutes=view.eta.eta_minutes if view.eta is not None else None,
        eta=to_eta_response(view.eta),
        warnings=view.warnings,
    )
