"""Strict allowlist SSE serialization, payload sanitization, and safe error messaging.

Security model:
- Every SSE event envelope uses an explicit field allowlist.
- Every MCP tool's `tool_end.data` and `tool_start.args` uses an explicit tool-specific allowlist.
- Unknown fields and unknown tool names fail closed (discarded / `{}`).
- Permitted string values additionally scrub secret-like patterns as defense in depth.
- SSE `error` events emit stable, user-safe messages keyed by code (never raw exception text).
"""

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable
from typing import Any

HEARTBEAT_INTERVAL_SECONDS = 15.0
ORDER_POLL_INTERVAL_SECONDS = 2.0
HEARTBEAT_COMMENT = ": heartbeat\n\n"

SSE_HEADERS: dict[str, str] = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}

EventCallback = Callable[[str, dict[str, Any]], Awaitable[None]]

_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\btg_[A-Za-z0-9_-]{6,}\b"),
    re.compile(r"\bcnf_[A-Za-z0-9_-]{6,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{12,}\b"),
    re.compile(r"\bsk-(?:ant-)?[A-Za-z0-9_-]{10,}\b"),
    re.compile(r"Bearer\s+[A-Za-z0-9._-]+", re.IGNORECASE),
    re.compile(r"postgres(?:ql)?(?:\+asyncpg)?://\S+", re.IGNORECASE),
)

_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u202a-\u202e\u2066-\u2069]+")

# Matches a trailing token (or `Bearer <token>`) that could still grow into one of
# `_SECRET_PATTERNS` when concatenated with the next streamed LLM chunk.
_SECRET_PREFIX_TAIL_RE = re.compile(
    r"(?:^|[\s\"'(=:\[{,;])(bearer\s+[A-Za-z0-9._-]*|[^\s\"'(=:\[{,;]+)$",
    re.IGNORECASE,
)
_SECRET_PREFIX_TARGETS: tuple[str, ...] = (
    "tg_",
    "cnf_",
    "aiza",
    "sk-",
    "bearer",
    "postgres",
)
_MAX_STREAM_BUFFER_CHARS = 128


def _could_start_secret(fragment: str) -> bool:
    low = fragment.lower()
    if low.startswith(("tg_", "cnf_", "aiza", "sk-", "postgres")):
        return True
    if low.startswith("bearer") and (len(low) == 6 or low[6].isspace()):
        return True
    return any(target.startswith(low) for target in _SECRET_PREFIX_TARGETS)


# Stable user-safe error messages — never emit raw provider or internal exception strings.
_SAFE_ERROR_MESSAGES: dict[str, str] = {
    "LLM_RATE_LIMITED": "The assistant is temporarily busy. Please try again shortly.",
    "LLM_TIMEOUT": "The assistant took too long to respond. Please try again.",
    "LLM_AUTH_ERROR": "The assistant service is currently unavailable.",
    "LLM_PROVIDER_ERROR": "The assistant service is temporarily unavailable. Please try again.",
    "LLM_INVALID_RESPONSE": "The assistant returned an unexpected response. Please try again.",
    "LLM_BAD_REQUEST": "The assistant could not process that request. Please rephrase.",
    "MALFORMED_FUNCTION_CALL": "The assistant could not complete that action. Please try again.",
    "TOOL_CALL_LIMIT": (
        "Reached the maximum number of tool calls for this turn. Please tell me how to proceed."
    ),
    "VALIDATION_ERROR": "Could not form a valid request for that action. Please rephrase.",
    "TURN_TIMEOUT": "This request took too long to finish. Please try again.",
    "PLACEMENT_UNCERTAIN": (
        "Could not confirm whether the order was placed. "
        "It will not be retried automatically. Please check track_order."
    ),
    "MCP_TIMEOUT": "The ordering service timed out. Please try again.",
    "MCP_TRANSPORT_ERROR": "The ordering service is temporarily unavailable.",
    "UNAUTHENTICATED": "Authentication is required. Please sign in again.",
    "NOT_FOUND": "The requested resource was not found.",
    "TURN_IN_PROGRESS": "Another request is already running for this conversation.",
    "AGENT_ERROR": "Could not process your request right now. Please try again.",
}
_DEFAULT_SAFE_ERROR = "Something went wrong while processing your request. Please try again."

