"""Pure deterministic Haversine distance and ETA calculator (blueprint Section 7.3 & D3)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

EARTH_RADIUS_KM = 6371.0
DEFAULT_TRAVEL_SPEED_KMH = 20.0

EtaBasis = Literal["city_centroid", "profile_coordinates"]


@dataclass(frozen=True)
class EtaEstimate:
    """Explainable ETA breakdown for a single dish."""

    distance_km: float
    travel_minutes: int
    prep_minutes: int
    eta_minutes: int
    eta_basis: EtaBasis


@dataclass(frozen=True)
class CartEtaEstimate:
    """Explainable ETA breakdown for a multi-dish cart (slowest dish prep time)."""

    distance_km: float
    travel_minutes: int
    prep_minutes: int
    eta_minutes: int
    eta_basis: EtaBasis


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Compute straight-line great-circle distance in kilometers between two coordinates."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)

    sin_half_phi = math.sin(d_phi / 2.0)
    sin_half_lambda = math.sin(d_lambda / 2.0)
    a = sin_half_phi**2 + math.cos(phi1) * math.cos(phi2) * sin_half_lambda**2
    # Clamp floating-point rounding drift to [0, 1] before sqrt/asin.
    clamped = min(1.0, max(0.0, a))
    return 2.0 * EARTH_RADIUS_KM * math.asin(math.sqrt(clamped))


def travel_time_minutes(
    distance_km: float,
    *,
    speed_kmh: float = DEFAULT_TRAVEL_SPEED_KMH,
) -> int:
    """Compute integer travel minutes using ceil(distance_km * 60 / speed_kmh)."""
    if speed_kmh <= 0:
        raise ValueError("speed_kmh must be positive.")
    if distance_km <= 0.0:
        return 0
    return int(math.ceil(distance_km * 60.0 / speed_kmh))


def compute_dish_eta(
    *,
    user_lat: float,
    user_lng: float,
    restaurant_lat: float,
    restaurant_lng: float,
    prep_minutes: int,
    eta_basis: EtaBasis,
    speed_kmh: float = DEFAULT_TRAVEL_SPEED_KMH,
) -> EtaEstimate:
    """Compute ETA for one dish: prep_minutes + ceil(haversine_km * 60 / speed_kmh)."""
    raw_distance = haversine_km(user_lat, user_lng, restaurant_lat, restaurant_lng)
    travel = travel_time_minutes(raw_distance, speed_kmh=speed_kmh)
    return EtaEstimate(
        distance_km=round(raw_distance, 2),
        travel_minutes=travel,
        prep_minutes=prep_minutes,
        eta_minutes=prep_minutes + travel,
        eta_basis=eta_basis,
    )


def compute_cart_eta(
    *,
    user_lat: float,
    user_lng: float,
    restaurant_lat: float,
    restaurant_lng: float,
    item_prep_minutes: Sequence[int],
    eta_basis: EtaBasis,
    speed_kmh: float = DEFAULT_TRAVEL_SPEED_KMH,
) -> CartEtaEstimate:
    """Compute ETA for a cart using the slowest dish's preparation time (never the sum)."""
    if not item_prep_minutes:
        raise ValueError("item_prep_minutes must not be empty.")
    raw_distance = haversine_km(user_lat, user_lng, restaurant_lat, restaurant_lng)
    travel = travel_time_minutes(raw_distance, speed_kmh=speed_kmh)
    max_prep = max(item_prep_minutes)
    return CartEtaEstimate(
        distance_km=round(raw_distance, 2),
        travel_minutes=travel,
        prep_minutes=max_prep,
        eta_minutes=max_prep + travel,
        eta_basis=eta_basis,
    )
