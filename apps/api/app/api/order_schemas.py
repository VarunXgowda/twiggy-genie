"""Pydantic request and response DTOs for Phase 4 checkout preview and orders."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from app.api.commerce_schemas import CartResponse


class OrderPreviewRequest(BaseModel):
    """Payload for POST /api/orders/preview."""

    model_config = ConfigDict(extra="forbid")

    max_total: StrictInt | None = Field(default=None, gt=0)


class OrderPreviewResponse(BaseModel):
    """Frozen checkout preview bound to a single-use confirmation ID."""

    confirmation_id: str
    expires_at: datetime
    cart: CartResponse
    address: dict[str, Any]
    total: int
    eta_minutes: int
    requires_high_value_confirmation: bool
    warnings: list[str] = Field(default_factory=list)


class PlaceOrderRequest(BaseModel):
    """Payload for POST /api/orders."""

    model_config = ConfigDict(extra="forbid")

    confirmation_id: str = Field(min_length=1, max_length=128)
    confirm_high_value: bool = False


class OrderItemResponse(BaseModel):
    """Historical dish line item persisted on an order."""

    dish_id: str
    name: str
    unit_price: int
    quantity: int
    line_total: int


class OrderStatusEventResponse(BaseModel):
    """Single lifecycle state transition."""

    status: str
    at: datetime


class OrderResponse(BaseModel):
    """Full order representation with status history."""

    order_id: str
    restaurant_id: str
    status: str
    items: list[OrderItemResponse]
    total: int
    eta_minutes: int
    address: dict[str, Any]
    placed_at: datetime
    history: list[OrderStatusEventResponse]


class OrderListResponse(BaseModel):
    """Paginated list of the authenticated user's orders."""

    orders: list[OrderResponse]
