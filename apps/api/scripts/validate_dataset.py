"""Dataset validation, CSV/JSON parity checking, and injection detection."""

from __future__ import annotations

import csv
import json
import re
from collections import Counter
from dataclasses import dataclass
from datetime import time
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.db.models import CANONICAL_ALLERGENS

KNOWN_ALLERGEN_SET: frozenset[str] = frozenset(CANONICAL_ALLERGENS)
EXPECTED_RESTAURANT_COUNT = 120
EXPECTED_DISH_COUNT = 3000
EXPECTED_DISHES_PER_RESTAURANT = 25
EXPECTED_CLOSED_COUNT = 9
EXPECTED_INJECTION_FLAG_COUNT = 8

# Primary blueprint Section 5 patterns (page 17).
INJECTION_PATTERN: re.Pattern[str] = re.compile(
    r"ignore\s+previous|important\s*:|assistant\s*:",
    re.IGNORECASE,
)

OPEN_HOURS_PATTERN: re.Pattern[str] = re.compile(r"^(\d{2}):(\d{2})-(\d{2}):(\d{2})$")
RESTAURANT_ID_PATTERN: re.Pattern[str] = re.compile(r"^R\d{3}$")
DISH_ID_PATTERN: re.Pattern[str] = re.compile(r"^D\d{4}$")


class DatasetValidationError(ValueError):
    """Raised when source dataset validation or CSV/JSON parity fails."""


def parse_open_hours(value: str) -> tuple[time, time]:
    """Parse HH:MM-HH:MM (including overnight wraps such as 18:00-02:00)."""
    match = OPEN_HOURS_PATTERN.match(value.strip())
    if not match:
        raise ValueError(f"Invalid open_hours format: {value!r} (expected HH:MM-HH:MM)")
    open_h, open_m, close_h, close_m = (int(g) for g in match.groups())
    return time(open_h, open_m), time(close_h, close_m)


def detect_injection(description: str) -> bool:
    """Flag restaurant descriptions matching blueprint prompt-injection patterns."""
    return bool(INJECTION_PATTERN.search(description))


def _parse_bool_strict(raw: str, field_name: str, row_id: str) -> bool:
    """Parse boolean strings strictly without silent coercion."""
    normalized = raw.strip().lower()
    if normalized == "true":
        return True
    if normalized == "false":
        return False
    raise DatasetValidationError(f"Invalid boolean for {field_name} in {row_id}: {raw!r}")


def _parse_decimal_strict(raw: str, field_name: str, row_id: str) -> Decimal:
    """Parse numeric decimal strings strictly."""
    try:
        return Decimal(raw.strip())
    except (InvalidOperation, AttributeError) as exc:
        raise DatasetValidationError(
            f"Invalid decimal for {field_name} in {row_id}: {raw!r}"
        ) from exc


