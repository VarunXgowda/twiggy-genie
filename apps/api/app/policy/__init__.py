"""Pure deterministic food-safety and ETA policy package (zero I/O)."""

from app.policy.eta import (
    CartEtaEstimate,
    EtaEstimate,
    compute_cart_eta,
    compute_dish_eta,
    haversine_km,
)
from app.policy.rules import (
    ALLERGEN_UNDECLARED_WARNING,
    CANONICAL_ALLERGENS,
    DIET_ALLOWED_VEG_TYPES,
    EffectiveConstraints,
    PolicyDecision,
    build_effective_constraints,
    evaluate_dish_policy,
)

__all__ = [
    "ALLERGEN_UNDECLARED_WARNING",
    "CANONICAL_ALLERGENS",
    "DIET_ALLOWED_VEG_TYPES",
    "CartEtaEstimate",
    "EffectiveConstraints",
    "EtaEstimate",
    "PolicyDecision",
    "build_effective_constraints",
    "compute_cart_eta",
    "compute_dish_eta",
    "evaluate_dish_policy",
    "haversine_km",
]