# Recursive tool-specific allowlist schema descriptors:
#   - ("scalar", ...) -> primitive str/int/float/bool/None
#   - ("list", sub)   -> list of `sub` (bounded length)
#   - ("dict", {field: sub, ...}) -> dict allowing ONLY listed fields
_SCALAR = "scalar"
_MAX_LIST_ITEMS = 50
_MAX_STRING_LEN = 2000

_DISH_SCHEMA: dict[str, Any] = {
    "dish_id": _SCALAR,
    "name": _SCALAR,
    "restaurant_id": _SCALAR,
    "price": _SCALAR,
    "veg_type": _SCALAR,
    "jain_friendly": _SCALAR,
    "spice_level": _SCALAR,
    "allergens": ("list", _SCALAR),
    "rating": _SCALAR,
    "eta_minutes": _SCALAR,
}

_RESTAURANT_SCHEMA: dict[str, Any] = {
    "restaurant_id": _SCALAR,
    "name": _SCALAR,
    "city": _SCALAR,
    "cuisine": _SCALAR,
    "rating": _SCALAR,
    "price_band": _SCALAR,
    "is_open": _SCALAR,
    "eta_minutes": _SCALAR,
}

_EXCLUDED_COUNTS_SCHEMA: dict[str, Any] = {
    "diet": _SCALAR,
    "allergen": _SCALAR,
    "price": _SCALAR,
    "eta": _SCALAR,
    "spice": _SCALAR,
    "veg_only": _SCALAR,
    "query": _SCALAR,
}

_CART_ITEM_SCHEMA: dict[str, Any] = {
    "dish": ("dict", _DISH_SCHEMA),
    "quantity": _SCALAR,
    "line_total": _SCALAR,
}

_CART_SCHEMA: dict[str, Any] = {
    "version": _SCALAR,
    "restaurant": ("dict", _RESTAURANT_SCHEMA),
    "items": ("list", ("dict", _CART_ITEM_SCHEMA)),
    "total": _SCALAR,
    "eta_minutes": _SCALAR,
    "warnings": ("list", _SCALAR),
}

_ORDER_ITEM_SCHEMA: dict[str, Any] = {
    "dish_id": _SCALAR,
    "name": _SCALAR,
    "unit_price": _SCALAR,
    "quantity": _SCALAR,
    "line_total": _SCALAR,
}

_ORDER_EVENT_SCHEMA: dict[str, Any] = {
    "status": _SCALAR,
    "at": _SCALAR,
}

_ORDER_SCHEMA: dict[str, Any] = {
    "order_id": _SCALAR,
    "status": _SCALAR,
    "items": ("list", ("dict", _ORDER_ITEM_SCHEMA)),
    "total": _SCALAR,
    "eta_minutes": _SCALAR,
    "placed_at": _SCALAR,
    "history": ("list", ("dict", _ORDER_EVENT_SCHEMA)),
}

# Only non-coordinate delivery fields permitted on preview cards (drops lat/lng/email/phone).
_PREVIEW_ADDRESS_SCHEMA: dict[str, Any] = {
    "address": _SCALAR,
    "city": _SCALAR,
    "eta_basis": _SCALAR,
}

_PREVIEW_SCHEMA: dict[str, Any] = {
    "expires_at": _SCALAR,
    "cart": ("dict", _CART_SCHEMA),
    "address": ("dict", _PREVIEW_ADDRESS_SCHEMA),
    "requires_high_value_confirmation": _SCALAR,
}

_SEARCH_RESULT_ITEM_SCHEMA: dict[str, Any] = {
    "restaurant": ("dict", _RESTAURANT_SCHEMA),
    "dishes": ("list", ("dict", _DISH_SCHEMA)),
}

TOOL_END_DATA_ALLOWLIST: dict[str, dict[str, Any]] = {
    "search_restaurants": {
        "results": ("list", ("dict", _SEARCH_RESULT_ITEM_SCHEMA)),
        "excluded_counts": ("dict", _EXCLUDED_COUNTS_SCHEMA),
    },
    "get_menu": {
        "restaurant": ("dict", _RESTAURANT_SCHEMA),
        "dishes": ("list", ("dict", _DISH_SCHEMA)),
        "hidden_unsafe_count": _SCALAR,
    },
    "add_to_cart": _CART_SCHEMA,
    "view_cart": _CART_SCHEMA,
    "preview_order": _PREVIEW_SCHEMA,
    "place_order": _ORDER_SCHEMA,
    "track_order": _ORDER_SCHEMA,
    "cancel_order": _ORDER_SCHEMA,
}

