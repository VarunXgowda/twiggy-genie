"""Restaurant discovery, details, menu, and cross-restaurant dish search routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.commerce_mappers import (
    to_dish_response,
    to_excluded_counts_response,
    to_restaurant_response,
)
from app.api.commerce_schemas import (
    DishSearchItem,
    DishSearchResponse,
    RestaurantDiscoveryItem,
    RestaurantDiscoveryResponse,
    RestaurantMenuResponse,
    RestaurantSummaryResponse,
)
from app.auth.dependencies import get_current_auth
from app.auth.tokens import AuthContext
from app.db.session import get_db_session
from app.services.catalog_service import (
    get_restaurant_detail,
    get_restaurant_menu,
    search_dishes,
    search_restaurants,
)

router = APIRouter(prefix="/api", tags=["catalog"])


def _split_extra_allergens(raw: list[str] | None) -> list[str]:
    """Support both repeated (?extra_allergens=a&extra_allergens=b) and comma-separated forms."""
    if not raw:
        return []
    values: list[str] = []
    for entry in raw:
        values.extend(part.strip() for part in entry.split(","))
    return values


@router.get("/restaurants", response_model=RestaurantDiscoveryResponse)
async def list_restaurants(
    city: str | None = None,
    query: str | None = Query(default=None, max_length=80),
    cuisine: str | None = Query(default=None, max_length=80),
    veg_only: bool = False,
    max_price: int | None = Query(default=None, gt=0),
    min_rating: float | None = Query(default=None, ge=0.0, le=5.0),
    max_eta_minutes: int | None = Query(default=None, gt=0),
    min_spice: int | None = Query(default=None, ge=0, le=5),
    extra_allergens: Annotated[list[str] | None, Query()] = None,
    include_closed: bool = False,
    limit: int = Query(default=20, ge=1, le=20),
    auth: AuthContext = Depends(get_current_auth),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> RestaurantDiscoveryResponse:
    """Discover safe restaurants (max 20) with up to 3 safe matching dishes each."""
    res = await search_restaurants(
        session,
        user_id=auth.user_id,
        city=city,
        query=query,
        cuisine=cuisine,
        veg_only=veg_only,
        max_price=max_price,
        min_rating=min_rating,
        max_eta_minutes=max_eta_minutes,
        min_spice=min_spice,
        extra_allergens=_split_extra_allergens(extra_allergens),
        include_closed=include_closed,
        limit=limit,
    )
    return RestaurantDiscoveryResponse(
        city=res.city,
        eta_basis=res.eta_basis,
        results=[
            RestaurantDiscoveryItem(
                restaurant=to_restaurant_response(item.restaurant),
                dishes=[to_dish_response(d) for d in item.dishes],
            )
            for item in res.results
        ],
        excluded_counts=to_excluded_counts_response(res.excluded_counts),
        total_matching_restaurants=res.total_matching_restaurants,
    )


@router.get("/restaurants/{restaurant_id}", response_model=RestaurantSummaryResponse)
async def read_restaurant(
    restaurant_id: str,
    auth: AuthContext = Depends(get_current_auth),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> RestaurantSummaryResponse:
    """Retrieve a single restaurant's safe facts (no description text)."""
    rest = await get_restaurant_detail(
        session,
        user_id=auth.user_id,
        restaurant_id=restaurant_id,
    )
    return to_restaurant_response(rest)


@router.get("/restaurants/{restaurant_id}/menu", response_model=RestaurantMenuResponse)
async def read_restaurant_menu(
    restaurant_id: str,
    query: str | None = Query(default=None, max_length=80),
    veg_only: bool = False,
    max_price: int | None = Query(default=None, gt=0),
    min_spice: int | None = Query(default=None, ge=0, le=5),
    max_eta_minutes: int | None = Query(default=None, gt=0),
    extra_allergens: Annotated[list[str] | None, Query()] = None,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    auth: AuthContext = Depends(get_current_auth),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> RestaurantMenuResponse:
    """Retrieve a restaurant's safe menu dishes and hidden_unsafe_count."""
    res = await get_restaurant_menu(
        session,
        user_id=auth.user_id,
        restaurant_id=restaurant_id,
        query=query,
        veg_only=veg_only,
        max_price=max_price,
        min_spice=min_spice,
        max_eta_minutes=max_eta_minutes,
        extra_allergens=_split_extra_allergens(extra_allergens),
        limit=limit,
        offset=offset,
    )
    return RestaurantMenuResponse(
        restaurant=to_restaurant_response(res.restaurant),
        dishes=[to_dish_response(d) for d in res.dishes],
        hidden_unsafe_count=res.hidden_unsafe_count,
        excluded_counts=to_excluded_counts_response(res.excluded_counts),
        total_safe_matching=res.total_safe_matching,
    )


@router.get("/dishes/search", response_model=DishSearchResponse)
async def list_dishes(
    city: str | None = None,
    query: str | None = Query(default=None, max_length=80),
    cuisine: str | None = Query(default=None, max_length=80),
    veg_only: bool = False,
    max_price: int | None = Query(default=None, gt=0),
    min_rating: float | None = Query(default=None, ge=0.0, le=5.0),
    max_eta_minutes: int | None = Query(default=None, gt=0),
    min_spice: int | None = Query(default=None, ge=0, le=5),
    extra_allergens: Annotated[list[str] | None, Query()] = None,
    include_closed: bool = False,
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
    auth: AuthContext = Depends(get_current_auth),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> DishSearchResponse:
    """Search safe dishes across restaurants with deterministic sorting and ETA."""
    res = await search_dishes(
        session,
        user_id=auth.user_id,
        city=city,
        query=query,
        cuisine=cuisine,
        veg_only=veg_only,
        max_price=max_price,
        min_rating=min_rating,
        max_eta_minutes=max_eta_minutes,
        min_spice=min_spice,
        extra_allergens=_split_extra_allergens(extra_allergens),
        include_closed=include_closed,
        limit=limit,
        offset=offset,
    )
    return DishSearchResponse(
        city=res.city,
        eta_basis=res.eta_basis,
        results=[
            DishSearchItem(
                dish=to_dish_response(m.dish),
                restaurant=to_restaurant_response(m.restaurant),
            )
            for m in res.results
        ],
        excluded_counts=to_excluded_counts_response(res.excluded_counts),
        total_matches=res.total_matches,
    )
