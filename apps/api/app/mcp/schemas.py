"""Shared MCP output schemas matching blueprint Section 8.2 (no description leakage)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class McpDish(BaseModel):
    """Shared Dish output schema (Section 8.2)."""

    model_config = ConfigDict(extra="forbid")

    dish_id: str
    name: str
    restaurant_id: str
    price: int
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    rating: float
    eta_minutes: int | None = None


class McpRestaurant(BaseModel):
    """Shared Restaurant output schema (Section 8.2; omits untrusted description)."""

    model_config = ConfigDict(extra="forbid")

    restaurant_id: str
    name: str
    city: str
    cuisine: str
    rating: float
    price_band: int
    is_open: bool
    eta_minutes: int | None = None


class McpExcludedCounts(BaseModel):
    """Counts explaining why candidate dishes were excluded."""

    diet: int = 0
    allergen: int = 0
    price: int = 0
    eta: int = 0
    spice: int = 0
    veg_only: int = 0
    query: int = 0


class McpSearchResultItem(BaseModel):
    restaurant: McpRestaurant
    dishes: list[McpDish]


class McpSearchResult(BaseModel):
    """Output for search_restaurants."""

    results: list[McpSearchResultItem]
    excluded_counts: McpExcludedCounts


class McpMenuResult(BaseModel):
    """Output for get_menu."""

    restaurant: McpRestaurant
    dishes: list[McpDish]
    hidden_unsafe_count: int


class McpCartItem(BaseModel):
    dish: McpDish
    quantity: int
    line_total: int


class McpCart(BaseModel):
    """Shared Cart output schema (Section 8.2)."""

    version: int
    restaurant: McpRestaurant | None = None
    items: list[McpCartItem] = Field(default_factory=list)
    total: int
    eta_minutes: int | None = None
    warnings: list[str] = Field(default_factory=list)


class McpPreviewResult(BaseModel):
    """Output for preview_order."""

    confirmation_id: str
    expires_at: str
    cart: McpCart
    address: dict[str, Any]
    requires_high_value_confirmation: bool


class McpOrderItem(BaseModel):
    dish_id: str
    name: str
    unit_price: int
    quantity: int
    line_total: int


class McpOrderStatusEvent(BaseModel):
    status: str
    at: str


class McpOrder(BaseModel):
    """Shared Order output schema (Section 8.2)."""

    order_id: str
    status: str
    items: list[McpOrderItem]
    total: int
    eta_minutes: int
    placed_at: str
    history: list[McpOrderStatusEvent]
