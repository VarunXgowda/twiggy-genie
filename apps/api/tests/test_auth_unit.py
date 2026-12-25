"""Unit tests for Phase 2 passwords, tokens, bearer parsing, profile rules, and rate limits."""

from __future__ import annotations

import pytest

from app.auth.dependencies import extract_bearer_token
from app.auth.passwords import hash_password, verify_password
from app.auth.rate_limit import SlidingWindowRateLimiter
from app.auth.tokens import generate_raw_token, hash_token
from app.errors import AppError
from app.services.profile_rules import (
    CITY_CENTROIDS,
    find_unknown_allergens,
    normalize_allergens,
    normalize_city,
    normalize_diet,
    normalize_email,
)


def test_argon2id_hash_and_verify() -> None:
    """Passwords use Argon2id and reject wrong, weak, and oversized values."""
    pw = "StrongPass!123"
    digest = hash_password(pw)

    assert digest.startswith("$argon2id$")
    assert digest != pw
    assert verify_password(pw, digest) is True
    assert verify_password("WrongPass!123", digest) is False
    assert verify_password(pw, None) is False

    with pytest.raises(ValueError, match="at least 8"):
        hash_password("short")
    with pytest.raises(ValueError, match="at most 128"):
        hash_password("x" * 129)


def test_opaque_token_generation_and_sha256_hash() -> None:
    """Generated tokens are prefixed, unique, high-entropy, and SHA-256 hashed."""
    t1 = generate_raw_token()
    t2 = generate_raw_token()
    assert t1.startswith("tg_")
    assert t1 != t2
    assert len(t1) >= 40

    h1 = hash_token(t1)
    assert len(h1) == 64
    assert h1 != t1
    assert h1 == hash_token(t1)
    assert h1 != hash_token(t2)


@pytest.mark.parametrize(
    "header",
    [
        None,
        "",
        "Basic abc123",
        "Bearer",
        "Bearer   ",
        "Bearer tok1 extra",
        "tok_without_scheme",
    ],
)
def test_extract_bearer_token_rejects_malformed_headers(header: str | None) -> None:
    """Missing, non-Bearer, empty, or multi-part headers return 401."""
    with pytest.raises(AppError) as exc_info:
        extract_bearer_token(header)
    assert exc_info.value.status_code == 401
    assert exc_info.value.code == "UNAUTHENTICATED"


def test_extract_bearer_token_accepts_valid_header() -> None:
    """Bearer scheme is accepted case-insensitively per RFC 6750."""
    assert extract_bearer_token("Bearer tg_abc") == "tg_abc"
    assert extract_bearer_token("bearer tg_abc") == "tg_abc"


def test_profile_rules_normalization_and_validation() -> None:
    """Email, city, diet, and allergen rules follow blueprint contracts strictly."""
    assert normalize_email("  Alice@Example.COM ") == "alice@example.com"

    assert normalize_city("bangalore") == ("Bengaluru", *CITY_CENTROIDS["Bengaluru"])
    assert normalize_city("  PUNE ") == ("Pune", *CITY_CENTROIDS["Pune"])
    with pytest.raises(ValueError, match="Unsupported city"):
        normalize_city("Kolkata")

    for diet in ("veg", "jain", "eggetarian", "nonveg"):
        assert normalize_diet(diet.upper()) == diet
    with pytest.raises(ValueError, match="Unsupported diet"):
        normalize_diet("vegan")

    assert normalize_allergens(["nuts", "milk", "wheat", "prawn", "PEANUT"]) == [
        "peanut",
        "tree_nut",
        "dairy",
        "gluten",
        "shellfish",
    ]
    assert normalize_allergens([]) == []

    # Blueprint Section 7.2 / D5: unknown allergens are preserved for policy fail-closed checks.
    mixed = normalize_allergens(["  Sesame ", "fish", "nuts", "SESAME"])
    assert mixed == ["sesame", "fish", "peanut", "tree_nut"]
    assert find_unknown_allergens(mixed) == ["sesame", "fish"]

    # Blank or control-character allergen entries are still rejected.
    with pytest.raises(ValueError, match="non-empty"):
        normalize_allergens(["   "])
    with pytest.raises(ValueError, match="Invalid allergen"):
        normalize_allergens(["bad\x00value"])


def test_all_six_blueprint_city_centroids() -> None:
    """Every dataset city resolves to its exact blueprint centroid."""
    expected = {
        "Bengaluru": (12.96801, 77.58710),
        "Mumbai": (19.05897, 72.87822),
        "Delhi": (28.62248, 77.21457),
        "Hyderabad": (17.38923, 78.48036),
        "Chennai": (13.06893, 80.27467),
        "Pune": (18.51159, 73.87447),
    }
    for city, (lat, lng) in expected.items():
        assert normalize_city(city.lower()) == (city, lat, lng)


def test_sliding_window_rate_limiter() -> None:
    """Rate limiter enforces per-key limits and releases quota after window."""
    limiter = SlidingWindowRateLimiter(max_requests=2, window_seconds=10.0)
    assert limiter.allow("ip:1", now=0.0) is True
    assert limiter.allow("ip:1", now=1.0) is True
    assert limiter.allow("ip:1", now=2.0) is False
    # Separate key is independent.
    assert limiter.allow("ip:2", now=2.0) is True
    # Oldest hit expires at t=10.0.
    assert limiter.allow("ip:1", now=10.1) is True
