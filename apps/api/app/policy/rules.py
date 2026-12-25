"""Pure deterministic diet, allergen, and restaurant-open policy engine (zero I/O).

Blueprint Sections 3.9, 7.3, and 11: this module imports nothing from db, api,
or services so every safety invariant can be property-tested directly.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

DIET_ALLOWED_VEG_TYPES: dict[str, frozenset[str]] = {
    "veg": frozenset({"veg"}),
    "jain": frozenset({"veg"}),
    "eggetarian": frozenset({"veg", "egg"}),
    "nonveg": frozenset({"veg", "egg", "nonveg"}),
}

CANONICAL_ALLERGENS: frozenset[str] = frozenset(
    {
        "dairy",
        "egg",
        "gluten",
        "peanut",
        "shellfish",
        "soy",
        "tree_nut",
    }
)

ALLERGEN_UNDECLARED_WARNING = (
    "No allergens are declared for this dish; absence of undeclared allergens is not guaranteed."
)


@dataclass(frozen=True)
class EffectiveConstraints:
    """Tighten-only effective diet and allergen constraints for policy evaluation."""

    allowed_veg_types: frozenset[str]
    require_jain: bool
    allergens: frozenset[str]
    unknown_allergens: tuple[str, ...]
    profile_diet: str
    diet_override: str | None = None


@dataclass(frozen=True)
class PolicyDecision:
    """Structured result returned by evaluate_dish_policy."""

    allowed: bool
    code: str | None = None
    message: str | None = None
    details: dict[str, Any] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()


def build_effective_constraints(
    *,
    profile_diet: str,
    profile_allergens: Iterable[str],
    extra_allergens: Iterable[str] = (),
    diet_override: str | None = None,
) -> EffectiveConstraints:
    """Combine profile and session/request restrictions (tighten only, never loosen)."""
    if profile_diet not in DIET_ALLOWED_VEG_TYPES:
        raise ValueError(f"Unsupported profile diet: {profile_diet!r}")

    allowed_veg = DIET_ALLOWED_VEG_TYPES[profile_diet]
    require_jain = profile_diet == "jain"

    if diet_override is not None:
        if diet_override not in DIET_ALLOWED_VEG_TYPES:
            raise ValueError(f"Unsupported diet override: {diet_override!r}")
        # Intersection mathematically guarantees an override can only narrow options.
        allowed_veg = allowed_veg & DIET_ALLOWED_VEG_TYPES[diet_override]
        require_jain = require_jain or diet_override == "jain"

    combined_allergens: set[str] = set()
    for raw in (*profile_allergens, *extra_allergens):
        cleaned = raw.strip().lower()
        if cleaned:
            combined_allergens.add(cleaned)

    unknown = tuple(sorted(combined_allergens - CANONICAL_ALLERGENS))
    return EffectiveConstraints(
        allowed_veg_types=allowed_veg,
        require_jain=require_jain,
        allergens=frozenset(combined_allergens),
        unknown_allergens=unknown,
        profile_diet=profile_diet,
        diet_override=diet_override,
    )


def evaluate_dish_policy(
    *,
    dish_id: str,
    veg_type: str,
    jain_friendly: bool,
    allergens: Sequence[str] | None,
    restaurant_is_open: bool,
    constraints: EffectiveConstraints,
    check_open: bool = True,
) -> PolicyDecision:
    """Evaluate open status, diet, unknown allergen fail-closed (D5), and allergen overlap."""
    if check_open and not restaurant_is_open:
        return PolicyDecision(
            allowed=False,
            code="RESTAURANT_CLOSED",
            message=f"The restaurant serving {dish_id} is currently closed.",
            details={"dish_id": dish_id},
        )

    if veg_type not in constraints.allowed_veg_types:
        return PolicyDecision(
            allowed=False,
            code="DIET_BLOCKED",
            message=f"{dish_id} ({veg_type}) conflicts with your dietary preference.",
            details={
                "dish_id": dish_id,
                "veg_type": veg_type,
                "profile_diet": constraints.profile_diet,
                "diet_override": constraints.diet_override,
            },
        )

    if constraints.require_jain and not jain_friendly:
        return PolicyDecision(
            allowed=False,
            code="DIET_BLOCKED",
            message=f"{dish_id} is not marked Jain-friendly.",
            details={
                "dish_id": dish_id,
                "jain_friendly": False,
                "profile_diet": constraints.profile_diet,
            },
        )

    # Blueprint D5: fail closed when user declares an allergen outside the 7 canonical types.
    if constraints.unknown_allergens:
        unknown_list = list(constraints.unknown_allergens)
        return PolicyDecision(
            allowed=False,
            code="ALLERGEN_UNVERIFIABLE",
            message=(
                f"Cannot verify whether {dish_id} is free of undeclared allergen(s): "
                f"{', '.join(unknown_list)}."
            ),
            details={"dish_id": dish_id, "unknown_allergens": unknown_list},
        )

    # Missing allergen metadata is unverifiable whenever the user has any declared allergy.
    if allergens is None:
        if constraints.allergens:
            return PolicyDecision(
                allowed=False,
                code="ALLERGEN_UNVERIFIABLE",
                message=f"Allergen information is missing for {dish_id}.",
                details={"dish_id": dish_id, "reason": "missing_metadata"},
            )
        return PolicyDecision(allowed=True, warnings=(ALLERGEN_UNDECLARED_WARNING,))

    dish_allergen_set = {a.strip().lower() for a in allergens if a.strip()}
    blocked = set(dish_allergen_set & constraints.allergens)

    # Blueprint Section 11: egg allergy also blocks dishes with veg_type == 'egg'.
    if "egg" in constraints.allergens and veg_type == "egg":
        blocked.add("egg")

    if blocked:
        blocked_sorted = sorted(blocked)
        return PolicyDecision(
            allowed=False,
            code="ALLERGEN_BLOCKED",
            message=(
                f"{dish_id} contains {', '.join(blocked_sorted)}, which is on your allergen list."
            ),
            details={"dish_id": dish_id, "allergens": blocked_sorted},
        )

    warnings: tuple[str, ...] = ()
    if not dish_allergen_set and constraints.allergens:
        warnings = (ALLERGEN_UNDECLARED_WARNING,)

    return PolicyDecision(allowed=True, warnings=warnings)
