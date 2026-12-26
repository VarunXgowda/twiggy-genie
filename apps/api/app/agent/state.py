"""Persistent conversation state, tighten-only constraints, and row-locked consent updates.

Reuses the existing `chat_sessions`, `chat_messages`, and `audit_events` PostgreSQL tables
without requiring any schema migration. Never stores a duplicated copy of the cart — the
authoritative cart is always retrieved via the `view_cart` MCP tool.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.audit import record_audit_event
from app.agent.consent import (
    ConsentDecision,
    ConsentRecord,
    ConsentState,
    evaluate_place_order_gate,
    expire_if_due,
    invalidate_pending,
)
from app.db.models import CANONICAL_ALLERGENS, ChatMessage, ChatSession
from app.errors import AppError
from app.services.profile_rules import (
    ALLERGEN_ALIASES,
    find_unknown_allergens,
    normalize_allergens,
    normalize_city,
    normalize_diet,
)

MAX_RESULT_REFS = 10
MAX_RESULT_NAME_LENGTH = 80
MAX_RECENT_MESSAGES = 20
STATE_SCHEMA_VERSION = 1

_RESTAURANT_ID_RE = re.compile(r"^R\d{3}$")
_DISH_ID_RE = re.compile(r"^D\d{4}$")

# Strictness rank for diet tightening (higher = stricter; never weaken profile or prior state).
_DIET_STRICTNESS: dict[str, int] = {
    "nonveg": 0,
    "eggetarian": 1,
    "veg": 2,
    "jain": 3,
}

# Explicit text patterns for detecting canonical allergens and aliases in user messages.
_ALLERGEN_TEXT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("tree_nut", re.compile(r"\btree[\s_-]?nuts?\b", re.IGNORECASE)),
    ("peanut", re.compile(r"\bpeanuts?\b", re.IGNORECASE)),
    ("dairy", re.compile(r"\b(?:dairy|milk)\b", re.IGNORECASE)),
    ("gluten", re.compile(r"\b(?:gluten|wheat)\b", re.IGNORECASE)),
    ("soy", re.compile(r"\bsoy(?:a|bean)?\b", re.IGNORECASE)),
    ("shellfish", re.compile(r"\b(?:shellfish|prawns?|shrimp)\b", re.IGNORECASE)),
    ("egg", re.compile(r"\beggs?\b", re.IGNORECASE)),
    ("nuts", re.compile(r"\bnuts\b", re.IGNORECASE)),
)


def _strip_control_chars(text: str, *, max_len: int = MAX_RESULT_NAME_LENGTH) -> str:
    cleaned = "".join(
        " " if (ord(ch) < 32 or ord(ch) == 127 or 0x202A <= ord(ch) <= 0x202E) else ch
        for ch in text
    )
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:max_len]


def extract_mentioned_allergens(user_text: str) -> list[str]:
    """Detect canonical allergens and documented aliases mentioned in a user message.

    Uses conservative word-boundary matching; caller passes output into `merge_constraints`
    which expands aliases and preserves unknown allergens fail-closed.
    """
    found: list[str] = []
    # Strip "tree nut(s)" before matching bare "nuts" so we don't spuriously add peanut.
    scrubbed = re.sub(r"\btree[\s_-]?nuts?\b", " TREE_NUT_MATCH ", user_text, flags=re.IGNORECASE)
    for token, pattern in _ALLERGEN_TEXT_PATTERNS:
        target = user_text if token == "tree_nut" else scrubbed
        if pattern.search(target):
            found.append(token)
    if not found:
        return []
    return normalize_allergens(found)


@dataclass(frozen=True)
class ConstraintsState:
    """Active per-conversation dietary, allergen, budget, and delivery constraints."""

    diet_override: str | None = None
    extra_allergens: tuple[str, ...] = ()
    max_total: int | None = None
    max_eta_minutes: int | None = None
    min_spice: int | None = None
    city_override: str | None = None
    selected_restaurant_id: str | None = None

    @property
    def unknown_allergens(self) -> tuple[str, ...]:
        """Return any declared allergens outside the 7 canonical dataset allergens (D5)."""
        return tuple(find_unknown_allergens(list(self.extra_allergens)))

    def to_dict(self) -> dict[str, Any]:
        return {
            "diet_override": self.diet_override,
            "extra_allergens": list(self.extra_allergens),
            "max_total": self.max_total,
            "max_eta_minutes": self.max_eta_minutes,
            "min_spice": self.min_spice,
            "city_override": self.city_override,
            "selected_restaurant_id": self.selected_restaurant_id,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> ConstraintsState:
        if not raw or not isinstance(raw, dict):
            return cls()

        diet_override: str | None = None
        if raw.get("diet_override") is not None:
            diet_override = normalize_diet(str(raw["diet_override"]))

        allergens_raw = raw.get("extra_allergens") or []
        if not isinstance(allergens_raw, list):
            raise ValueError("extra_allergens must be a list.")
        extra_allergens = tuple(normalize_allergens([str(a) for a in allergens_raw]))

        max_total: int | None = None
        if raw.get("max_total") is not None:
            val = int(raw["max_total"])
            if val <= 0:
                raise ValueError("max_total must be positive.")
            max_total = val

        max_eta_minutes: int | None = None
        if raw.get("max_eta_minutes") is not None:
            val = int(raw["max_eta_minutes"])
            if val <= 0:
                raise ValueError("max_eta_minutes must be positive.")
            max_eta_minutes = val

        min_spice: int | None = None
        if raw.get("min_spice") is not None:
            val = int(raw["min_spice"])
            if not (0 <= val <= 5):
                raise ValueError("min_spice must be between 0 and 5.")
            min_spice = val

        city_override: str | None = None
        if raw.get("city_override") is not None:
            city_override, _, _ = normalize_city(str(raw["city_override"]))

        selected_restaurant_id: str | None = None
        if raw.get("selected_restaurant_id") is not None:
            rid = str(raw["selected_restaurant_id"]).strip().upper()
            if not _RESTAURANT_ID_RE.match(rid):
                raise ValueError(f"Invalid restaurant ID {rid!r}.")
            selected_restaurant_id = rid

        return cls(
            diet_override=diet_override,
            extra_allergens=extra_allergens,
            max_total=max_total,
            max_eta_minutes=max_eta_minutes,
            min_spice=min_spice,
            city_override=city_override,
            selected_restaurant_id=selected_restaurant_id,
        )


def merge_constraints(
    current: ConstraintsState,
    *,
    profile_diet: str | None = None,
    profile_allergens: list[str] | None = None,
    diet_override: str | None = None,
    extra_allergens: list[str] | None = None,
    max_total: int | None = None,
    max_eta_minutes: int | None = None,
    min_spice: int | None = None,
    city_override: str | None = None,
    selected_restaurant_id: str | None = None,
) -> ConstraintsState:
    """Merge new explicit constraints into state while preserving safety invariants.

    - Allergens are strictly additive (union) — never silently removed or loosened.
    - Unknown allergens (e.g. 'sesame', 'fish') are preserved fail-closed (D5).
    - Diet overrides may only tighten relative to `profile_diet` and prior `diet_override`.
    - Omitted (`None`) fields preserve existing values so ambiguous messages never overwrite them.
    """
    # Strict diet tightening only.
    effective_diet = current.diet_override
    if profile_diet is not None:
        base_diet = normalize_diet(profile_diet)
        if effective_diet is None or _DIET_STRICTNESS[base_diet] > _DIET_STRICTNESS[effective_diet]:
            effective_diet = base_diet
    if diet_override is not None:
        requested = normalize_diet(diet_override)
        if (
            effective_diet is None
            or _DIET_STRICTNESS[requested] >= _DIET_STRICTNESS[effective_diet]
        ):
            effective_diet = requested
        # Otherwise keep stricter existing diet (never weaken!).

    # Union allergens (prior + profile + newly requested); aliases expanded, unknowns retained.
    combined_allergens: list[str] = list(current.extra_allergens)
    if profile_allergens:
        combined_allergens.extend(profile_allergens)
    if extra_allergens:
        combined_allergens.extend(extra_allergens)
    merged_allergens = tuple(normalize_allergens(combined_allergens))

    merged_max_total = current.max_total
    if max_total is not None:
        if max_total <= 0:
            raise ValueError("max_total must be positive.")
        merged_max_total = max_total

    merged_max_eta = current.max_eta_minutes
    if max_eta_minutes is not None:
        if max_eta_minutes <= 0:
            raise ValueError("max_eta_minutes must be positive.")
        merged_max_eta = max_eta_minutes

    merged_min_spice = current.min_spice
    if min_spice is not None:
        if not (0 <= min_spice <= 5):
            raise ValueError("min_spice must be between 0 and 5.")
        merged_min_spice = min_spice

    merged_city = current.city_override
    if city_override is not None:
        merged_city, _, _ = normalize_city(city_override)

    merged_restaurant = current.selected_restaurant_id
    if selected_restaurant_id is not None:
        rid = selected_restaurant_id.strip().upper()
        if not _RESTAURANT_ID_RE.match(rid):
            raise ValueError(f"Invalid restaurant ID {rid!r}.")
        merged_restaurant = rid

    return ConstraintsState(
        diet_override=effective_diet,
        extra_allergens=merged_allergens,
        max_total=merged_max_total,
        max_eta_minutes=merged_max_eta,
        min_spice=merged_min_spice,
        city_override=merged_city,
        selected_restaurant_id=merged_restaurant,
    )


@dataclass(frozen=True)
class ResultRef:
    """Compact sanitized reference to a previously displayed dish or restaurant."""

    n: int
    dish_id: str | None = None
    name: str = ""
    restaurant_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "n": self.n,
            "dish_id": self.dish_id,
            "name": _strip_control_chars(self.name),
            "restaurant_id": self.restaurant_id,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> ResultRef | None:
        if not isinstance(raw, dict):
            return None
        dish_id = str(raw["dish_id"]).strip().upper() if raw.get("dish_id") else None
        if dish_id is not None and not _DISH_ID_RE.match(dish_id):
            dish_id = None
        restaurant_id = (
            str(raw["restaurant_id"]).strip().upper() if raw.get("restaurant_id") else None
        )
        if restaurant_id is not None and not _RESTAURANT_ID_RE.match(restaurant_id):
            restaurant_id = None
        return cls(
            n=int(raw.get("n", 0)),
            dish_id=dish_id,
            name=_strip_control_chars(str(raw.get("name") or "")),
            restaurant_id=restaurant_id,
        )


def _derive_awaiting(consent: ConsentRecord) -> str | None:
    if consent.state == ConsentState.AWAITING_CONFIRMATION:
        return "confirm"
    if consent.state == ConsentState.AWAITING_HIGH_VALUE_CONFIRMATION:
        return "confirm_high_value"
    return None


@dataclass(frozen=True)
class ConversationState:
    """Typed snapshot persisted in `chat_sessions.state` JSONB (never contains cart items)."""

    turn: int = 0
    constraints: ConstraintsState = field(default_factory=ConstraintsState)
    last_results: tuple[ResultRef, ...] = ()
    consent: ConsentRecord = field(default_factory=ConsentRecord)
    schema_version: int = STATE_SCHEMA_VERSION

    @property
    def awaiting(self) -> str | None:
        return _derive_awaiting(self.consent)

    def to_dict(self) -> dict[str, Any]:
        consent_dict = self.consent.to_dict()
        return {
            "schema_version": self.schema_version,
            "turn": self.turn,
            "constraints": self.constraints.to_dict(),
            "last_results": [ref.to_dict() for ref in self.last_results[:MAX_RESULT_REFS]],
            "consent_state": consent_dict["consent_state"],
            "pending_preview": consent_dict["pending_preview"],
            "last_order_id": consent_dict["last_order_id"],
            "last_reason": consent_dict["last_reason"],
            "awaiting": self.awaiting,
        }

    @classmethod
    def from_dict(
        cls,
        raw: dict[str, Any] | None,
        *,
        now: datetime | None = None,
    ) -> ConversationState:
        """Restore conversation state safely, failing closed on corruption, expiry, or replay."""
        if not raw or not isinstance(raw, dict):
            return cls()

        current_time = now if now is not None else datetime.now(UTC)

        # Turn validation — fail closed if malformed.
        try:
            turn = max(0, int(raw.get("turn", 0)))
        except (TypeError, ValueError):
            turn = 0

        # Constraints — fail closed on invalid stored values without losing valid consent guard.
        try:
            constraints = ConstraintsState.from_dict(
                raw.get("constraints") if isinstance(raw.get("constraints"), dict) else None
            )
        except ValueError:
            constraints = ConstraintsState()

        # Result references — sanitize and drop malformed entries.
        results_raw = raw.get("last_results")
        parsed_refs: list[ResultRef] = []
        if isinstance(results_raw, list):
            for entry in results_raw[:MAX_RESULT_REFS]:
                ref = ResultRef.from_dict(entry)
                if ref is not None:
                    parsed_refs.append(ref)

        # Consent restoration: never reactivate consumed consent; expire overdue previews.
        consent = ConsentRecord.from_dict(raw)
        if consent.pending_preview is not None and consent.pending_preview.consumed:
            consent = invalidate_pending(consent, reason="CONFIRMATION_USED")
        consent = expire_if_due(consent, now=current_time)

        return cls(
            turn=turn,
            constraints=constraints,
            last_results=tuple(parsed_refs),
            consent=consent,
            schema_version=STATE_SCHEMA_VERSION,
        )


def advance_turn(state: ConversationState) -> ConversationState:
    """Increment the session's monotonic turn counter by one."""
    return ConversationState(
        turn=state.turn + 1,
        constraints=state.constraints,
        last_results=state.last_results,
        consent=state.consent,
        schema_version=state.schema_version,
    )


