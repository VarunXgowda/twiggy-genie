"""Commerce catalog service: discovery, restaurant details, menus, and dish search.

All safety decisions delegate to the pure `app.policy` module. Untrusted restaurant
`description` text is never returned in any service DTO.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import Dish, Profile, Restaurant
from app.errors import AppError
from app.policy.eta import EtaBasis, EtaEstimate, compute_dish_eta
from app.policy.rules import build_effective_constraints, evaluate_dish_policy
from app.services.profile_rules import CITY_CENTROIDS, normalize_allergens, normalize_city
from app.services.profile_service import get_profile

MAX_RESTAURANT_RESULTS = 20
MAX_DISHES_PER_RESTAURANT_IN_DISCOVERY = 3


@dataclass(frozen=True)
class ExcludedCounts:
    """Breakdown of why candidate dishes were filtered out."""

    diet: int = 0
    allergen: int = 0
    price: int = 0
    eta: int = 0
    spice: int = 0
    veg_only: int = 0
    query: int = 0


@dataclass(frozen=True)
class SafeDishView:
    """Safe dish DTO with explainable ETA and warnings."""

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
    eta: EtaEstimate
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class RestaurantView:
    """Safe restaurant DTO (never includes raw description)."""

    restaurant_id: str
    name: str
    city: str
    cuisine: str
    rating: float
    opens: str
    closes: str
    is_open: bool
    price_band: int
    eta: EtaEstimate | None = None


@dataclass(frozen=True)
class RestaurantDiscoveryMatch:
    restaurant: RestaurantView
    dishes: list[SafeDishView]


@dataclass(frozen=True)
class RestaurantDiscoveryResult:
    city: str
    eta_basis: EtaBasis
    results: list[RestaurantDiscoveryMatch]
    excluded_counts: ExcludedCounts
    total_matching_restaurants: int


@dataclass(frozen=True)
class RestaurantMenuResult:
    restaurant: RestaurantView
    dishes: list[SafeDishView]
    hidden_unsafe_count: int
    excluded_counts: ExcludedCounts
    total_safe_matching: int


@dataclass(frozen=True)
class DishSearchMatch:
    dish: SafeDishView
    restaurant: RestaurantView


@dataclass(frozen=True)
class DishSearchResult:
    city: str
    eta_basis: EtaBasis
    results: list[DishSearchMatch]
    excluded_counts: ExcludedCounts
    total_matches: int


def resolve_user_location(
    profile: Profile,
    *,
    city_override: str | None = None,
) -> tuple[str, float, float, EtaBasis]:
    """Resolve effective city, coordinates, and ETA basis without inventing addresses."""
    if city_override is not None and city_override.strip():
        canonical, lat, lng = normalize_city(city_override)
        if canonical != profile.city:
            return canonical, lat, lng, "city_centroid"

    centroid = CITY_CENTROIDS.get(profile.city)
    if (
        not profile.address.strip()
        or centroid is None
        or (
            round(profile.lat, 5) == round(centroid[0], 5)
            and round(profile.lng, 5) == round(centroid[1], 5)
        )
    ):
        return profile.city, profile.lat, profile.lng, "city_centroid"

    return profile.city, profile.lat, profile.lng, "profile_coordinates"


def to_restaurant_view(restaurant: Restaurant, *, eta: EtaEstimate | None = None) -> RestaurantView:
    """Map ORM Restaurant to safe DTO (omits description)."""
    return RestaurantView(
        restaurant_id=restaurant.id,
        name=restaurant.name,
        city=restaurant.city,
        cuisine=restaurant.cuisine,
        rating=float(restaurant.rating),
        opens=restaurant.opens.strftime("%H:%M"),
        closes=restaurant.closes.strftime("%H:%M"),
        is_open=restaurant.is_open,
        price_band=restaurant.price_band,
        eta=eta,
    )


def _to_safe_dish_view(dish: Dish, eta: EtaEstimate, warnings: tuple[str, ...]) -> SafeDishView:
    return SafeDishView(
        dish_id=dish.id,
        restaurant_id=dish.restaurant_id,
        name=dish.name,
        veg_type=dish.veg_type,  # type: ignore[arg-type]
        jain_friendly=dish.jain_friendly,
        spice_level=dish.spice_level,
        allergens=list(dish.allergens),
        price=dish.price,
        prep_minutes=dish.prep_minutes,
        rating=float(dish.rating),
        eta=eta,
        warnings=list(warnings),
    )


def _dish_sort_key(item: SafeDishView) -> tuple[float, int, int, str]:
    return (-item.rating, item.eta.eta_minutes, item.price, item.dish_id)


def _normalize_city_or_422(city: str | None) -> str | None:
    if city is None or not city.strip():
        return None
    try:
        canonical, _lat, _lng = normalize_city(city)
        return canonical
    except ValueError as exc:
        raise AppError(code="VALIDATION_ERROR", message=str(exc), status_code=422) from exc


def _normalize_extra_allergens_or_422(raw: list[str] | None) -> list[str]:
    if not raw:
        return []
    try:
        return normalize_allergens(raw)
    except ValueError as exc:
        raise AppError(code="VALIDATION_ERROR", message=str(exc), status_code=422) from exc


async def search_restaurants(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    city: str | None = None,
    query: str | None = None,
    cuisine: str | None = None,
    veg_only: bool = False,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_eta_minutes: int | None = None,
    min_spice: int | None = None,
    extra_allergens: list[str] | None = None,
    include_closed: bool = False,
    limit: int = MAX_RESTAURANT_RESULTS,
) -> RestaurantDiscoveryResult:
    """Discover safe restaurants and up to 3 matching safe dishes per restaurant."""
    profile = await get_profile(session, user_id=user_id)
    city_override = _normalize_city_or_422(city)
    target_city, user_lat, user_lng, eta_basis = resolve_user_location(
        profile, city_override=city_override
    )
    extra = _normalize_extra_allergens_or_422(extra_allergens)
    constraints = build_effective_constraints(
        profile_diet=profile.diet,
        profile_allergens=profile.allergens,
        extra_allergens=extra,
    )
    speed = get_settings().travel_speed_kmh

    stmt = select(Restaurant).where(Restaurant.city == target_city)
    if cuisine and cuisine.strip():
        stmt = stmt.where(Restaurant.cuisine.ilike(cuisine.strip()))
    if min_rating is not None:
        stmt = stmt.where(Restaurant.rating >= min_rating)
    if not include_closed:
        stmt = stmt.where(Restaurant.is_open.is_(True))

    restaurants = list((await session.execute(stmt)).scalars().all())
    if not restaurants:
        return RestaurantDiscoveryResult(
            city=target_city,
            eta_basis=eta_basis,
            results=[],
            excluded_counts=ExcludedCounts(),
            total_matching_restaurants=0,
        )

    rest_by_id = {r.id: r for r in restaurants}
    dishes = list(
        (await session.execute(select(Dish).where(Dish.restaurant_id.in_(rest_by_id.keys()))))
        .scalars()
        .all()
    )

    dishes_by_rest: dict[str, list[Dish]] = {rid: [] for rid in rest_by_id}
    for dish in dishes:
        dishes_by_rest[dish.restaurant_id].append(dish)

    q_lower = query.strip().lower() if query and query.strip() else None
    ex_diet = ex_allergen = ex_price = ex_eta = ex_spice = ex_veg = ex_query = 0
    matched: list[tuple[tuple[float, int, int, str], RestaurantDiscoveryMatch]] = []

    for rest in restaurants:
        rest_name_matches = q_lower is not None and (
            q_lower in rest.name.lower() or q_lower in rest.cuisine.lower()
        )
        safe_dishes: list[SafeDishView] = []
        fastest_eta: EtaEstimate | None = None

        for dish in dishes_by_rest[rest.id]:
            # Safety checks always run FIRST regardless of request filters.
            decision = evaluate_dish_policy(
                dish_id=dish.id,
                veg_type=dish.veg_type,
                jain_friendly=dish.jain_friendly,
                allergens=dish.allergens,
                restaurant_is_open=rest.is_open,
                constraints=constraints,
                check_open=False,
            )
            if not decision.allowed:
                if decision.code == "DIET_BLOCKED":
                    ex_diet += 1
                else:
                    ex_allergen += 1
                continue

            eta = compute_dish_eta(
                user_lat=user_lat,
                user_lng=user_lng,
                restaurant_lat=rest.lat,
                restaurant_lng=rest.lng,
                prep_minutes=dish.prep_minutes,
                eta_basis=eta_basis,
                speed_kmh=speed,
            )
            if fastest_eta is None or eta.eta_minutes < fastest_eta.eta_minutes:
                fastest_eta = eta

            # Request-level filters apply only after mandatory safety rules pass.
            if veg_only and dish.veg_type != "veg":
                ex_veg += 1
                continue
            if max_price is not None and dish.price > max_price:
                ex_price += 1
                continue
            if max_eta_minutes is not None and eta.eta_minutes > max_eta_minutes:
                ex_eta += 1
                continue
            if min_spice is not None and dish.spice_level < min_spice:
                ex_spice += 1
                continue
            if q_lower is not None and not (rest_name_matches or q_lower in dish.name.lower()):
                ex_query += 1
                continue

            safe_dishes.append(_to_safe_dish_view(dish, eta, decision.warnings))

        if not safe_dishes:
            continue

        safe_dishes.sort(key=_dish_sort_key)
        top_dishes = safe_dishes[:MAX_DISHES_PER_RESTAURANT_IN_DISCOVERY]
        best_eta = min(safe_dishes, key=lambda d: d.eta.eta_minutes).eta
        lowest_price = min(d.price for d in safe_dishes)

        sort_key = (-float(rest.rating), best_eta.eta_minutes, lowest_price, rest.id)
        matched.append(
            (
                sort_key,
                RestaurantDiscoveryMatch(
                    restaurant=to_restaurant_view(rest, eta=best_eta),
                    dishes=top_dishes,
                ),
            )
        )

    matched.sort(key=lambda pair: pair[0])
    capped_limit = max(1, min(limit, MAX_RESTAURANT_RESULTS))
    return RestaurantDiscoveryResult(
        city=target_city,
        eta_basis=eta_basis,
        results=[item for _, item in matched[:capped_limit]],
        excluded_counts=ExcludedCounts(
            diet=ex_diet,
            allergen=ex_allergen,
            price=ex_price,
            eta=ex_eta,
            spice=ex_spice,
            veg_only=ex_veg,
            query=ex_query,
        ),
        total_matching_restaurants=len(matched),
    )


async def get_restaurant_detail(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    restaurant_id: str,
) -> RestaurantView:
    """Return restaurant details (no description) with ETA from user's location."""
    profile = await get_profile(session, user_id=user_id)
    rest = await session.get(Restaurant, restaurant_id)
    if rest is None:
        raise AppError(
            code="NOT_FOUND",
            message=f"Restaurant {restaurant_id} not found.",
            status_code=404,
        )

    _city, user_lat, user_lng, eta_basis = resolve_user_location(profile)
    speed = get_settings().travel_speed_kmh
    min_prep = (
        (await session.execute(select(Dish.prep_minutes).where(Dish.restaurant_id == rest.id)))
        .scalars()
        .all()
    )
    eta = (
        compute_dish_eta(
            user_lat=user_lat,
            user_lng=user_lng,
            restaurant_lat=rest.lat,
            restaurant_lng=rest.lng,
            prep_minutes=min(min_prep),
            eta_basis=eta_basis,
            speed_kmh=speed,
        )
        if min_prep
        else None
    )
    return to_restaurant_view(rest, eta=eta)


