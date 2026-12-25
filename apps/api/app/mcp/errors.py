"""Structured MCP error responses conforming to blueprint Section 8.1."""

from __future__ import annotations

import json
from typing import Any

from mcp.types import CallToolResult, TextContent

from app.errors import AppError

NEXT_STEPS: dict[str, str] = {
    "UNAUTHENTICATED": "Provide a valid, unexpired Authorization: Bearer token.",
    "VALIDATION_ERROR": "Fix the invalid tool argument and retry.",
    "NOT_FOUND": "Verify the identifier and retry with a valid resource ID.",
    "RESTAURANT_CLOSED": "Choose an open restaurant using search_restaurants.",
    "ALLERGEN_BLOCKED": "Choose a safe dish that excludes your declared allergens.",
    "DIET_BLOCKED": "Choose a dish that matches your dietary preference.",
    "ALLERGEN_UNVERIFIABLE": (
        "Do not add this dish; explain that the declared allergen cannot be verified "
        "from the catalogue."
    ),
    "CART_RESTAURANT_CONFLICT": (
        "Ask the user whether to replace the cart, then retry with replace_cart=true."
    ),
    "CART_EMPTY": "Add at least one safe dish using add_to_cart before previewing.",
    "BUDGET_EXCEEDED": (
        "Tell the user the total exceeds the budget cap and ask whether to remove items "
        "or supply a higher max_total."
    ),
    "CONFIRMATION_INVALID": "Call preview_order to generate a fresh confirmation_id.",
    "CONFIRMATION_EXPIRED": "Call preview_order again to get a new 10-minute confirmation_id.",
    "CONFIRMATION_USED": "Track the existing order_id returned in details.",
    "CART_CHANGED": "Call preview_order again so the user can review the updated cart.",
    "PRICE_CHANGED": "Call preview_order again so the user sees the updated prices.",
    "HIGH_VALUE_CONFIRMATION_REQUIRED": (
        "The total exceeds Rs 2,000. Show the amount and ask the user a second time, "
        "then call place_order with confirm_high_value=true."
    ),
    "NOT_CANCELLABLE": "Inform the user that the order can no longer be cancelled.",
    "INTERNAL_ERROR": "Retry briefly or contact support if the problem persists.",
}


def ok_result(payload: dict[str, Any], summary: str) -> CallToolResult:
    """Return structured MCP tool output with summary and full JSON text for client compat."""
    serialized = json.dumps(payload, ensure_ascii=False, default=str)
    text = f"{summary}\n{serialized}" if summary else serialized
    return CallToolResult(
        content=[TextContent(type="text", text=text)],
        structured_content=payload,
        is_error=False,
    )


def error_result(err: AppError) -> CallToolResult:
    """Convert an AppError into a structured MCP isError=true result."""
    payload: dict[str, Any] = {
        "code": err.code,
        "message": err.message,
        "details": err.details,
        "next_step": NEXT_STEPS.get(err.code, "Review the error message and adjust the request."),
    }
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(payload))],
        structured_content=payload,
        is_error=True,
    )


def unexpected_error_result() -> CallToolResult:
    """Return a safe generic internal error without leaking traces, SQL, or secrets."""
    return error_result(
        AppError(
            code="INTERNAL_ERROR",
            message="An unexpected server error occurred.",
            status_code=500,
        )
    )