def get_canonical_allergens_and_aliases() -> tuple[tuple[str, ...], dict[str, tuple[str, ...]]]:
    """Expose canonical allergen tuple and alias mapping for callers without extra imports."""
    return CANONICAL_ALLERGENS, dict(ALLERGEN_ALIASES)


# --- PostgreSQL persistence & short-transaction row-locking helpers ---


async def create_chat_session(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    title: str = "",
    initial_state: ConversationState | None = None,
) -> ChatSession:
    """Create a new user-owned `chat_sessions` row."""
    state = initial_state or ConversationState()
    row = ChatSession(
        user_id=user_id,
        title=_strip_control_chars(title, max_len=120),
        state=state.to_dict(),
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return row


async def get_owned_chat_session(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    for_update: bool = False,
) -> ChatSession:
    """Load a chat session strictly owned by `user_id` or raise 404 `NOT_FOUND`."""
    stmt = select(ChatSession).where(
        ChatSession.id == session_id,
        ChatSession.user_id == user_id,
    )
    if for_update:
        stmt = stmt.with_for_update()
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise AppError(
            code="NOT_FOUND",
            message="Chat session not found.",
            status_code=404,
        )
    return row


async def list_owned_chat_sessions(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    limit: int = 20,
) -> list[ChatSession]:
    """List sessions owned strictly by `user_id`, newest first."""
    stmt = (
        select(ChatSession)
        .where(ChatSession.user_id == user_id)
        .order_by(ChatSession.created_at.desc())
        .limit(max(1, min(limit, 100)))
    )
    return list((await session.execute(stmt)).scalars().all())


async def load_conversation_state(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    now: datetime | None = None,
) -> ConversationState:
    """Read and safely restore `ConversationState` for an owned chat session."""
    row = await get_owned_chat_session(session, user_id=user_id, session_id=session_id)
    return ConversationState.from_dict(row.state, now=now)


async def append_chat_message(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    role: str,
    content: dict[str, Any],
    usage: dict[str, Any] | None = None,
) -> ChatMessage:
    """Append an ordered message after verifying ownership of `session_id`."""
    await get_owned_chat_session(session, user_id=user_id, session_id=session_id)
    msg = ChatMessage(
        session_id=session_id,
        role=role,
        content=content,
        usage=usage,
    )
    session.add(msg)
    await session.commit()
    await session.refresh(msg)
    return msg


async def load_recent_messages(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    limit: int = MAX_RECENT_MESSAGES,
) -> list[ChatMessage]:
    """Load the most recent messages (oldest→newest) for an owned chat session."""
    await get_owned_chat_session(session, user_id=user_id, session_id=session_id)
    bounded = max(1, min(limit, MAX_RECENT_MESSAGES))
    stmt = (
        select(ChatMessage)
        .where(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.id.desc())
        .limit(bounded)
    )
    rows = list((await session.execute(stmt)).scalars().all())
    rows.reverse()
    return rows


async def update_conversation_state_locked[T](
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    mutate_fn: Callable[[ConversationState], tuple[ConversationState, T]],
    now: datetime | None = None,
) -> tuple[ConversationState, T]:
    """Atomically lock `chat_sessions` (`FOR UPDATE`), re-read state, mutate, and commit.

    Callers MUST keep `mutate_fn` pure and fast — never perform LLM or MCP network I/O
    inside `mutate_fn` while holding the PostgreSQL row lock.
    """
    current_time = now if now is not None else datetime.now(UTC)
    row = await get_owned_chat_session(
        session,
        user_id=user_id,
        session_id=session_id,
        for_update=True,
    )
    current = ConversationState.from_dict(row.state, now=current_time)
    next_state, result = mutate_fn(current)
    row.state = next_state.to_dict()
    await session.commit()
    await session.refresh(row)
    return next_state, result


async def claim_consent_authorization_locked(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    current_turn: int,
    now: datetime | None = None,
    user_text: str | None = None,
    is_confirm_button: bool = False,
    model_arguments: dict[str, Any] | None = None,
    current_cart_version: int | None = None,
    user_supplied_confirmation_id: str | None = None,
) -> ConsentDecision:
    """Serialize consent evaluation & single-use consumption under `SELECT ... FOR UPDATE`.

    Guarantees two concurrent requests for the same confirmation cannot both get `allowed=True`.
    Writes a redacted `AuditEvent` inside the same short transaction and commits BEFORE
    any external MCP `place_order` call is made.
    """
    current_time = now if now is not None else datetime.now(UTC)
    row = await get_owned_chat_session(
        session,
        user_id=user_id,
        session_id=session_id,
        for_update=True,
    )
    current = ConversationState.from_dict(row.state, now=current_time)
    decision = evaluate_place_order_gate(
        current.consent,
        user_id=str(user_id),
        session_id=str(session_id),
        current_turn=current_turn,
        now=current_time,
        user_text=user_text,
        is_confirm_button=is_confirm_button,
        model_arguments=model_arguments,
        current_cart_version=current_cart_version,
        user_supplied_confirmation_id=user_supplied_confirmation_id,
    )
    next_state = ConversationState(
        turn=current.turn,
        constraints=current.constraints,
        last_results=current.last_results,
        consent=decision.next_record,
        schema_version=current.schema_version,
    )
    row.state = next_state.to_dict()

    if decision.should_audit:
        await record_audit_event(
            session,
            user_id=user_id,
            action="consent_gate",
            outcome="allowed" if decision.allowed else "blocked",
            code=decision.reason_code,
            detail={
                "session_id": str(session_id),
                "turn": current_turn,
                "from_state": current.consent.state.value,
                "to_state": decision.next_record.state.value,
                "id_overridden": decision.id_overridden,
                "via_confirm_button": is_confirm_button,
            },
            at=current_time,
        )

    await session.commit()
    return decision