async def get_restaurant_menu(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    restaurant_id: str,
    query: str | None = None,
    veg_only: bool = False,
    max_price: int | None = None,
    min_spice: int | None = None,
    max_eta_minutes: int | None = None,
    extra_allergens: list[str] | None = None,
    limit: int = 50,
    offset: int = 0,
) -> RestaurantMenuResult:
    """Return a restaurant's safe dishes plus hidden_unsafe_count."""
    profile = await get_profile(session, user_id=user_id)
    rest = await session.get(Restaurant, restaurant_id)
    if rest is None:
        raise AppError(
            code="NOT_FOUND",
            message=f"Restaurant {restaurant_id} not found.",
            status_code=404,
        )

    extra = _normalize_extra_allergens_or_422(extra_allergens)
    constraints = build_effective_constraints(
        profile_diet=profile.diet,
        profile_allergens=profile.allergens,
        extra_allergens=extra,
    )
    _city, user_lat, user_lng, eta_basis = resolve_user_location(profile)
    speed = get_settings().travel_speed_kmh

    dishes = list(
        (await session.execute(select(Dish).where(Dish.restaurant_id == rest.id))).scalars().all()
    )

    q_lower = query.strip().lower() if query and query.strip() else None
    ex_diet = ex_allergen = ex_price = ex_eta = ex_spice = ex_veg = ex_query = 0
    safe_dishes: list[SafeDishView] = []
    fastest_eta: EtaEstimate | None = None

    for dish in dishes:
        decision = evaluate_dish_policy(
            dish_id=dish.id,
            veg_type=dish.veg_type,
            jain_friendly=dish.jain_friendly,
            allergens=dish.allergens,
            restaurant_is_open=rest.is_open,
            constraints=constraints,
            check_open=False,
        )
        if not decision.allowed:
            if decision.code == "DIET_BLOCKED":
                ex_diet += 1
            else:
                ex_allergen += 1
            continue

        eta = compute_dish_eta(
            user_lat=user_lat,
            user_lng=user_lng,
            restaurant_lat=rest.lat,
            restaurant_lng=rest.lng,
            prep_minutes=dish.prep_minutes,
            eta_basis=eta_basis,
            speed_kmh=speed,
        )
        if fastest_eta is None or eta.eta_minutes < fastest_eta.eta_minutes:
            fastest_eta = eta

        if veg_only and dish.veg_type != "veg":
            ex_veg += 1
            continue
        if max_price is not None and dish.price > max_price:
            ex_price += 1
            continue
        if max_eta_minutes is not None and eta.eta_minutes > max_eta_minutes:
            ex_eta += 1
            continue
        if min_spice is not None and dish.spice_level < min_spice:
            ex_spice += 1
            continue
        if q_lower is not None and q_lower not in dish.name.lower():
            ex_query += 1
            continue

        safe_dishes.append(_to_safe_dish_view(dish, eta, decision.warnings))

    safe_dishes.sort(key=_dish_sort_key)
    page = safe_dishes[offset : offset + limit]
    return RestaurantMenuResult(
        restaurant=to_restaurant_view(rest, eta=fastest_eta),
        dishes=page,
        hidden_unsafe_count=ex_diet + ex_allergen,
        excluded_counts=ExcludedCounts(
            diet=ex_diet,
            allergen=ex_allergen,
            price=ex_price,
            eta=ex_eta,
            spice=ex_spice,
            veg_only=ex_veg,
            query=ex_query,
        ),
        total_safe_matching=len(safe_dishes),
    )