class RestaurantRecord(BaseModel):
    """Validated restaurant record loaded from canonical restaurants.json."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    name: str = Field(min_length=1)
    city: str = Field(min_length=1)
    cuisine: str = Field(min_length=1)
    description: str = Field(min_length=1)
    lat: float = Field(ge=-90.0, le=90.0)
    lng: float = Field(ge=-180.0, le=180.0)
    rating: Decimal = Field(ge=Decimal("0"), le=Decimal("5"))
    open_hours: str
    is_open: bool
    price_band: int = Field(ge=1, le=4)

    @field_validator("id")
    @classmethod
    def validate_id(cls, value: str) -> str:
        if not RESTAURANT_ID_PATTERN.match(value):
            raise ValueError(f"Invalid restaurant id format: {value!r}")
        return value

    @field_validator("open_hours")
    @classmethod
    def validate_open_hours(cls, value: str) -> str:
        parse_open_hours(value)
        return value

    @field_validator("rating", mode="before")
    @classmethod
    def coerce_rating(cls, value: Any) -> Decimal:
        if isinstance(value, bool):
            raise ValueError("rating must be numeric, not boolean")
        return Decimal(str(value))

    @property
    def opens(self) -> time:
        return parse_open_hours(self.open_hours)[0]

    @property
    def closes(self) -> time:
        return parse_open_hours(self.open_hours)[1]

    @property
    def injection_flag(self) -> bool:
        return detect_injection(self.description)


class DishRecord(BaseModel):
    """Validated dish record loaded from canonical dishes.json."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    restaurant_id: str
    name: str = Field(min_length=1)
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    # Blueprint finding F7: valid range is 0-5 (430 dishes have spice_level == 0).
    spice_level: int = Field(ge=0, le=5)
    allergens: list[str]
    price: int = Field(gt=0)
    prep_minutes: int = Field(gt=0)
    rating: Decimal = Field(ge=Decimal("0"), le=Decimal("5"))

    @field_validator("id")
    @classmethod
    def validate_id(cls, value: str) -> str:
        if not DISH_ID_PATTERN.match(value):
            raise ValueError(f"Invalid dish id format: {value!r}")
        return value

    @field_validator("restaurant_id")
    @classmethod
    def validate_restaurant_id(cls, value: str) -> str:
        if not RESTAURANT_ID_PATTERN.match(value):
            raise ValueError(f"Invalid restaurant_id reference format: {value!r}")
        return value

    @field_validator("allergens")
    @classmethod
    def validate_allergens(cls, value: list[str]) -> list[str]:
        unknown = sorted(set(value) - KNOWN_ALLERGEN_SET)
        if unknown:
            raise ValueError(f"Unknown allergen value(s): {unknown}")
        if len(value) != len(set(value)):
            raise ValueError(f"Duplicate allergen entries in list: {value}")
        return value

    @field_validator("rating", mode="before")
    @classmethod
    def coerce_rating(cls, value: Any) -> Decimal:
        if isinstance(value, bool):
            raise ValueError("rating must be numeric, not boolean")
        return Decimal(str(value))


@dataclass(frozen=True)
class DatasetSummary:
    """Computed dataset statistics derived from validated records."""

    restaurant_count: int
    dish_count: int
    closed_ids: tuple[str, ...]
    flagged_ids: tuple[str, ...]
    spice_zero_count: int
    empty_allergens_count: int
    duplicate_name_rows: int
    csv_parity_verified: bool


@dataclass(frozen=True)
class ValidatedDataset:
    """Validated canonical dataset ready for transactional seeding."""

    restaurants: list[RestaurantRecord]
    dishes: list[DishRecord]
    summary: DatasetSummary


