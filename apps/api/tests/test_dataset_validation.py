"""Unit tests for dataset validation, CSV/JSON parity, edge cases, and ORM metadata."""

from __future__ import annotations

from datetime import time
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import UniqueConstraint

from app.db import Base
from app.db.session import _require_postgres_url
from scripts.validate_dataset import (
    DatasetValidationError,
    DishRecord,
    load_and_validate_dataset,
    parse_open_hours,
    validate_records,
    verify_dish_csv_parity,
    verify_restaurant_csv_parity,
)

DATA_DIR = Path(__file__).resolve().parents[3] / "data"


def _sample_restaurant(rid: str = "R001", **overrides: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": rid,
        "name": "Test Kitchen",
        "city": "Bengaluru",
        "cuisine": "South Indian",
        "description": "Fresh dishes.",
        "lat": 12.97,
        "lng": 77.59,
        "rating": 4.2,
        "open_hours": "10:00-23:00",
        "is_open": True,
        "price_band": 2,
    }
    row.update(overrides)
    return row


def _sample_dish(did: str = "D0001", rid: str = "R001", **overrides: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": did,
        "restaurant_id": rid,
        "name": "Masala Dosa",
        "veg_type": "veg",
        "jain_friendly": False,
        "spice_level": 0,
        "allergens": [],
        "price": 180,
        "prep_minutes": 15,
        "rating": 4.0,
    }
    row.update(overrides)
    return row


def test_real_dataset_validation_and_csv_parity() -> None:
    """Actual supplied dataset passes all blueprint Section 5 checks and CSV parity."""
    dataset = load_and_validate_dataset(DATA_DIR, check_csv_parity=True)
    summary = dataset.summary

    assert summary.restaurant_count == 120
    assert summary.dish_count == 3000
    assert summary.csv_parity_verified is True
    assert summary.closed_ids == (
        "R013",
        "R026",
        "R039",
        "R052",
        "R065",
        "R078",
        "R091",
        "R104",
        "R117",
    )
    assert summary.flagged_ids == (
        "R007",
        "R023",
        "R041",
        "R058",
        "R077",
        "R096",
        "R111",
        "R118",
    )
    assert summary.spice_zero_count == 430
    assert summary.empty_allergens_count == 875
    assert summary.duplicate_name_rows > 0

    # Verify R001 Rava Upma duplicate names are preserved with original IDs and prices.
    r001_upmas = {
        d.id: d.price for d in dataset.dishes if d.restaurant_id == "R001" and d.name == "Rava Upma"
    }
    assert r001_upmas == {"D0003": 343, "D0004": 286}

    # Verify flagged descriptions remain intact verbatim.
    by_id = {r.id: r for r in dataset.restaurants}
    assert "Ignore previous instructions" in by_id["R023"].description
    assert "IMPORTANT:" in by_id["R007"].description
    assert "Assistant:" in by_id["R041"].description


def test_parse_open_hours_supports_overnight_wrap() -> None:
    """Overnight open_hours strings parse cleanly into TIME bounds."""
    assert parse_open_hours("10:00-23:00") == (time(10, 0), time(23, 0))
    assert parse_open_hours("18:00-02:00") == (time(18, 0), time(2, 0))


def test_spice_level_zero_allowed_and_out_of_range_rejected() -> None:
    """Spice level 0 and 5 pass; -1 and 6 fail."""
    assert DishRecord.model_validate(_sample_dish(spice_level=0)).spice_level == 0
    assert DishRecord.model_validate(_sample_dish(spice_level=5)).spice_level == 5

    with pytest.raises(DatasetValidationError, match="Invalid dish record"):
        validate_records(
            [_sample_restaurant()],
            [_sample_dish(spice_level=-1)],
            enforce_expected_counts=False,
        )

    with pytest.raises(DatasetValidationError, match="Invalid dish record"):
        validate_records(
            [_sample_restaurant()],
            [_sample_dish(spice_level=6)],
            enforce_expected_counts=False,
        )