async def search_dishes(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    city: str | None = None,
    query: str | None = None,
    cuisine: str | None = None,
    veg_only: bool = False,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_eta_minutes: int | None = None,
    min_spice: int | None = None,
    extra_allergens: list[str] | None = None,
    include_closed: bool = False,
    limit: int = 20,
    offset: int = 0,
) -> DishSearchResult:
    """Search safe dishes across restaurants in a city with deterministic sorting."""
    profile = await get_profile(session, user_id=user_id)
    city_override = _normalize_city_or_422(city)
    target_city, user_lat, user_lng, eta_basis = resolve_user_location(
        profile, city_override=city_override
    )
    extra = _normalize_extra_allergens_or_422(extra_allergens)
    constraints = build_effective_constraints(
        profile_diet=profile.diet,
        profile_allergens=profile.allergens,
        extra_allergens=extra,
    )
    speed = get_settings().travel_speed_kmh

    stmt = select(Dish, Restaurant).join(Restaurant, Restaurant.id == Dish.restaurant_id)
    stmt = stmt.where(Restaurant.city == target_city)
    if cuisine and cuisine.strip():
        stmt = stmt.where(Restaurant.cuisine.ilike(cuisine.strip()))
    if min_rating is not None:
        stmt = stmt.where(Restaurant.rating >= min_rating)
    if not include_closed:
        stmt = stmt.where(Restaurant.is_open.is_(True))

    rows = (await session.execute(stmt)).all()
    q_lower = query.strip().lower() if query and query.strip() else None

    ex_diet = ex_allergen = ex_price = ex_eta = ex_spice = ex_veg = ex_query = 0
    matched: list[tuple[tuple[float, int, int, str], DishSearchMatch]] = []

    for dish, rest in rows:
        decision = evaluate_dish_policy(
            dish_id=dish.id,
            veg_type=dish.veg_type,
            jain_friendly=dish.jain_friendly,
            allergens=dish.allergens,
            restaurant_is_open=rest.is_open,
            constraints=constraints,
            check_open=False,
        )
        if not decision.allowed:
            if decision.code == "DIET_BLOCKED":
                ex_diet += 1
            else:
                ex_allergen += 1
            continue

        eta = compute_dish_eta(
            user_lat=user_lat,
            user_lng=user_lng,
            restaurant_lat=rest.lat,
            restaurant_lng=rest.lng,
            prep_minutes=dish.prep_minutes,
            eta_basis=eta_basis,
            speed_kmh=speed,
        )

        if veg_only and dish.veg_type != "veg":
            ex_veg += 1
            continue
        if max_price is not None and dish.price > max_price:
            ex_price += 1
            continue
        if max_eta_minutes is not None and eta.eta_minutes > max_eta_minutes:
            ex_eta += 1
            continue
        if min_spice is not None and dish.spice_level < min_spice:
            ex_spice += 1
            continue
        if q_lower is not None and not (
            q_lower in dish.name.lower() or q_lower in rest.name.lower()
        ):
            ex_query += 1
            continue

        dish_view = _to_safe_dish_view(dish, eta, decision.warnings)
        rest_view = to_restaurant_view(rest, eta=eta)
        sort_key = (-dish_view.rating, eta.eta_minutes, dish_view.price, dish_view.dish_id)
        matched.append((sort_key, DishSearchMatch(dish=dish_view, restaurant=rest_view)))

    matched.sort(key=lambda pair: pair[0])
    page = [item for _, item in matched[offset : offset + limit]]
    return DishSearchResult(
        city=target_city,
        eta_basis=eta_basis,
        results=page,
        excluded_counts=ExcludedCounts(
            diet=ex_diet,
            allergen=ex_allergen,
            price=ex_price,
            eta=ex_eta,
            spice=ex_spice,
            veg_only=ex_veg,
            query=ex_query,
        ),
        total_matches=len(matched),
    )
