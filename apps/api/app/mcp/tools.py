"""Registration of exactly the eight blueprint MCP tools (Section 8.3 & 8.4).

Every tool delegates directly to existing Phase 1-4 backend services using the
authenticated user_id resolved from the verified bearer token. No tool accepts user_id.
"""

from __future__ import annotations

import logging
import re
from typing import Annotated, Literal

from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, ToolAnnotations
from pydantic import Field
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.errors import AppError
from app.mcp.errors import error_result, ok_result, unexpected_error_result
from app.mcp.schemas import (
    McpCart,
    McpCartItem,
    McpDish,
    McpExcludedCounts,
    McpMenuResult,
    McpOrder,
    McpOrderItem,
    McpOrderStatusEvent,
    McpPreviewResult,
    McpRestaurant,
    McpSearchResult,
    McpSearchResultItem,
)
from app.mcp.verifier import require_authenticated_user_id
from app.services.cart_service import CartView, change_cart_item, get_cart
from app.services.catalog_service import (
    RestaurantView,
    SafeDishView,
    get_restaurant_menu,
    search_restaurants,
)
from app.services.checkout_service import place_order, preview_order
from app.services.order_service import OrderView, cancel_order, get_order
from app.services.profile_rules import normalize_allergens, normalize_diet

logger = logging.getLogger("twiggy.mcp.tools")

_RESTAURANT_ID_RE = re.compile(r"^R\d{3}$")
_DISH_ID_RE = re.compile(r"^D\d{4}$")

_READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)
_WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False)
_DESTRUCTIVE = ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False)


def _to_mcp_restaurant(view: RestaurantView) -> McpRestaurant:
    return McpRestaurant(
        restaurant_id=view.restaurant_id,
        name=view.name,
        city=view.city,
        cuisine=view.cuisine,
        rating=view.rating,
        price_band=view.price_band,
        is_open=view.is_open,
        eta_minutes=view.eta.eta_minutes if view.eta is not None else None,
    )


def _to_mcp_dish(view: SafeDishView) -> McpDish:
    return McpDish(
        dish_id=view.dish_id,
        name=view.name,
        restaurant_id=view.restaurant_id,
        price=view.price,
        veg_type=view.veg_type,
        jain_friendly=view.jain_friendly,
        spice_level=view.spice_level,
        allergens=view.allergens,
        rating=view.rating,
        eta_minutes=view.eta.eta_minutes,
    )


def _to_mcp_cart(view: CartView) -> McpCart:
    return McpCart(
        version=view.version,
        restaurant=_to_mcp_restaurant(view.restaurant) if view.restaurant is not None else None,
        items=[
            McpCartItem(
                dish=McpDish(
                    dish_id=item.dish_id,
                    name=item.name,
                    restaurant_id=view.restaurant.restaurant_id if view.restaurant else "",
                    price=item.unit_price,
                    veg_type=item.veg_type,
                    jain_friendly=item.jain_friendly,
                    spice_level=item.spice_level,
                    allergens=item.allergens,
                    rating=0.0,
                    eta_minutes=view.eta.eta_minutes if view.eta is not None else None,
                ),
                quantity=item.quantity,
                line_total=item.line_total,
            )
            for item in view.items
        ],
        total=view.total,
        eta_minutes=view.eta.eta_minutes if view.eta is not None else None,
        warnings=view.warnings,
    )


def _to_mcp_order(view: OrderView) -> McpOrder:
    return McpOrder(
        order_id=view.order_id,
        status=view.status,
        items=[
            McpOrderItem(
                dish_id=item.dish_id,
                name=item.name,
                unit_price=item.unit_price,
                quantity=item.quantity,
                line_total=item.line_total,
            )
            for item in view.items
        ],
        total=view.total,
        eta_minutes=view.eta_minutes,
        placed_at=view.placed_at.isoformat(),
        history=[
            McpOrderStatusEvent(status=ev.status, at=ev.at.isoformat()) for ev in view.history
        ],
    )


