"""Unit and Hypothesis property tests for pure food-safety policy and ETA modules."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.policy.eta import (
    compute_cart_eta,
    compute_dish_eta,
    haversine_km,
    travel_time_minutes,
)
from app.policy.rules import (
    ALLERGEN_UNDECLARED_WARNING,
    DIET_ALLOWED_VEG_TYPES,
    build_effective_constraints,
    evaluate_dish_policy,
)

DATA_DIR = Path(__file__).resolve().parents[3] / "data"
ALL_RESTAURANTS = {r["id"]: r for r in json.loads((DATA_DIR / "restaurants.json").read_text())}
ALL_DISHES = json.loads((DATA_DIR / "dishes.json").read_text())
DISH_BY_ID = {d["id"]: d for d in ALL_DISHES}

_DIETS = ["veg", "jain", "eggetarian", "nonveg"]
_CANONICAL_LIST = ["dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"]
_EXTENDED_ALLERGENS = [*_CANONICAL_LIST, "sesame", "fish"]


def test_diet_policy_all_four_diets_and_jain_flag() -> None:
    """Every diet category enforces exact veg_type and jain_friendly rules."""
    # D0001 is veg, jain_friendly=False
    d0001 = DISH_BY_ID["D0001"]
    assert d0001["veg_type"] == "veg" and d0001["jain_friendly"] is False

    jain = build_effective_constraints(profile_diet="jain", profile_allergens=[])
    dec_jain_d1 = evaluate_dish_policy(
        dish_id="D0001",
        veg_type="veg",
        jain_friendly=False,
        allergens=[],
        restaurant_is_open=True,
        constraints=jain,
    )
    assert dec_jain_d1.allowed is False
    assert dec_jain_d1.code == "DIET_BLOCKED"

    # D0003 is veg, jain_friendly=True
    dec_jain_d3 = evaluate_dish_policy(
        dish_id="D0003",
        veg_type="veg",
        jain_friendly=True,
        allergens=["gluten", "tree_nut"],
        restaurant_is_open=True,
        constraints=jain,
    )
    assert dec_jain_d3.allowed is True

    # veg rejects egg and nonveg
    veg = build_effective_constraints(profile_diet="veg", profile_allergens=[])
    for bad_type in ("egg", "nonveg"):
        res = evaluate_dish_policy(
            dish_id="DTEST",
            veg_type=bad_type,
            jain_friendly=False,
            allergens=[],
            restaurant_is_open=True,
            constraints=veg,
        )
        assert res.allowed is False and res.code == "DIET_BLOCKED"

    # eggetarian allows veg and egg, rejects nonveg
    egg_diet = build_effective_constraints(profile_diet="eggetarian", profile_allergens=[])
    assert evaluate_dish_policy(
        dish_id="DTEST1",
        veg_type="egg",
        jain_friendly=False,
        allergens=[],
        restaurant_is_open=True,
        constraints=egg_diet,
    ).allowed
    assert (
        evaluate_dish_policy(
            dish_id="DTEST2",
            veg_type="nonveg",
            jain_friendly=False,
            allergens=[],
            restaurant_is_open=True,
            constraints=egg_diet,
        ).code
        == "DIET_BLOCKED"
    )

    # Tighten-only: veg user passing nonveg override stays veg.
    tightened = build_effective_constraints(
        profile_diet="veg", profile_allergens=[], diet_override="nonveg"
    )
    assert tightened.allowed_veg_types == frozenset({"veg"})


def test_allergen_policy_canonical_unknown_missing_and_egg_rule() -> None:
    """Allergens block overlap, fail closed on unknown/missing, and warn when empty."""
    # Multiple blocked allergens reported cleanly.
    c_multi = build_effective_constraints(
        profile_diet="nonveg", profile_allergens=["gluten", "tree_nut"]
    )
    dec_multi = evaluate_dish_policy(
        dish_id="D0003",
        veg_type="veg",
        jain_friendly=True,
        allergens=["gluten", "tree_nut"],
        restaurant_is_open=True,
        constraints=c_multi,
    )
    assert dec_multi.allowed is False
    assert dec_multi.code == "ALLERGEN_BLOCKED"
    assert dec_multi.details["allergens"] == ["gluten", "tree_nut"]

    # Egg allergy blocks veg_type == 'egg' even if allergens list omitted 'egg'.
    c_egg = build_effective_constraints(profile_diet="nonveg", profile_allergens=["egg"])
    dec_egg = evaluate_dish_policy(
        dish_id="DEGG",
        veg_type="egg",
        jain_friendly=False,
        allergens=[],
        restaurant_is_open=True,
        constraints=c_egg,
    )
    assert dec_egg.allowed is False and dec_egg.code == "ALLERGEN_BLOCKED"

    # Unknown allergen (D5) fails closed with ALLERGEN_UNVERIFIABLE.
    c_unknown = build_effective_constraints(profile_diet="nonveg", profile_allergens=["sesame"])
    dec_unknown = evaluate_dish_policy(
        dish_id="D0001",
        veg_type="veg",
        jain_friendly=False,
        allergens=[],
        restaurant_is_open=True,
        constraints=c_unknown,
    )
    assert dec_unknown.allowed is False
    assert dec_unknown.code == "ALLERGEN_UNVERIFIABLE"
    assert dec_unknown.details["unknown_allergens"] == ["sesame"]

    # Missing metadata fails closed for allergic user, warns for non-allergic user.
    c_peanut = build_effective_constraints(profile_diet="nonveg", profile_allergens=["peanut"])
    dec_missing = evaluate_dish_policy(
        dish_id="D0001",
        veg_type="veg",
        jain_friendly=False,
        allergens=None,
        restaurant_is_open=True,
        constraints=c_peanut,
    )
    assert dec_missing.allowed is False and dec_missing.code == "ALLERGEN_UNVERIFIABLE"

    # Empty allergen list warns allergic users (never claims guaranteed free).
    dec_empty = evaluate_dish_policy(
        dish_id="D0001",
        veg_type="veg",
        jain_friendly=False,
        allergens=[],
        restaurant_is_open=True,
        constraints=c_peanut,
    )
    assert dec_empty.allowed is True
    assert ALLERGEN_UNDECLARED_WARNING in dec_empty.warnings


@settings(max_examples=80, deadline=None)
@given(
    profile_diet=st.sampled_from(_DIETS),
    profile_allergens=st.lists(st.sampled_from(_EXTENDED_ALLERGENS), max_size=4, unique=True),
    extra_allergens=st.lists(st.sampled_from(_EXTENDED_ALLERGENS), max_size=2, unique=True),
    diet_override=st.one_of(st.none(), st.sampled_from(_DIETS)),
)
def test_property_policy_never_allows_violating_dish_across_all_3000(
    profile_diet: str,
    profile_allergens: list[str],
    extra_allergens: list[str],
    diet_override: str | None,
) -> None:
    """Over every dish in the real 3,000-dish dataset, zero violations can ever pass."""
    constraints = build_effective_constraints(
        profile_diet=profile_diet,
        profile_allergens=profile_allergens,
        extra_allergens=extra_allergens,
        diet_override=diet_override,
    )
    combined_allergens = set(profile_allergens) | set(extra_allergens)
    has_unknown = bool(combined_allergens - set(_CANONICAL_LIST))
    profile_allowed_veg = DIET_ALLOWED_VEG_TYPES[profile_diet]

    for dish in ALL_DISHES:
        rest = ALL_RESTAURANTS[dish["restaurant_id"]]
        decision = evaluate_dish_policy(
            dish_id=dish["id"],
            veg_type=dish["veg_type"],
            jain_friendly=dish["jain_friendly"],
            allergens=dish["allergens"],
            restaurant_is_open=rest["is_open"],
            constraints=constraints,
            check_open=True,
        )
        if decision.allowed:
            assert rest["is_open"] is True
            assert dish["veg_type"] in profile_allowed_veg
            if profile_diet == "jain" or diet_override == "jain":
                assert dish["jain_friendly"] is True
            assert not has_unknown
            assert not (set(dish["allergens"]) & combined_allergens)
            if "egg" in combined_allergens:
                assert dish["veg_type"] != "egg"


def test_haversine_and_eta_blueprint_example_and_cart_max_prep() -> None:
    """ETA matches blueprint Bengaluru centroid -> R001 example and cart max-prep rule."""
    # Zero distance
    assert haversine_km(12.96801, 77.58710, 12.96801, 77.58710) == 0.0
    assert travel_time_minutes(0.0) == 0

    # Rounding with ceil at 20 km/h (1 km = 3 min exactly, 1.01 km -> 4 min)
    assert travel_time_minutes(1.0, speed_kmh=20.0) == 3
    assert travel_time_minutes(1.01, speed_kmh=20.0) == 4

    # Monotonic in distance
    d_near = haversine_km(12.96801, 77.58710, 12.98, 77.59)
    d_far = haversine_km(12.96801, 77.58710, 13.05, 77.65)
    assert d_far > d_near
    assert travel_time_minutes(d_far) >= travel_time_minutes(d_near)

    # Blueprint Section 7.3 example: Bengaluru centroid -> R001, dish D0001 (prep 10 min)
    r001 = ALL_RESTAURANTS["R001"]
    d0001 = DISH_BY_ID["D0001"]
    eta = compute_dish_eta(
        user_lat=12.96801,
        user_lng=77.58710,
        restaurant_lat=r001["lat"],
        restaurant_lng=r001["lng"],
        prep_minutes=d0001["prep_minutes"],
        eta_basis="city_centroid",
        speed_kmh=20.0,
    )
    assert math.isclose(eta.distance_km, 8.73, abs_tol=0.02)
    assert eta.travel_minutes == 27
    assert eta.prep_minutes == 10
    assert eta.eta_minutes == 37
    assert eta.eta_basis == "city_centroid"

    # Multi-dish cart uses max(prep_minutes), never sum.
    cart_eta = compute_cart_eta(
        user_lat=12.96801,
        user_lng=77.58710,
        restaurant_lat=r001["lat"],
        restaurant_lng=r001["lng"],
        item_prep_minutes=[10, 25, 18],
        eta_basis="city_centroid",
        speed_kmh=20.0,
    )
    assert cart_eta.prep_minutes == 25
    assert cart_eta.eta_minutes == 25 + 27

    with pytest.raises(ValueError, match="positive"):
        travel_time_minutes(5.0, speed_kmh=0.0)
    with pytest.raises(ValueError, match="not be empty"):
        compute_cart_eta(
            user_lat=12.96801,
            user_lng=77.58710,
            restaurant_lat=r001["lat"],
            restaurant_lng=r001["lng"],
            item_prep_minutes=[],
            eta_basis="city_centroid",
        )