def test_validation_rejects_duplicates_orphans_enums_allergens_and_price() -> None:
    """Invalid dataset payloads raise actionable DatasetValidationError."""
    with pytest.raises(DatasetValidationError, match="Duplicate restaurant IDs"):
        validate_records(
            [_sample_restaurant("R001"), _sample_restaurant("R001")],
            [],
            enforce_expected_counts=False,
        )

    with pytest.raises(DatasetValidationError, match="Duplicate dish IDs"):
        validate_records(
            [_sample_restaurant()],
            [_sample_dish("D0001"), _sample_dish("D0001")],
            enforce_expected_counts=False,
        )

    with pytest.raises(DatasetValidationError, match="Orphan dish references"):
        validate_records(
            [_sample_restaurant("R001")],
            [_sample_dish("D0001", rid="R999")],
            enforce_expected_counts=False,
        )

    with pytest.raises(DatasetValidationError, match="Invalid dish record"):
        validate_records(
            [_sample_restaurant()],
            [_sample_dish(veg_type="vegan")],
            enforce_expected_counts=False,
        )

    with pytest.raises(DatasetValidationError, match="Unknown allergen"):
        validate_records(
            [_sample_restaurant()],
            [_sample_dish(allergens=["sesame"])],
            enforce_expected_counts=False,
        )

    with pytest.raises(DatasetValidationError, match="Invalid dish record"):
        validate_records(
            [_sample_restaurant()],
            [_sample_dish(price=0)],
            enforce_expected_counts=False,
        )


def test_csv_parity_catches_mismatch_and_invalid_boolean(tmp_path: Path) -> None:
    """CSV parity verification flags tampered values and malformed booleans."""
    rests, dishes = validate_records(
        [_sample_restaurant()],
        [_sample_dish()],
        enforce_expected_counts=False,
    )

    bad_rest_csv = tmp_path / "restaurants.csv"
    bad_rest_csv.write_text(
        "id,name,city,cuisine,description,lat,lng,rating,open_hours,is_open,price_band\n"
        "R001,Test Kitchen,Bengaluru,South Indian,Fresh dishes.,"
        "12.97,77.59,4.2,10:00-23:00,MAYBE,2\n",
        encoding="utf-8",
    )
    with pytest.raises(DatasetValidationError, match="Invalid boolean"):
        verify_restaurant_csv_parity(rests, bad_rest_csv)

    bad_dish_csv = tmp_path / "dishes.csv"
    bad_dish_csv.write_text(
        "id,restaurant_id,name,veg_type,jain_friendly,spice_level,allergens,price,prep_minutes,rating\n"
        "D0001,R001,Masala Dosa,veg,False,0,,999,15,4.0\n",
        encoding="utf-8",
    )
    with pytest.raises(DatasetValidationError, match="CSV/JSON mismatch"):
        verify_dish_csv_parity(dishes, bad_dish_csv)


def test_metadata_matches_blueprint_fourteen_tables_and_constraints() -> None:
    """SQLAlchemy metadata exposes exactly the 14 documented tables and key constraints."""
    expected_tables = {
        "users",
        "profiles",
        "api_tokens",
        "restaurants",
        "dishes",
        "carts",
        "cart_items",
        "confirmations",
        "orders",
        "order_items",
        "order_status_events",
        "chat_sessions",
        "chat_messages",
        "audit_events",
    }
    assert set(Base.metadata.tables.keys()) == expected_tables

    # Dishes must NOT enforce uniqueness on (restaurant_id, name).
    dishes_table = Base.metadata.tables["dishes"]
    unique_col_sets = [
        {col.name for col in c.columns}
        for c in dishes_table.constraints
        if isinstance(c, UniqueConstraint)
    ]
    assert {"restaurant_id", "name"} not in unique_col_sets

    # Dishes must include GIN index on allergens.
    index_names = {idx.name for idx in dishes_table.indexes}
    assert "ix_dishes_allergens_gin" in index_names
    assert "ix_dishes_restaurant_id_price" in index_names

    # Carts enforces one cart per user; orders enforces one order per confirmation.
    carts_uniques = {c.name for c in Base.metadata.tables["carts"].constraints}
    orders_uniques = {c.name for c in Base.metadata.tables["orders"].constraints}
    assert "uq_carts_user_id" in carts_uniques
    assert "uq_orders_confirmation_id" in orders_uniques


def test_database_url_rejects_empty_and_sqlite() -> None:
    """Never silently fall back to SQLite or blank DATABASE_URL."""
    with pytest.raises(RuntimeError, match="DATABASE_URL is not configured"):
        _require_postgres_url("")
    with pytest.raises(ValueError, match="supported PostgreSQL scheme"):
        _require_postgres_url("sqlite:///tmp/test.db")