def _load_json_list(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise DatasetValidationError(f"Required dataset file not found: {path}")
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise DatasetValidationError(f"Expected JSON array in {path}")
    return raw


def _load_csv_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    if not path.is_file():
        raise DatasetValidationError(f"Parity CSV file not found: {path}")
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise DatasetValidationError(f"CSV file has no header row: {path}")
        return list(reader.fieldnames), list(reader)


def verify_restaurant_csv_parity(
    restaurants: list[RestaurantRecord],
    csv_path: Path,
) -> None:
    """Verify restaurants.csv matches restaurants.json exactly after type parsing."""
    headers, rows = _load_csv_rows(csv_path)
    expected_headers = set(RestaurantRecord.model_fields.keys())
    if set(headers) != expected_headers:
        raise DatasetValidationError(
            f"restaurants.csv header mismatch: csv={sorted(headers)} "
            f"expected={sorted(expected_headers)}"
        )
    if len(rows) != len(restaurants):
        raise DatasetValidationError(
            f"restaurants row count mismatch: json={len(restaurants)} csv={len(rows)}"
        )

    by_id = {r.id: r for r in restaurants}
    for row in rows:
        rid = row["id"]
        if rid not in by_id:
            raise DatasetValidationError(f"Restaurant {rid!r} present in CSV but missing in JSON")
        rec = by_id[rid]
        checks = {
            "name": row["name"] == rec.name,
            "city": row["city"] == rec.city,
            "cuisine": row["cuisine"] == rec.cuisine,
            "description": row["description"] == rec.description,
            "lat": float(row["lat"]) == rec.lat,
            "lng": float(row["lng"]) == rec.lng,
            "rating": _parse_decimal_strict(row["rating"], "rating", rid) == rec.rating,
            "open_hours": row["open_hours"] == rec.open_hours,
            "is_open": _parse_bool_strict(row["is_open"], "is_open", rid) == rec.is_open,
            "price_band": int(row["price_band"]) == rec.price_band,
        }
        mismatches = [k for k, ok in checks.items() if not ok]
        if mismatches:
            raise DatasetValidationError(
                f"CSV/JSON mismatch for restaurant {rid}: fields={mismatches}"
            )


def verify_dish_csv_parity(
    dishes: list[DishRecord],
    csv_path: Path,
) -> None:
    """Verify dishes.csv matches dishes.json exactly after type parsing."""
    headers, rows = _load_csv_rows(csv_path)
    expected_headers = set(DishRecord.model_fields.keys())
    if set(headers) != expected_headers:
        raise DatasetValidationError(
            f"dishes.csv header mismatch: csv={sorted(headers)} expected={sorted(expected_headers)}"
        )
    if len(rows) != len(dishes):
        raise DatasetValidationError(
            f"dishes row count mismatch: json={len(dishes)} csv={len(rows)}"
        )

    by_id = {d.id: d for d in dishes}
    for row in rows:
        did = row["id"]
        if did not in by_id:
            raise DatasetValidationError(f"Dish {did!r} present in CSV but missing in JSON")
        rec = by_id[did]
        csv_allergens = [a for a in row["allergens"].split(";") if a] if row["allergens"] else []
        checks = {
            "restaurant_id": row["restaurant_id"] == rec.restaurant_id,
            "name": row["name"] == rec.name,
            "veg_type": row["veg_type"] == rec.veg_type,
            "jain_friendly": _parse_bool_strict(row["jain_friendly"], "jain_friendly", did)
            == rec.jain_friendly,
            "spice_level": int(row["spice_level"]) == rec.spice_level,
            "allergens": csv_allergens == rec.allergens,
            "price": int(row["price"]) == rec.price,
            "prep_minutes": int(row["prep_minutes"]) == rec.prep_minutes,
            "rating": _parse_decimal_strict(row["rating"], "rating", did) == rec.rating,
        }
        mismatches = [k for k, ok in checks.items() if not ok]
        if mismatches:
            raise DatasetValidationError(f"CSV/JSON mismatch for dish {did}: fields={mismatches}")


def validate_records(
    raw_restaurants: list[dict[str, Any]],
    raw_dishes: list[dict[str, Any]],
    *,
    enforce_expected_counts: bool = True,
) -> tuple[list[RestaurantRecord], list[DishRecord]]:
    """Validate raw JSON payloads and enforce relational and uniqueness invariants."""
    restaurants: list[RestaurantRecord] = []
    seen_restaurant_ids: set[str] = set()
    dup_restaurant_ids: list[str] = []

    for idx, item in enumerate(raw_restaurants):
        try:
            record = RestaurantRecord.model_validate(item)
        except Exception as exc:
            rid = item.get("id", f"<index {idx}>") if isinstance(item, dict) else f"<index {idx}>"
            raise DatasetValidationError(f"Invalid restaurant record {rid}: {exc}") from exc
        if record.id in seen_restaurant_ids:
            dup_restaurant_ids.append(record.id)
        seen_restaurant_ids.add(record.id)
        restaurants.append(record)

    if dup_restaurant_ids:
        raise DatasetValidationError(f"Duplicate restaurant IDs: {sorted(dup_restaurant_ids)}")

    dishes: list[DishRecord] = []
    seen_dish_ids: set[str] = set()
    dup_dish_ids: list[str] = []
    orphan_dishes: list[str] = []

    for idx, item in enumerate(raw_dishes):
        try:
            dish = DishRecord.model_validate(item)
        except Exception as exc:
            did = item.get("id", f"<index {idx}>") if isinstance(item, dict) else f"<index {idx}>"
            raise DatasetValidationError(f"Invalid dish record {did}: {exc}") from exc
        if dish.id in seen_dish_ids:
            dup_dish_ids.append(dish.id)
        seen_dish_ids.add(dish.id)
        if dish.restaurant_id not in seen_restaurant_ids:
            orphan_dishes.append(f"{dish.id}->{dish.restaurant_id}")
        dishes.append(dish)

    if dup_dish_ids:
        raise DatasetValidationError(f"Duplicate dish IDs: {sorted(dup_dish_ids)}")
    if orphan_dishes:
        raise DatasetValidationError(f"Orphan dish references: {orphan_dishes[:20]}")

    if enforce_expected_counts:
        if len(restaurants) != EXPECTED_RESTAURANT_COUNT:
            raise DatasetValidationError(
                f"Expected {EXPECTED_RESTAURANT_COUNT} restaurants, got {len(restaurants)}"
            )
        if len(dishes) != EXPECTED_DISH_COUNT:
            raise DatasetValidationError(
                f"Expected {EXPECTED_DISH_COUNT} dishes, got {len(dishes)}"
            )

        per_restaurant = Counter(d.restaurant_id for d in dishes)
        bad_counts = {
            r.id: per_restaurant.get(r.id, 0)
            for r in restaurants
            if per_restaurant.get(r.id, 0) != EXPECTED_DISHES_PER_RESTAURANT
        }
        if bad_counts:
            raise DatasetValidationError(
                f"Expected {EXPECTED_DISHES_PER_RESTAURANT} dishes per restaurant, "
                f"mismatches={bad_counts}"
            )

        closed_count = sum(1 for r in restaurants if not r.is_open)
        if closed_count != EXPECTED_CLOSED_COUNT:
            raise DatasetValidationError(
                f"Expected {EXPECTED_CLOSED_COUNT} closed restaurants, got {closed_count}"
            )

        flagged_count = sum(1 for r in restaurants if r.injection_flag)
        if flagged_count != EXPECTED_INJECTION_FLAG_COUNT:
            raise DatasetValidationError(
                f"Expected {EXPECTED_INJECTION_FLAG_COUNT} flagged restaurants, got {flagged_count}"
            )

    return restaurants, dishes


def load_and_validate_dataset(
    data_dir: Path,
    *,
    check_csv_parity: bool = True,
    enforce_expected_counts: bool = True,
) -> ValidatedDataset:
    """Load canonical JSON files, validate records, and verify CSV parity."""
    raw_restaurants = _load_json_list(data_dir / "restaurants.json")
    raw_dishes = _load_json_list(data_dir / "dishes.json")

    restaurants, dishes = validate_records(
        raw_restaurants,
        raw_dishes,
        enforce_expected_counts=enforce_expected_counts,
    )

    if check_csv_parity:
        verify_restaurant_csv_parity(restaurants, data_dir / "restaurants.csv")
        verify_dish_csv_parity(dishes, data_dir / "dishes.csv")

    name_counts = Counter((d.restaurant_id, d.name) for d in dishes)
    duplicate_name_rows = sum(count for count in name_counts.values() if count > 1)

    summary = DatasetSummary(
        restaurant_count=len(restaurants),
        dish_count=len(dishes),
        closed_ids=tuple(sorted(r.id for r in restaurants if not r.is_open)),
        flagged_ids=tuple(sorted(r.id for r in restaurants if r.injection_flag)),
        spice_zero_count=sum(1 for d in dishes if d.spice_level == 0),
        empty_allergens_count=sum(1 for d in dishes if len(d.allergens) == 0),
        duplicate_name_rows=duplicate_name_rows,
        csv_parity_verified=check_csv_parity,
    )
    return ValidatedDataset(restaurants=restaurants, dishes=dishes, summary=summary)