_TOOL_ERROR_DATA_SCHEMA: dict[str, Any] = {
    "code": _SCALAR,
    "message": _SCALAR,
    "next_step": _SCALAR,
}

TOOL_START_ARGS_ALLOWLIST: dict[str, dict[str, Any]] = {
    "search_restaurants": {
        "query": _SCALAR,
        "cuisine": _SCALAR,
        "veg_only": _SCALAR,
        "max_price": _SCALAR,
        "min_rating": _SCALAR,
        "max_eta_minutes": _SCALAR,
        "min_spice": _SCALAR,
        "exclude_allergens": ("list", _SCALAR),
        "include_closed": _SCALAR,
        "limit": _SCALAR,
    },
    "get_menu": {
        "restaurant_id": _SCALAR,
        "max_price": _SCALAR,
        "min_spice": _SCALAR,
        "query": _SCALAR,
        "limit": _SCALAR,
        "offset": _SCALAR,
    },
    "add_to_cart": {
        "dish_id": _SCALAR,
        "quantity": _SCALAR,
        "mode": _SCALAR,
        "replace_cart": _SCALAR,
        "exclude_allergens": ("list", _SCALAR),
        "diet": _SCALAR,
    },
    "view_cart": {},
    "preview_order": {"max_total": _SCALAR},
    "place_order": {},  # Never emit confirmation_id or confirm_high_value in tool_start args.
    "track_order": {"order_id": _SCALAR},
    "cancel_order": {"order_id": _SCALAR},
}

_USAGE_SCHEMA: dict[str, Any] = {
    "input_tokens": _SCALAR,
    "output_tokens": _SCALAR,
    "cached_tokens": _SCALAR,
    "total_tokens": _SCALAR,
}

_EVENT_ENVELOPE_ALLOWLIST: dict[str, dict[str, Any]] = {
    "token": {"text": _SCALAR},
    "tool_start": {"id": _SCALAR, "name": _SCALAR},  # `args` filtered via TOOL_START_ARGS_ALLOWLIST
    "tool_end": {"id": _SCALAR, "ok": _SCALAR, "ms": _SCALAR, "error_code": _SCALAR},
    "preview": {
        "total": _SCALAR,
        "expires_at": _SCALAR,
        "high_value": _SCALAR,
        "asked_twice": _SCALAR,
        "cart_version": _SCALAR,
    },
    "order_status": {
        "order_id": _SCALAR,
        "status": _SCALAR,
        "history": ("list", ("dict", _ORDER_EVENT_SCHEMA)),
    },
    "error": {"code": _SCALAR, "message": _SCALAR},
    "done": {
        "usage": ("dict", _USAGE_SCHEMA),
        "consent_state": _SCALAR,
        "awaiting": _SCALAR,
        "stopped_reason": _SCALAR,
        "placed_order_id": _SCALAR,
    },
}


def safe_error_message(code: str | None) -> str:
    """Return a stable, user-safe message for an error code without raw exception text."""
    if not code:
        return _DEFAULT_SAFE_ERROR
    return _SAFE_ERROR_MESSAGES.get(code, _DEFAULT_SAFE_ERROR)


def _scrub_string(value: str) -> str:
    cleaned = _CONTROL_RE.sub(" ", value)
    for pattern in _SECRET_PATTERNS:
        cleaned = pattern.sub("[REDACTED]", cleaned)
    return cleaned[:_MAX_STRING_LEN]