def register_tools(
    server: MCPServer,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """Register strictly the 8 required Twiggy Genie MCP tools."""

    @server.tool(
        name="search_restaurants",
        description=(
            "Search safe restaurants and up to 3 matching dishes per restaurant in the user's "
            "city. Profile diet and allergen rules always apply first; exclude_allergens can "
            "only tighten restrictions. Closed restaurants are excluded by default. Make one "
            "search with all structured constraints and avoid unnecessary descriptive query text."
        ),
        annotations=_READ_ONLY,
        structured_output=False,
    )
    async def search_restaurants_tool(
        query: Annotated[
            str | None,
            Field(
                max_length=80,
                description=(
                    "Optional specific dish, ingredient, or restaurant name. Omit for profile "
                    "diet/allergens or generic phrases like 'light Jain lunch'."
                ),
            ),
        ] = None,
        cuisine: Annotated[str | None, Field(max_length=80)] = None,
        veg_only: bool = False,
        max_price: Annotated[int | None, Field(gt=0)] = None,
        min_rating: Annotated[float | None, Field(ge=0.0, le=5.0)] = None,
        max_eta_minutes: Annotated[int | None, Field(gt=0)] = None,
        min_spice: Annotated[
            int | None,
            Field(
                ge=0,
                le=5,
                description=(
                    "Minimum spice level (0-5): medium=2, spicy=3, very spicy=5. Omit for mild."
                ),
            ),
        ] = None,
        exclude_allergens: list[str] | None = None,
        include_closed: bool = False,
        limit: Annotated[int, Field(ge=1, le=20)] = 20,
    ) -> CallToolResult:
        try:
            user_id = require_authenticated_user_id()
            async with session_factory() as session:
                res = await search_restaurants(
                    session,
                    user_id=user_id,
                    query=query,
                    cuisine=cuisine,
                    veg_only=veg_only,
                    max_price=max_price,
                    min_rating=min_rating,
                    max_eta_minutes=max_eta_minutes,
                    min_spice=min_spice,
                    extra_allergens=exclude_allergens,
                    include_closed=include_closed,
                    limit=limit,
                )
            payload = McpSearchResult(
                results=[
                    McpSearchResultItem(
                        restaurant=_to_mcp_restaurant(match.restaurant),
                        dishes=[_to_mcp_dish(d) for d in match.dishes],
                    )
                    for match in res.results
                ],
                excluded_counts=McpExcludedCounts(
                    diet=res.excluded_counts.diet,
                    allergen=res.excluded_counts.allergen,
                    price=res.excluded_counts.price,
                    eta=res.excluded_counts.eta,
                    spice=res.excluded_counts.spice,
                    veg_only=res.excluded_counts.veg_only,
                    query=res.excluded_counts.query,
                ),
            ).model_dump()
            return ok_result(payload, f"Found {len(res.results)} matching restaurant(s).")
        except AppError as err:
            return error_result(err)
        except Exception:
            logger.exception("search_restaurants failed")
            return unexpected_error_result()

    @server.tool(
        name="get_menu",
        description=(
            "Retrieve one restaurant's safe menu dishes (never includes descriptions or unsafe "
            "dishes) and hidden_unsafe_count."
        ),
        annotations=_READ_ONLY,
        structured_output=False,
    )
    async def get_menu_tool(
        restaurant_id: Annotated[str, Field(pattern=r"^R\d{3}$")],
        max_price: Annotated[int | None, Field(gt=0)] = None,
        min_spice: Annotated[int | None, Field(ge=0, le=5)] = None,
        query: Annotated[str | None, Field(max_length=80)] = None,
        limit: Annotated[int, Field(ge=1, le=100)] = 50,
        offset: Annotated[int, Field(ge=0)] = 0,
    ) -> CallToolResult:
        try:
            if not _RESTAURANT_ID_RE.match(restaurant_id):
                raise AppError(
                    code="VALIDATION_ERROR",
                    message=(
                        f"Invalid restaurant_id format: {restaurant_id!r}. "
                        "Expected ^R\\d{{3}}$."
                    ),
                    status_code=422,
                )
            user_id = require_authenticated_user_id()
            async with session_factory() as session:
                res = await get_restaurant_menu(
                    session,
                    user_id=user_id,
                    restaurant_id=restaurant_id,
                    max_price=max_price,
                    min_spice=min_spice,
                    query=query,
                    limit=limit,
                    offset=offset,
                )
            payload = McpMenuResult(
                restaurant=_to_mcp_restaurant(res.restaurant),
                dishes=[_to_mcp_dish(d) for d in res.dishes],
                hidden_unsafe_count=res.hidden_unsafe_count,
            ).model_dump()
            return ok_result(
                payload,
                f"{res.restaurant.name}: {len(res.dishes)} safe dish(es) "
                f"({res.hidden_unsafe_count} unsafe hidden).",
            )
        except AppError as err:
            return error_result(err)
        except Exception:
            logger.exception("get_menu failed")
            return unexpected_error_result()

    @server.tool(
        name="add_to_cart",
        description=(
            "Add, increment, set, or remove (quantity=0) a dish in the authenticated user's cart. "
            "Profile diet, allergen (including unknown allergens), and open-restaurant rules are "
            "always enforced server-side. exclude_allergens and diet can only tighten rules."
        ),
        annotations=_WRITE,
        structured_output=False,
    )
    async def add_to_cart_tool(
        dish_id: Annotated[str, Field(pattern=r"^D\d{4}$")],
        quantity: Annotated[int, Field(ge=0, le=20)] = 1,
        mode: Literal["add", "set"] = "add",
        replace_cart: bool = False,
        exclude_allergens: list[str] | None = None,
        diet: str | None = None,
    ) -> CallToolResult:
        try:
            if not _DISH_ID_RE.match(dish_id):
                raise AppError(
                    code="VALIDATION_ERROR",
                    message=f"Invalid dish_id format: {dish_id!r}. Expected ^D\\d{{4}}$.",
                    status_code=422,
                )
            normalized_allergens: list[str] = []
            if exclude_allergens:
                try:
                    normalized_allergens = normalize_allergens(exclude_allergens)
                except ValueError as exc:
                    raise AppError(
                        code="VALIDATION_ERROR", message=str(exc), status_code=422
                    ) from exc
            normalized_diet: str | None = None
            if diet is not None:
                try:
                    normalized_diet = normalize_diet(diet)
                except ValueError as exc:
                    raise AppError(
                        code="VALIDATION_ERROR", message=str(exc), status_code=422
                    ) from exc

            user_id = require_authenticated_user_id()
            async with session_factory() as session:
                cart = await change_cart_item(
                    session,
                    user_id=user_id,
                    dish_id=dish_id,
                    quantity=quantity,
                    mode=mode,
                    replace_cart=replace_cart,
                    exclude_allergens=normalized_allergens,
                    diet_override=normalized_diet,
                )
            payload = _to_mcp_cart(cart).model_dump()
            return ok_result(payload, f"Cart updated (v{cart.version}, total Rs {cart.total}).")
        except AppError as err:
            return error_result(err)
        except Exception:
            logger.exception("add_to_cart failed")
            return unexpected_error_result()

    @server.tool(
        name="view_cart",
        description="Read the authenticated user's current cart, server-computed total, and ETA.",
        annotations=_READ_ONLY,
        structured_output=False,
    )
    async def view_cart_tool() -> CallToolResult:
        try:
            user_id = require_authenticated_user_id()
            async with session_factory() as session:
                cart = await get_cart(session, user_id=user_id)
            payload = _to_mcp_cart(cart).model_dump()
            return ok_result(
                payload,
                f"Cart has {len(cart.items)} item(s), total Rs {cart.total}.",
            )
        except AppError as err:
            return error_result(err)
        except Exception:
            logger.exception("view_cart failed")
            return unexpected_error_result()

    @server.tool(
        name="preview_order",
        description=(
            "Freeze the current cart into a 10-minute checkout preview and return a "
            "confirmation_id. IMPORTANT: always show the full preview (items, total, ETA, "
            "address, warnings) to the user and wait for explicit agreement before calling "
            "place_order."
        ),
        annotations=_WRITE,
        structured_output=False,
    )
    async def preview_order_tool(
        max_total: Annotated[int | None, Field(gt=0)] = None,
    ) -> CallToolResult:
        try:
            user_id = require_authenticated_user_id()
            async with session_factory() as session:
                prev = await preview_order(session, user_id=user_id, max_total=max_total)
            payload = McpPreviewResult(
                confirmation_id=prev.confirmation_id,
                expires_at=prev.expires_at.isoformat(),
                cart=_to_mcp_cart(prev.cart),
                address=prev.address_snapshot,
                requires_high_value_confirmation=prev.requires_high_value_confirmation,
            ).model_dump()
            return ok_result(
                payload,
                f"Preview ready: total Rs {prev.cart.total}, confirmation_id "
                f"{prev.confirmation_id}. Show this to the user and wait for explicit yes.",
            )
        except AppError as err:
            return error_result(err)
        except Exception:
            logger.exception("preview_order failed")
            return unexpected_error_result()

    @server.tool(
        name="place_order",
        description=(
            "Place exactly the order represented by a valid, unexpired, unused confirmation_id "
            "after explicit user agreement. Orders strictly above Rs 2,000 require "
            "confirm_high_value=true after asking the user a second time."
        ),
        annotations=_DESTRUCTIVE,
        structured_output=False,
    )
    async def place_order_tool(
        confirmation_id: Annotated[str, Field(min_length=1, max_length=128)],
        confirm_high_value: bool = False,
    ) -> CallToolResult:
        try:
            user_id = require_authenticated_user_id()
            async with session_factory() as session:
                order = await place_order(
                    session,
                    user_id=user_id,
                    confirmation_id=confirmation_id,
                    confirm_high_value=confirm_high_value,
                )
            payload = _to_mcp_order(order).model_dump()
            return ok_result(
                payload,
                f"Order {order.order_id} placed (Rs {order.total}, ETA {order.eta_minutes} min).",
            )
        except AppError as err:
            return error_result(err)
        except Exception:
            logger.exception("place_order failed")
            return unexpected_error_result()

    @server.tool(
        name="track_order",
        description=(
            "Retrieve status and transition history for an order owned by the authenticated user "
            "(defaults to the latest order if order_id is omitted)."
        ),
        annotations=_READ_ONLY,
        structured_output=False,
    )
    async def track_order_tool(
        order_id: Annotated[str | None, Field(min_length=1, max_length=128)] = None,
    ) -> CallToolResult:
        try:
            user_id = require_authenticated_user_id()
            async with session_factory() as session:
                order = await get_order(session, user_id=user_id, order_id=order_id)
            payload = _to_mcp_order(order).model_dump()
            return ok_result(payload, f"Order {order.order_id} status: {order.status}.")
        except AppError as err:
            return error_result(err)
        except Exception:
            logger.exception("track_order failed")
            return unexpected_error_result()

    @server.tool(
        name="cancel_order",
        description=(
            "Cancel an order belonging to the authenticated user (allowed only while PLACED or "
            "ACCEPTED)."
        ),
        annotations=_DESTRUCTIVE,
        structured_output=False,
    )
    async def cancel_order_tool(
        order_id: Annotated[str, Field(min_length=1, max_length=128)],
    ) -> CallToolResult:
        try:
            user_id = require_authenticated_user_id()
            async with session_factory() as session:
                order = await cancel_order(session, user_id=user_id, order_id=order_id)
            payload = _to_mcp_order(order).model_dump()
            return ok_result(payload, f"Order {order.order_id} status: {order.status}.")
        except AppError as err:
            return error_result(err)
        except Exception:
            logger.exception("cancel_order failed")
            return unexpected_error_result()
