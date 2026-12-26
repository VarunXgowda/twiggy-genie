"""Formal deterministic order-consent state machine (blueprint Section 10.5).

Pure, zero-I/O module with zero imports from commerce services, MCP tools, or LLMs.
All order authorizations must pass through `evaluate_place_order_gate`, which:
- never trusts model-supplied or user-supplied confirmation IDs,
- binds pending consent strictly to `(user_id, session_id, cart_version)`,
- enforces separate turns for preview, first approval, and high-value (> Rs 2,000) approval,
- treats conditional, editing, and ambiguous utterances as non-consent, and
- prevents replay after placement, rejection, expiry, invalidation, or uncertain failure.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

HIGH_VALUE_ORDER_THRESHOLD = 2000  # Strictly above Rs 2,000; Rs 2,000 exactly is normal.

_STRICT_AFFIRMATIVE_PHRASES: frozenset[str] = frozenset(
    {
        "yes",
        "yeah",
        "yep",
        "yup",
        "confirm",
        "confirmed",
        "go ahead",
        "place it",
        "place order",
        "place the order",
        "order it",
        "ok",
        "okay",
        "sure",
        "proceed",
        "haan",
        "ha",
        "ji haan",
        "haan ji",
    }
)

_EXPLICIT_REJECTION_PHRASES: frozenset[str] = frozenset(
    {
        "no",
        "nope",
        "nah",
        "nahi",
        "nahin",
        "mat",
        "cancel",
        "cancel it",
        "cancel order",
        "cancel the order",
        "stop",
        "never mind",
        "nevermind",
        "skip",
        "skip it",
        "forget it",
        "no thanks",
        "don't",
        "dont",
        "do not",
        "don't place",
        "dont place",
        "don't place it",
        "don't place the order",
        "do not place the order",
        "do not order",
        "don't order",
        "i changed my mind",
        "changed my mind",
        "nahi chahiye",
        "rehne do",
    }
)

_REJECTION_KEYWORDS: frozenset[str] = frozenset(
    {
        "no",
        "nope",
        "nah",
        "nahi",
        "nahin",
        "cancel",
        "stop",
        "don't",
        "dont",
        "nevermind",
    }
)

_EDIT_OR_CONDITIONAL_KEYWORDS: frozenset[str] = frozenset(
    {
        "but",
        "however",
        "except",
        "instead",
        "unless",
        "if",
        "only",
        "without",
        "change",
        "make",
        "remove",
        "delete",
        "drop",
        "add",
        "swap",
        "replace",
        "update",
        "edit",
        "modify",
        "increase",
        "decrease",
        "reduce",
        "double",
        "less",
        "more",
        "wait",
        "hold",
        "pause",
        "delay",
        "address",
        "quantity",
        "qty",
        "spice",
        "spicy",
        "allergen",
        "allergy",
        "budget",
        "dessert",
        "drink",
        "item",
        "also",
        "kam",
        "zyada",
        "badlo",
        "hatao",
        "ruk",
        "ruko",
        "lekin",
        "par",
        "magar",
        "agar",
    }
)

_INVALIDATING_BACKEND_CODES: frozenset[str] = frozenset(
    {
        "CONFIRMATION_INVALID",
        "CONFIRMATION_USED",
        "CART_CHANGED",
        "PRICE_CHANGED",
        "RESTAURANT_CLOSED",
    }
)

_WHITESPACE_RE = re.compile(r"\s+")
_WORD_RE = re.compile(r"[a-z']+")


class ConsentState(StrEnum):
    """Explicit lifecycle states for order authorization."""

    IDLE = "IDLE"
    AWAITING_CONFIRMATION = "AWAITING_CONFIRMATION"
    AWAITING_HIGH_VALUE_CONFIRMATION = "AWAITING_HIGH_VALUE_CONFIRMATION"
    PLACED = "PLACED"
    REJECTED = "REJECTED"
    EDIT_REQUIRED = "EDIT_REQUIRED"
    EXPIRED = "EXPIRED"
    INVALIDATED = "INVALIDATED"


class ConsentKind(StrEnum):
    """Deterministic classification of a user utterance."""

    APPROVE = "approve"
    REJECT = "reject"
    EDIT_OR_CONDITIONAL = "edit_or_conditional"
    AMBIGUOUS = "ambiguous"


_AWAITING_STATES: frozenset[ConsentState] = frozenset(
    {
        ConsentState.AWAITING_CONFIRMATION,
        ConsentState.AWAITING_HIGH_VALUE_CONFIRMATION,
    }
)


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _normalize_utterance(text: str) -> str:
    cleaned = text.replace("\u2019", "'").replace("\u2018", "'").strip().lower()
    cleaned = _WHITESPACE_RE.sub(" ", cleaned)
    return cleaned.rstrip(".!").strip()


def classify_user_consent(user_text: str) -> ConsentKind:
    """Strictly classify user text without fuzzy sentiment or LLM interpretation.

    An affirmative token inside a longer, conditional, editing, or questioning message
    never returns `ConsentKind.APPROVE`.
    """
    normalized = _normalize_utterance(user_text)
    if not normalized:
        return ConsentKind.AMBIGUOUS

    # Any question mark prevents authorization (e.g. "Can you confirm the total?", "yes?").
    if "?" in normalized:
        return ConsentKind.AMBIGUOUS

    words = _WORD_RE.findall(normalized)
    word_set = set(words)

    # Disqualify edits and conditionals first so "yes, but ..." is never treated as consent.
    if word_set & _EDIT_OR_CONDITIONAL_KEYWORDS:
        return ConsentKind.EDIT_OR_CONDITIONAL

    if normalized in _EXPLICIT_REJECTION_PHRASES:
        return ConsentKind.REJECT

    if word_set & _REJECTION_KEYWORDS:
        return ConsentKind.REJECT

    # "do not ..." / "changed my mind" variations without exact match.
    if ("do" in word_set and "not" in word_set) or ("changed" in word_set and "mind" in word_set):
        return ConsentKind.REJECT

    # Multi-clause punctuation (e.g. "yes, please wait", "ok; call later") cannot approve.
    if "," in normalized or ";" in normalized or "\n" in normalized:
        return ConsentKind.EDIT_OR_CONDITIONAL

    # Only exact members of the fixed allow-list can authorize an order.
    if normalized in _STRICT_AFFIRMATIVE_PHRASES:
        return ConsentKind.APPROVE

    return ConsentKind.AMBIGUOUS


@dataclass(frozen=True)
class PendingPreview:
    """Server-owned preview authorization record (never passed to LLM system prompts)."""

    confirmation_id: str
    user_id: str
    session_id: str
    cart_version: int
    turn: int
    total: int
    expires_at: datetime
    high_value: bool
    asked_twice: bool = False
    asked_twice_turn: int | None = None
    consumed: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "confirmation_id": self.confirmation_id,
            "user_id": self.user_id,
            "session_id": self.session_id,
            "cart_version": self.cart_version,
            "turn": self.turn,
            "total": self.total,
            "expires_at": _ensure_utc(self.expires_at).isoformat(),
            "high_value": self.high_value,
            "asked_twice": self.asked_twice,
            "asked_twice_turn": self.asked_twice_turn,
            "consumed": self.consumed,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> PendingPreview | None:
        if not raw:
            return None
        confirmation_id = str(raw.get("confirmation_id") or "").strip()
        user_id = str(raw.get("user_id") or "").strip()
        session_id = str(raw.get("session_id") or "").strip()
        expires_raw = raw.get("expires_at")
        if not confirmation_id or not user_id or not session_id or not expires_raw:
            return None
        expires_at = _ensure_utc(datetime.fromisoformat(str(expires_raw)))
        asked_twice_turn_raw = raw.get("asked_twice_turn")
        return cls(
            confirmation_id=confirmation_id,
            user_id=user_id,
            session_id=session_id,
            cart_version=int(raw.get("cart_version", 0)),
            turn=int(raw.get("turn", 0)),
            total=int(raw.get("total", 0)),
            expires_at=expires_at,
            high_value=bool(raw.get("high_value", False)),
            asked_twice=bool(raw.get("asked_twice", False)),
            asked_twice_turn=(
                int(asked_twice_turn_raw) if asked_twice_turn_raw is not None else None
            ),
            consumed=bool(raw.get("consumed", False)),
        )


@dataclass(frozen=True)
class ConsentRecord:
    """Persistent state-machine snapshot stored inside `chat_sessions.state`."""

    state: ConsentState = ConsentState.IDLE
    pending_preview: PendingPreview | None = None
    last_order_id: str | None = None
    last_reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "consent_state": self.state.value,
            "pending_preview": (
                self.pending_preview.to_dict() if self.pending_preview is not None else None
            ),
            "last_order_id": self.last_order_id,
            "last_reason": self.last_reason,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> ConsentRecord:
        if not raw:
            return cls()
        state_raw = str(raw.get("consent_state") or ConsentState.IDLE.value)
        try:
            state = ConsentState(state_raw)
        except ValueError:
            # Fail closed on corrupted/unknown persisted states.
            return cls(
                state=ConsentState.INVALIDATED, pending_preview=None, last_reason="BAD_STATE"
            )
        preview = PendingPreview.from_dict(
            raw.get("pending_preview") if isinstance(raw.get("pending_preview"), dict) else None
        )
        if state in _AWAITING_STATES and preview is None:
            return cls(
                state=ConsentState.INVALIDATED,
                pending_preview=None,
                last_reason="MISSING_PREVIEW",
            )
        return cls(
            state=state,
            pending_preview=preview,
            last_order_id=str(raw["last_order_id"]) if raw.get("last_order_id") else None,
            last_reason=str(raw["last_reason"]) if raw.get("last_reason") else None,
        )


@dataclass(frozen=True)
class ConsentDecision:
    """Result returned by `evaluate_place_order_gate`."""

    allowed: bool
    next_record: ConsentRecord
    reason_code: str
    message: str
    place_order_args: dict[str, Any] | None = None
    id_overridden: bool = False
    should_audit: bool = False


def record_preview(
    record: ConsentRecord,
    *,
    confirmation_id: str,
    user_id: str,
    session_id: str,
    cart_version: int,
    turn: int,
    total: int,
    expires_at: datetime,
    server_high_value: bool | None = None,
) -> ConsentRecord:
    """Transition to `AWAITING_CONFIRMATION` after a valid server `preview_order` response.

    Replaces any prior pending preview cleanly. Never authorizes placement in the same turn.
    """
    cid = confirmation_id.strip()
    if not cid or not user_id.strip() or not session_id.strip():
        raise ValueError("confirmation_id, user_id, and session_id are required.")
    if total <= 0:
        raise ValueError("Preview total must be positive.")

    is_high_value = (total > HIGH_VALUE_ORDER_THRESHOLD) or bool(server_high_value)
    preview = PendingPreview(
        confirmation_id=cid,
        user_id=user_id.strip(),
        session_id=session_id.strip(),
        cart_version=cart_version,
        turn=turn,
        total=total,
        expires_at=_ensure_utc(expires_at),
        high_value=is_high_value,
        asked_twice=False,
        asked_twice_turn=None,
        consumed=False,
    )
    return ConsentRecord(
        state=ConsentState.AWAITING_CONFIRMATION,
        pending_preview=preview,
        last_order_id=record.last_order_id,
        last_reason="PREVIEW_CREATED",
    )


def expire_if_due(record: ConsentRecord, *, now: datetime) -> ConsentRecord:
    """Transition an awaiting state to `EXPIRED` once `now >= expires_at`."""
    if record.state not in _AWAITING_STATES or record.pending_preview is None:
        return record
    if _ensure_utc(now) >= _ensure_utc(record.pending_preview.expires_at):
        return ConsentRecord(
            state=ConsentState.EXPIRED,
            pending_preview=None,
            last_order_id=record.last_order_id,
            last_reason="CONFIRMATION_EXPIRED",
        )
    return record


def invalidate_pending(record: ConsentRecord, *, reason: str) -> ConsentRecord:
    """Clear pending authorization after cart/profile/price/restaurant invalidation."""
    if record.state not in _AWAITING_STATES and record.pending_preview is None:
        return record
    return ConsentRecord(
        state=ConsentState.INVALIDATED,
        pending_preview=None,
        last_order_id=record.last_order_id,
        last_reason=reason,
    )


def require_edit(record: ConsentRecord, *, reason: str = "EDIT_REQUIRED") -> ConsentRecord:
    """Transition an awaiting order into `EDIT_REQUIRED` and clear pending authorization."""
    return ConsentRecord(
        state=ConsentState.EDIT_REQUIRED,
        pending_preview=None,
        last_order_id=record.last_order_id,
        last_reason=reason,
    )


def reject_pending(record: ConsentRecord, *, reason: str = "USER_REJECTED") -> ConsentRecord:
    """Transition an awaiting order into `REJECTED` and clear pending authorization."""
    return ConsentRecord(
        state=ConsentState.REJECTED,
        pending_preview=None,
        last_order_id=record.last_order_id,
        last_reason=reason,
    )


def reset_to_idle(record: ConsentRecord) -> ConsentRecord:
    """Move non-awaiting outcome states back to `IDLE` on the next unrelated turn."""
    if record.state in _AWAITING_STATES:
        return record
    return ConsentRecord(
        state=ConsentState.IDLE,
        pending_preview=None,
        last_order_id=record.last_order_id,
        last_reason=None,
    )


def mark_dispatch_in_flight(record: ConsentRecord) -> ConsentRecord:
    """Atomically mark the active preview consumed prior to dispatching `place_order`.

    Prevents concurrent duplicate calls in the same session from replaying authorization.
    """
    if record.pending_preview is None:
        raise ValueError("No pending preview to mark in flight.")
    return replace(record, pending_preview=replace(record.pending_preview, consumed=True))


def evaluate_place_order_gate(
    record: ConsentRecord,
    *,
    user_id: str,
    session_id: str,
    current_turn: int,
    now: datetime,
    user_text: str | None = None,
    is_confirm_button: bool = False,
    model_arguments: dict[str, Any] | None = None,
    current_cart_version: int | None = None,
    user_supplied_confirmation_id: str | None = None,
) -> ConsentDecision:
    """Enforce every deterministic authorization rule prior to calling `place_order`.

    Always ignores `model_arguments["confirmation_id"]` and `user_supplied_confirmation_id`;
    the returned `place_order_args` always uses `record.pending_preview.confirmation_id`.
    """
    preview = record.pending_preview
    if record.state not in _AWAITING_STATES or preview is None:
        return ConsentDecision(
            allowed=False,
            next_record=record,
            reason_code="NO_PENDING_PREVIEW",
            message="Please review an order preview before placing an order.",
            should_audit=True,
        )

    # Strict ownership checks first — never mutate another user's or session's state.
    if preview.user_id != user_id.strip():
        return ConsentDecision(
            allowed=False,
            next_record=record,
            reason_code="USER_MISMATCH",
            message="Pending confirmation does not belong to the authenticated user.",
            should_audit=True,
        )

    if preview.session_id != session_id.strip():
        return ConsentDecision(
            allowed=False,
            next_record=record,
            reason_code="SESSION_MISMATCH",
            message="Pending confirmation does not belong to this conversation.",
            should_audit=True,
        )

    if preview.consumed:
        return ConsentDecision(
            allowed=False,
            next_record=invalidate_pending(record, reason="CONFIRMATION_USED"),
            reason_code="CONFIRMATION_USED",
            message="This confirmation has already been used. Please request a fresh preview.",
            should_audit=True,
        )

    if _ensure_utc(now) >= _ensure_utc(preview.expires_at):
        return ConsentDecision(
            allowed=False,
            next_record=expire_if_due(record, now=now),
            reason_code="CONFIRMATION_EXPIRED",
            message="The order preview has expired. Please preview your order again.",
            should_audit=True,
        )

    if current_cart_version is not None and current_cart_version != preview.cart_version:
        return ConsentDecision(
            allowed=False,
            next_record=invalidate_pending(record, reason="CART_CHANGED"),
            reason_code="CART_CHANGED",
            message="Your cart changed after the preview. Please preview your order again.",
            should_audit=True,
        )

    if current_turn <= preview.turn:
        return ConsentDecision(
            allowed=False,
            next_record=record,
            reason_code="SAME_TURN_BLOCKED",
            message="Please review the preview and reply in a new message to confirm.",
            should_audit=True,
        )

    if record.state == ConsentState.AWAITING_HIGH_VALUE_CONFIRMATION and (
        not preview.asked_twice
        or preview.asked_twice_turn is None
        or current_turn <= preview.asked_twice_turn
    ):
        return ConsentDecision(
            allowed=False,
            next_record=record,
            reason_code="HIGH_VALUE_SAME_TURN_BLOCKED",
            message=(
                f"This order totals ₹{preview.total:,}. Please send a separate message "
                "to confirm a second time."
            ),
            should_audit=True,
        )

    # Detect (and ignore) any untrusted confirmation ID supplied by LLM or user.
    model_cid = (
        str(model_arguments.get("confirmation_id")).strip()
        if isinstance(model_arguments, dict) and model_arguments.get("confirmation_id") is not None
        else None
    )
    id_overridden = bool(
        (model_cid and model_cid != preview.confirmation_id)
        or (user_supplied_confirmation_id and user_supplied_confirmation_id.strip())
    )

    if not is_confirm_button:
        kind = classify_user_consent(user_text or "")
        if kind == ConsentKind.REJECT:
            return ConsentDecision(
                allowed=False,
                next_record=reject_pending(record, reason="USER_REJECTED"),
                reason_code="CONSENT_REJECTED",
                message="Okay, I will not place this order.",
                id_overridden=id_overridden,
                should_audit=True,
            )
        if kind == ConsentKind.EDIT_OR_CONDITIONAL:
            return ConsentDecision(
                allowed=False,
                next_record=require_edit(record, reason="EDIT_OR_CONDITIONAL"),
                reason_code="EDIT_REQUIRED",
                message=(
                    "Got it — I have not placed the order. Tell me what you would like to "
                    "change and I will prepare a fresh preview."
                ),
                id_overridden=id_overridden,
                should_audit=True,
            )
        if kind != ConsentKind.APPROVE:
            return ConsentDecision(
                allowed=False,
                next_record=record,
                reason_code="CONSENT_NOT_EXPLICIT",
                message="Please reply with a clear 'yes' or 'confirm' to place the order.",
                id_overridden=id_overridden,
                should_audit=True,
            )

    # First explicit approval on a high-value order (> Rs 2,000) NEVER places immediately;
    # it transitions to AWAITING_HIGH_VALUE_CONFIRMATION for a second independent approval.
    if record.state == ConsentState.AWAITING_CONFIRMATION and preview.high_value:
        next_preview = replace(
            preview,
            asked_twice=True,
            asked_twice_turn=current_turn,
        )
        return ConsentDecision(
            allowed=False,
            next_record=ConsentRecord(
                state=ConsentState.AWAITING_HIGH_VALUE_CONFIRMATION,
                pending_preview=next_preview,
                last_order_id=record.last_order_id,
                last_reason="HIGH_VALUE_FIRST_APPROVAL",
            ),
            reason_code="HIGH_VALUE_SECOND_CONFIRMATION_REQUIRED",
            message=(
                f"This order is ₹{preview.total:,} (above ₹{HIGH_VALUE_ORDER_THRESHOLD:,}). "
                "Please confirm one more time to place it."
            ),
            id_overridden=id_overridden,
            should_audit=True,
        )

    if record.state == ConsentState.AWAITING_HIGH_VALUE_CONFIRMATION:
        return ConsentDecision(
            allowed=True,
            next_record=mark_dispatch_in_flight(record),
            reason_code="APPROVED_HIGH_VALUE",
            message="High-value order confirmed for placement.",
            place_order_args={
                "confirmation_id": preview.confirmation_id,
                "confirm_high_value": True,
            },
            id_overridden=id_overridden,
            should_audit=True,
        )

    # Normal confirmation (including exact Rs 2,000 boundary).
    return ConsentDecision(
        allowed=True,
        next_record=mark_dispatch_in_flight(record),
        reason_code="APPROVED",
        message="Order confirmed for placement.",
        place_order_args={"confirmation_id": preview.confirmation_id},
        id_overridden=id_overridden,
        should_audit=True,
    )


def apply_place_order_outcome(
    record: ConsentRecord,
    *,
    current_turn: int,
    is_error: bool,
    order_id: str | None = None,
    error_code: str | None = None,
) -> ConsentRecord:
    """Apply the server result of `place_order` back onto the consent state machine."""
    if not is_error and order_id:
        return ConsentRecord(
            state=ConsentState.PLACED,
            pending_preview=None,
            last_order_id=order_id,
            last_reason="ORDER_PLACED",
        )

    if error_code == "HIGH_VALUE_CONFIRMATION_REQUIRED" and record.pending_preview is not None:
        # Backend kept confirmation unconsumed; reset consumed=False for second independent ask.
        next_preview = replace(
            record.pending_preview,
            high_value=True,
            asked_twice=True,
            asked_twice_turn=current_turn,
            consumed=False,
        )
        return ConsentRecord(
            state=ConsentState.AWAITING_HIGH_VALUE_CONFIRMATION,
            pending_preview=next_preview,
            last_order_id=record.last_order_id,
            last_reason="HIGH_VALUE_CONFIRMATION_REQUIRED",
        )

    if error_code == "CONFIRMATION_EXPIRED":
        return ConsentRecord(
            state=ConsentState.EXPIRED,
            pending_preview=None,
            last_order_id=record.last_order_id,
            last_reason="CONFIRMATION_EXPIRED",
        )

    if error_code in _INVALIDATING_BACKEND_CODES:
        return ConsentRecord(
            state=ConsentState.INVALIDATED,
            pending_preview=None,
            last_order_id=record.last_order_id,
            last_reason=error_code,
        )

    # Uncertain failure (timeout / network drop / 5xx): fail closed with consumed=True semantics
    # by clearing pending authorization so `place_order` is never automatically retried.
    return ConsentRecord(
        state=ConsentState.INVALIDATED,
        pending_preview=None,
        last_order_id=record.last_order_id,
        last_reason=error_code or "PLACEMENT_UNCERTAIN",
    )
