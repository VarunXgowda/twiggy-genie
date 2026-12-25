"""Pydantic DTOs for Phase 3 restaurant discovery, dish search, ETA, and cart endpoints.

Security invariant: restaurant `description` is intentionally absent from every schema
so raw untrusted text can never leak to clients or downstream agents.
"""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator

from app.services.profile_rules import normalize_allergens, normalize_diet


class EtaBreakdownResponse(BaseModel):
    """Explainable straight-line ETA breakdown."""

    distance_km: float
    travel_minutes: int
    prep_minutes: int
    eta_minutes: int
    eta_basis: Literal["city_centroid", "profile_coordinates"]


class DishSummaryResponse(BaseModel):
    """Safe dish representation preserving original dataset IDs."""

    dish_id: str
    restaurant_id: str
    name: str
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price: int
    prep_minutes: int
    rating: float
    eta_minutes: int
    eta: EtaBreakdownResponse
    warnings: list[str] = Field(default_factory=list)


class RestaurantSummaryResponse(BaseModel):
    """Restaurant representation without untrusted description text."""

    restaurant_id: str
    name: str
    city: str
    cuisine: str
    rating: float
    opens: str
    closes: str
    is_open: bool
    price_band: int
    eta_minutes: int | None = None
    eta: EtaBreakdownResponse | None = None


class RestaurantDiscoveryItem(BaseModel):
    """Restaurant paired with up to 3 matching safe dishes."""

    restaurant: RestaurantSummaryResponse
    dishes: list[DishSummaryResponse]


class ExcludedCountsResponse(BaseModel):
    """Counts explaining why candidate dishes were excluded."""

    diet: int = 0
    allergen: int = 0
    price: int = 0
    eta: int = 0
    spice: int = 0
    veg_only: int = 0
    query: int = 0


class RestaurantDiscoveryResponse(BaseModel):
    """Response for GET /api/restaurants."""

    city: str
    eta_basis: Literal["city_centroid", "profile_coordinates"]
    results: list[RestaurantDiscoveryItem]
    excluded_counts: ExcludedCountsResponse
    total_matching_restaurants: int


class RestaurantMenuResponse(BaseModel):
    """Response for GET /api/restaurants/{id}/menu."""

    restaurant: RestaurantSummaryResponse
    dishes: list[DishSummaryResponse]
    hidden_unsafe_count: int
    excluded_counts: ExcludedCountsResponse
    total_safe_matching: int


class DishSearchItem(BaseModel):
    """Dish paired with its parent restaurant for cross-restaurant search."""

    dish: DishSummaryResponse
    restaurant: RestaurantSummaryResponse


class DishSearchResponse(BaseModel):
    """Response for GET /api/dishes/search."""

    city: str
    eta_basis: Literal["city_centroid", "profile_coordinates"]
    results: list[DishSearchItem]
    excluded_counts: ExcludedCountsResponse
    total_matches: int


class CartItemWriteRequest(BaseModel):
    """Payload for POST /api/cart/items.

    Uses extra='ignore' per blueprint Section 7.3 so client-supplied `price`,
    `subtotal`, `total`, or `user_id` fields are ignored and never trusted.
    """

    model_config = ConfigDict(extra="ignore")

    dish_id: str = Field(pattern=r"^D\d{4}$")
    quantity: StrictInt = Field(default=1, ge=0, le=20)
    mode: Literal["add", "set"] = "add"
    replace_cart: bool = False
    exclude_allergens: list[str] = Field(default_factory=list)
    diet: str | None = None

    @field_validator("exclude_allergens")
    @classmethod
    def validate_exclude_allergens(cls, value: list[str]) -> list[str]:
        return normalize_allergens(value)

    @field_validator("diet")
    @classmethod
    def validate_diet(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return normalize_diet(value)


class CartItemResponse(BaseModel):
    """Single item in a server-priced cart."""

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
    warnings: list[str] = Field(default_factory=list)


class CartResponse(BaseModel):
    """Full server-computed cart response for GET/POST/DELETE cart routes."""

    cart_id: uuid.UUID | None = None
    version: int = 0
    restaurant: RestaurantSummaryResponse | None = None
    items: list[CartItemResponse] = Field(default_factory=list)
    subtotal: int = 0
    total: int = 0
    eta_minutes: int | None = None
    eta: EtaBreakdownResponse | None = None
    warnings: list[str] = Field(default_factory=list)
