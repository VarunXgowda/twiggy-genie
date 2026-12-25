"""Pure profile normalization and validation helpers (cities, diets, allergens)."""

from __future__ import annotations

from app.db.models import CANONICAL_ALLERGENS, DIET_VALUES

# Blueprint Section 5 city centroids (page 16).
CITY_CENTROIDS: dict[str, tuple[float, float]] = {
    "Bengaluru": (12.96801, 77.58710),
    "Mumbai": (19.05897, 72.87822),
    "Delhi": (28.62248, 77.21457),
    "Hyderabad": (17.38923, 78.48036),
    "Chennai": (13.06893, 80.27467),
    "Pune": (18.51159, 73.87447),
}

_CITY_LOOKUP: dict[str, str] = {city.lower(): city for city in CITY_CENTROIDS}
_CITY_LOOKUP["bangalore"] = "Bengaluru"

_DIET_SET: frozenset[str] = frozenset(DIET_VALUES)
_ALLERGEN_SET: frozenset[str] = frozenset(CANONICAL_ALLERGENS)

# Blueprint Section 7.2 allergen aliases (page 21).
ALLERGEN_ALIASES: dict[str, tuple[str, ...]] = {
    "nuts": ("peanut", "tree_nut"),
    "milk": ("dairy",),
    "wheat": ("gluten",),
    "prawn": ("shellfish",),
}


def normalize_email(email: str) -> str:
    """Normalize emails consistently for case-insensitive uniqueness and lookup."""
    return email.strip().lower()


def normalize_city(city: str) -> tuple[str, float, float]:
    """Validate city against the 6 dataset cities (case-insensitive + Bangalore alias)."""
    cleaned = city.strip()
    canonical = _CITY_LOOKUP.get(cleaned.lower())
    if canonical is None:
        supported = ", ".join(CITY_CENTROIDS.keys())
        raise ValueError(f"Unsupported city {city!r}. Supported cities: {supported}.")
    lat, lng = CITY_CENTROIDS[canonical]
    return canonical, lat, lng


def normalize_diet(diet: str) -> str:
    """Validate diet against the 4 canonical values."""
    normalized = diet.strip().lower()
    if normalized not in _DIET_SET:
        supported = ", ".join(DIET_VALUES)
        raise ValueError(f"Unsupported diet {diet!r}. Supported diets: {supported}.")
    return normalized


MAX_ALLERGEN_LENGTH = 40


def normalize_allergens(allergens: list[str]) -> list[str]:
    """Normalize aliases, preserve canonical allergens, and retain unknown allergens (D5).

    Blueprint Section 7.2 / D5: unknown allergens (e.g. 'sesame', 'fish') must be
    stored rather than rejected so the commerce policy module can fail closed.
    Empty/whitespace-only entries or overlong strings are rejected as invalid input.
    """
    normalized: list[str] = []
    seen: set[str] = set()

    for raw in allergens:
        item = raw.strip().lower()
        if not item:
            raise ValueError("Allergen entries must be non-empty strings.")
        if len(item) > MAX_ALLERGEN_LENGTH or any(ord(ch) < 32 for ch in item):
            raise ValueError(f"Invalid allergen value: {raw!r}.")
        expanded = ALLERGEN_ALIASES.get(item, (item,))
        for token in expanded:
            if token not in seen:
                seen.add(token)
                normalized.append(token)

    return normalized


def find_unknown_allergens(allergens: list[str]) -> list[str]:
    """Return allergen entries outside the 7 canonical dataset allergens (for policy use)."""
    return [item for item in allergens if item not in _ALLERGEN_SET]