class StreamingTextRedactor:
    """Incrementally scrubs streamed assistant text while catching split secrets.

    Normal prose emits immediately with zero buffering delay. Only a trailing fragment
    that could still grow into a known secret pattern (e.g. `tg_`, `cnf_`, `AIza`,
    `sk-`, `Bearer`, `postgres://`) is held until the next chunk or `flush()`.
    """

    def __init__(self, *, max_buffer_chars: int = _MAX_STREAM_BUFFER_CHARS) -> None:
        self._buffer = ""
        self._max_buffer_chars = max_buffer_chars

    def push(self, chunk: str) -> str:
        if not chunk:
            return ""
        self._buffer += _CONTROL_RE.sub(" ", chunk)
        match = _SECRET_PREFIX_TAIL_RE.search(self._buffer)
        if match is not None:
            tail = match.group(1)
            if len(tail) <= self._max_buffer_chars and _could_start_secret(tail):
                split_at = match.start(1)
                emit_part = self._buffer[:split_at]
                self._buffer = self._buffer[split_at:]
                return _scrub_string(emit_part) if emit_part else ""
        out = _scrub_string(self._buffer)
        self._buffer = ""
        return out

    def flush(self) -> str:
        if not self._buffer:
            return ""
        out = _scrub_string(self._buffer)
        self._buffer = ""
        return out


def _filter_value(value: Any, spec: Any) -> Any:
    if value is None:
        return None
    if spec == _SCALAR:
        if isinstance(value, (bool, int, float)):
            return value
        if isinstance(value, str):
            return _scrub_string(value)
        return _scrub_string(str(value))
    if isinstance(spec, tuple) and len(spec) == 2:
        kind, sub = spec
        if kind == "list":
            if not isinstance(value, list):
                return []
            return [_filter_value(item, sub) for item in value[:_MAX_LIST_ITEMS]]
        if kind == "dict" and isinstance(sub, dict):
            if not isinstance(value, dict):
                return None
            return _filter_dict(value, sub)
    return None


def _filter_dict(data: dict[str, Any], allowlist: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, spec in allowlist.items():
        if key in data:
            out[key] = _filter_value(data[key], spec)
    return out


def sanitize_tool_start_args(tool_name: str, args: dict[str, Any] | None) -> dict[str, Any]:
    """Allowlist `tool_start.args` for one MCP tool; unknown tools/fields are dropped."""
    if not isinstance(args, dict):
        return {}
    allowlist = TOOL_START_ARGS_ALLOWLIST.get(tool_name)
    if not allowlist:
        return {}
    return _filter_dict(args, allowlist)


def sanitize_tool_end_data(
    tool_name: str,
    data: Any,
    *,
    is_error: bool = False,
) -> dict[str, Any]:
    """Allowlist `tool_end.data` strictly per MCP tool; unknown tools/fields fail closed."""
    if not isinstance(data, dict):
        return {}
    if is_error:
        filtered = _filter_dict(data, _TOOL_ERROR_DATA_SCHEMA)
        code = filtered.get("code")
        if isinstance(code, str) and code in _SAFE_ERROR_MESSAGES:
            filtered["message"] = _SAFE_ERROR_MESSAGES[code]
        return filtered
    allowlist = TOOL_END_DATA_ALLOWLIST.get(tool_name)
    if allowlist is None:
        return {}
    return _filter_dict(data, allowlist)


def sanitize_sse_event_payload(event_name: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Allowlist top-level SSE envelope fields and sanitize special nested fields."""
    if event_name == "error":
        code_raw = payload.get("code")
        code = _scrub_string(str(code_raw)) if code_raw is not None else "AGENT_ERROR"
        return {"code": code, "message": safe_error_message(code)}

    allowlist = _EVENT_ENVELOPE_ALLOWLIST.get(event_name)
    if allowlist is None:
        return {}
    safe = _filter_dict(payload, allowlist)

    if event_name == "tool_start":
        tool_name = str(safe.get("name") or "")
        safe["args"] = sanitize_tool_start_args(tool_name, payload.get("args"))
    elif event_name == "tool_end":
        tool_name = str(payload.get("name") or "")
        is_error = not bool(safe.get("ok", False))
        safe["data"] = sanitize_tool_end_data(tool_name, payload.get("data"), is_error=is_error)
    return safe


def format_sse_event(event_name: str, payload: dict[str, Any]) -> str:
    """Format one spec-compliant SSE frame using strict allowlist sanitization."""
    safe_payload = sanitize_sse_event_payload(event_name, payload)
    encoded = json.dumps(safe_payload, ensure_ascii=False, default=str)
    return f"event: {event_name}\ndata: {encoded}\n\n"
