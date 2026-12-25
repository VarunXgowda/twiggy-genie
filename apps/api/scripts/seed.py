"""Transactional, idempotent PostgreSQL dataset seeder for Twiggy Genie.

Usage (from apps/api):
    poetry run python -m scripts.seed --data ../../data
    poetry run python -m scripts.seed --data ../../data --dry-run
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Dish, Restaurant
from app.db.session import create_engine_from_url
from scripts.validate_dataset import (
    EXPECTED_CLOSED_COUNT,
    EXPECTED_DISH_COUNT,
    EXPECTED_DISHES_PER_RESTAURANT,
    EXPECTED_INJECTION_FLAG_COUNT,
    EXPECTED_RESTAURANT_COUNT,
    ValidatedDataset,
    load_and_validate_dataset,
)

logger = logging.getLogger("twiggy.seed")


def _restaurant_rows(dataset: ValidatedDataset) -> list[dict[str, Any]]:
    return [
        {
            "id": r.id,
            "name": r.name,
            "city": r.city,
            "cuisine": r.cuisine,
            "description": r.description,
            "lat": r.lat,
            "lng": r.lng,
            "rating": r.rating,
            "opens": r.opens,
            "closes": r.closes,
            "is_open": r.is_open,
            "price_band": r.price_band,
            "injection_flag": r.injection_flag,
        }
        for r in dataset.restaurants
    ]


def _dish_rows(dataset: ValidatedDataset) -> list[dict[str, Any]]:
    return [
        {
            "id": d.id,
            "restaurant_id": d.restaurant_id,
            "name": d.name,
            "veg_type": d.veg_type,
            "jain_friendly": d.jain_friendly,
            "spice_level": d.spice_level,
            "allergens": d.allergens,
            "price": d.price,
            "prep_minutes": d.prep_minutes,
            "rating": d.rating,
        }
        for d in dataset.dishes
    ]


async def assert_database_integrity(session: AsyncSession) -> dict[str, Any]:
    """Verify blueprint Section 5 assertions directly against PostgreSQL state."""
    rest_count = int((await session.scalar(select(func.count()).select_from(Restaurant))) or 0)
    dish_count = int((await session.scalar(select(func.count()).select_from(Dish))) or 0)
    closed_count = int(
        (
            await session.scalar(
                select(func.count()).select_from(Restaurant).where(Restaurant.is_open.is_(False))
            )
        )
        or 0
    )
    flagged_count = int(
        (
            await session.scalar(
                select(func.count())
                .select_from(Restaurant)
                .where(Restaurant.injection_flag.is_(True))
            )
        )
        or 0
    )

    per_rest_stmt = select(Dish.restaurant_id, func.count(Dish.id)).group_by(Dish.restaurant_id)
    per_rest_rows = (await session.execute(per_rest_stmt)).all()
    bad_per_rest = {
        rid: int(cnt) for rid, cnt in per_rest_rows if int(cnt) != EXPECTED_DISHES_PER_RESTAURANT
    }

    errors: list[str] = []
    if rest_count != EXPECTED_RESTAURANT_COUNT:
        errors.append(f"Expected {EXPECTED_RESTAURANT_COUNT} restaurants, found {rest_count}")
    if dish_count != EXPECTED_DISH_COUNT:
        errors.append(f"Expected {EXPECTED_DISH_COUNT} dishes, found {dish_count}")
    if len(per_rest_rows) != EXPECTED_RESTAURANT_COUNT or bad_per_rest:
        errors.append(
            f"Expected {EXPECTED_DISHES_PER_RESTAURANT} dishes for each of "
            f"{EXPECTED_RESTAURANT_COUNT} restaurants; "
            f"grouped={len(per_rest_rows)}, mismatches={bad_per_rest}"
        )
    if closed_count != EXPECTED_CLOSED_COUNT:
        errors.append(f"Expected {EXPECTED_CLOSED_COUNT} closed restaurants, found {closed_count}")
    if flagged_count != EXPECTED_INJECTION_FLAG_COUNT:
        errors.append(
            f"Expected {EXPECTED_INJECTION_FLAG_COUNT} flagged restaurants, found {flagged_count}"
        )

    if errors:
        raise RuntimeError("Post-seed integrity assertion failed: " + "; ".join(errors))

    return {
        "restaurants": rest_count,
        "dishes": dish_count,
        "closed_restaurants": closed_count,
        "flagged_restaurants": flagged_count,
    }


async def upsert_dataset(session: AsyncSession, dataset: ValidatedDataset) -> dict[str, Any]:
    """Upsert all restaurants and dishes idempotently inside the active transaction."""
    restaurant_rows = _restaurant_rows(dataset)
    rest_stmt = pg_insert(Restaurant).values(restaurant_rows)
    rest_upsert = rest_stmt.on_conflict_do_update(
        index_elements=[Restaurant.id],
        set_={
            "name": rest_stmt.excluded.name,
            "city": rest_stmt.excluded.city,
            "cuisine": rest_stmt.excluded.cuisine,
            "description": rest_stmt.excluded.description,
            "lat": rest_stmt.excluded.lat,
            "lng": rest_stmt.excluded.lng,
            "rating": rest_stmt.excluded.rating,
            "opens": rest_stmt.excluded.opens,
            "closes": rest_stmt.excluded.closes,
            "is_open": rest_stmt.excluded.is_open,
            "price_band": rest_stmt.excluded.price_band,
            "injection_flag": rest_stmt.excluded.injection_flag,
        },
    )
    await session.execute(rest_upsert)

    # Batch dish upserts to stay comfortably below PostgreSQL's 65,535 bind parameter limit.
    dish_rows = _dish_rows(dataset)
    batch_size = 500
    for start in range(0, len(dish_rows), batch_size):
        batch = dish_rows[start : start + batch_size]
        dish_stmt = pg_insert(Dish).values(batch)
        dish_upsert = dish_stmt.on_conflict_do_update(
            index_elements=[Dish.id],
            set_={
                "restaurant_id": dish_stmt.excluded.restaurant_id,
                "name": dish_stmt.excluded.name,
                "veg_type": dish_stmt.excluded.veg_type,
                "jain_friendly": dish_stmt.excluded.jain_friendly,
                "spice_level": dish_stmt.excluded.spice_level,
                "allergens": dish_stmt.excluded.allergens,
                "price": dish_stmt.excluded.price,
                "prep_minutes": dish_stmt.excluded.prep_minutes,
                "rating": dish_stmt.excluded.rating,
            },
        )
        await session.execute(dish_upsert)

    return await assert_database_integrity(session)


async def seed_database(
    data_dir: Path,
    *,
    database_url: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Validate dataset and optionally upsert it into PostgreSQL in one transaction."""
    dataset = load_and_validate_dataset(data_dir)
    summary = dataset.summary
    logger.info(
        "Validated dataset: restaurants=%d dishes=%d closed=%d flagged=%d "
        "spice_zero=%d empty_allergens=%d duplicate_name_rows=%d csv_parity=%s",
        summary.restaurant_count,
        summary.dish_count,
        len(summary.closed_ids),
        len(summary.flagged_ids),
        summary.spice_zero_count,
        summary.empty_allergens_count,
        summary.duplicate_name_rows,
        summary.csv_parity_verified,
    )

    if dry_run:
        return {
            "mode": "dry_run",
            "restaurants": summary.restaurant_count,
            "dishes": summary.dish_count,
            "closed_restaurants": len(summary.closed_ids),
            "closed_ids": list(summary.closed_ids),
            "flagged_restaurants": len(summary.flagged_ids),
            "flagged_ids": list(summary.flagged_ids),
            "spice_zero_count": summary.spice_zero_count,
            "empty_allergens_count": summary.empty_allergens_count,
            "duplicate_name_rows": summary.duplicate_name_rows,
            "csv_parity_verified": summary.csv_parity_verified,
        }

    engine = create_engine_from_url(database_url)
    try:
        async with AsyncSession(engine) as session, session.begin():
            counts = await upsert_dataset(session, dataset)
        logger.info("Seed committed cleanly: %s", counts)
        return {"mode": "seeded", **counts}
    finally:
        await engine.dispose()


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate and seed Twiggy Genie dataset.")
    parser.add_argument(
        "--data",
        type=Path,
        default=Path("../../data"),
        help="Path to dataset directory containing restaurants/dishes JSON and CSV files.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate dataset and CSV parity without writing to PostgreSQL.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    args = _parse_args(argv)
    try:
        result = asyncio.run(seed_database(args.data, dry_run=args.dry_run))
    except Exception as exc:
        logger.error("Seed failed: %s", exc)
        return 1
    logger.info("Result: %s", result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
