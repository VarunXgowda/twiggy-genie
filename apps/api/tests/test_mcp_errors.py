"""Unit tests for MCP response helpers (`ok_result`, `error_result`, `unexpected_error_result`)."""

from __future__ import annotations

import json
from datetime import UTC, datetime

from mcp.types import CallToolResult, TextContent

from app.errors import AppError
from app.mcp.errors import error_result, ok_result, unexpected_error_result


def _first_text(result: CallToolResult) -> str:
    assert len(result.content) == 1
    block = result.content[0]
    assert isinstance(block, TextContent)
    return block.text


def test_ok_result_includes_summary_and_full_json_payload() -> None:
    payload = {
        "results": [
            {
                "restaurant": {
                    "restaurant_id": "R001",
                    "name": "Dakshin Spice",
                    "city": "Bengaluru",
                    "cuisine": "Hyderabadi Biryani",
                    "rating": 4.6,
                },
                "dishes": [
                    {
                        "dish_id": "D0001",
                        "name": "Hyderabadi Dum Biryani",
                        "price": 320,
                    }
                ],
            }
        ],
        "excluded_counts": {"diet": 2, "allergen": 1},
    }
    summary = "Found 1 matching restaurant(s)."

    result = ok_result(payload, summary)

    assert result.is_error is False
    assert result.structured_content == payload
    text = _first_text(result)

    head, body = text.split("\n", 1)
    assert head == summary
    assert json.loads(body) == payload


def test_ok_result_preserves_unicode_and_handles_empty_summary() -> None:
    payload = {
        "note": "Total ₹343 — Café Biryani",
        "restaurant_id": "R007",
    }

    result = ok_result(payload, "Preview ready (₹343).")
    text = _first_text(result)
    assert "₹343" in text
    assert "Café Biryani" in text
    assert "\\u20b9" not in text
    assert "\\u00e9" not in text
    assert result.structured_content == payload

    head, body = text.split("\n", 1)
    assert head == "Preview ready (₹343)."
    assert json.loads(body) == payload

    no_summary = ok_result(payload, "")
    assert no_summary.is_error is False
    assert no_summary.structured_content == payload
    assert json.loads(_first_text(no_summary)) == payload


def test_ok_result_safely_serializes_non_json_values() -> None:
    ts = datetime(2026, 12, 25, 9, 0, tzinfo=UTC)
    payload = {"confirmation_id": "cnf_abc", "expires_at": ts}

    result = ok_result(payload, "Preview ready.")
    assert result.is_error is False
    assert result.structured_content == payload

    head, body = _first_text(result).split("\n", 1)
    assert head == "Preview ready."
    assert json.loads(body) == {"confirmation_id": "cnf_abc", "expires_at": str(ts)}


def test_error_result_and_unexpected_error_result_unchanged() -> None:
    err = AppError(
        code="CART_EMPTY",
        message="Your cart is empty.",
        status_code=400,
        details={"items": 0},
    )
    res = error_result(err)

    assert res.is_error is True
    assert res.structured_content == {
        "code": "CART_EMPTY",
        "message": "Your cart is empty.",
        "details": {"items": 0},
        "next_step": "Add at least one safe dish using add_to_cart before previewing.",
    }
    assert json.loads(_first_text(res)) == res.structured_content

    unexpected = unexpected_error_result()
    assert unexpected.is_error is True
    assert unexpected.structured_content is not None
    assert unexpected.structured_content["code"] == "INTERNAL_ERROR"
    assert json.loads(_first_text(unexpected)) == unexpected.structured_content
