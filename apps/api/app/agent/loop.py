"""Bounded, consent-gated Twiggy Genie agent execution loop (blueprint Sections 10 & 11).

Enforces:
- dynamic MCP tool discovery via `tools/list` (zero duplicated schemas, zero commerce shortcuts),
- max 8 MCP tool calls per turn,
- max 1 invalid-argument repair attempt per bad call,
- 60-second overall turn wall-clock timeout,
- max 1 retry on eligible provider errors,
- ZERO automatic retries after `place_order` dispatch, and
- strict row-locked consent claiming before `place_order` with zero locks held during network I/O.

Unavoidable distributed boundary (documented explicitly):
Once `claim_consent_authorization_locked` commits `consumed=True` and the process dispatches
`place_order` over HTTP to `/mcp`, a crash or network timeout before the response arrives leaves
the outcome uncertain. This loop fails closed (`INVALIDATED` / `PLACEMENT_UNCERTAIN`), never
retries `place_order`, and instructs the user to check `track_order`.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.audit import record_audit_event
from app.agent.consent import (
    ConsentDecision,
    ConsentState,
    apply_place_order_outcome,
    invalidate_pending,
    record_preview,
    require_edit,
)
from app.agent.llm import (
    DEFAULT_GEMINI_MODEL,
    DEFAULT_LLM_MAX_RETRIES,
    LLMMessage,
    LLMProvider,
    LLMRequest,
    LLMUsage,
    ProviderError,
    ToolCall,
    ToolResultItem,
    generate_stream_with_retry,
    generate_with_retry,
)
from app.agent.mcp_client import CommerceClient, McpToolOutput, ToolSpec
from app.agent.prompt import ProfilePromptContext, build_system_prompt, sanitize_untrusted_text
from app.agent.sse import (
    EventCallback,
    StreamingTextRedactor,
    safe_error_message,
    sanitize_sse_event_payload,
    sanitize_tool_end_data,
    sanitize_tool_start_args,
)
from app.agent.state import (
    ConversationState,
    ResultRef,
    advance_turn,
    append_chat_message,
    claim_consent_authorization_locked,
    extract_mentioned_allergens,
    load_conversation_state,
    load_recent_messages,
    merge_constraints,
    update_conversation_state_locked,
)

DEFAULT_MAX_TOOL_CALLS = 8
DEFAULT_MAX_ARG_REPAIRS = 1
DEFAULT_TURN_TIMEOUT_SECONDS = 60.0

_UNVERIFIED_ORDER_MSG = (
    "I could not confirm whether the order was placed due to a connection interruption. "
    "I will not retry placing it automatically. Please check your order status with track_order."
)

# Narrow detector for pure referent-less quantity commands (e.g., "make it two", "add two").
# Never matches concrete dish requests like "chicken biryani for two" or "two masala dosas".
_REFERENTLESS_QTY_RE = re.compile(
    r"^(?:please\s+)?(?:make\s+(?:it|that)|add|order)\s+"
    r"(?:one|two|three|four|five|1|2|3|4|5)(?:\s+more)?[.!?]*$",
    re.IGNORECASE,
)
_REFERENT_CLARIFICATION_MSG = "Which dish or item would you like to order?"
_REFERENT_GUARDED_TOOLS: frozenset[str] = frozenset(
    {"search_restaurants", "add_to_cart", "place_order"}
)


_SENSITIVE_ARG_KEYS: frozenset[str] = frozenset(
    {
        "confirmation_id",
        "authorization",
        "bearer",
        "token",
        "raw_token",
        "api_key",
        "llm_api_key",
        "password",
        "password_hash",
        "database_url",
        "secret",
        "email",
        "address",
        "lat",
        "lng",
    }
)
_SAFE_ARG_KEY_RE = re.compile(r"[^A-Za-z0-9_.-]+")


def _sanitized_arg_keys(arguments: Any) -> tuple[str, ...]:
    """Return sorted, non-sensitive argument key names only (never argument values)."""
    if not isinstance(arguments, dict):
        return ()
    keys: set[str] = set()
    for raw_key in arguments:
        lower = str(raw_key).strip().lower()
        if not lower or lower in _SENSITIVE_ARG_KEYS:
            continue
        cleaned = _SAFE_ARG_KEY_RE.sub("", lower)[:40]
        if cleaned:
            keys.add(cleaned)
    return tuple(sorted(keys)[:20])


@dataclass(frozen=True)
class ToolTraceEntry:
    """Compact observable trace record for one tool attempt (never contains secrets)."""

    call_id: str
    name: str
    ok: bool
    error_code: str | None = None
    duration_ms: float = 0.0
    blocked_by_gate: bool = False
    repaired: bool = False
    arg_keys: tuple[str, ...] = ()


@dataclass(frozen=True)
class AgentTurnResult:
    """Result returned by `run_agent_turn` or `execute_direct_confirm`."""

    reply: str
    state: ConversationState
    tool_trace: tuple[ToolTraceEntry, ...] = ()
    usage: LLMUsage = field(default_factory=LLMUsage)
    stopped_reason: str = "completed"
    placed_order_id: str | None = None
    preview_created: bool = False


def _matches_schema_type(value: Any, schema: dict[str, Any]) -> bool:
    expected = schema.get("type")
    if expected is None:
        any_of = schema.get("anyOf")
        if isinstance(any_of, list):
            return any(_matches_schema_type(value, sub) for sub in any_of if isinstance(sub, dict))
        return True
    if expected == "null":
        return value is None
    if expected == "string":
        if not isinstance(value, str):
            return False
        min_len = schema.get("minLength")
        max_len = schema.get("maxLength")
        pattern = schema.get("pattern")
        if isinstance(min_len, int) and len(value) < min_len:
            return False
        if isinstance(max_len, int) and len(value) > max_len:
            return False
        return not (isinstance(pattern, str) and re.search(pattern, value) is None)
    if expected == "integer":
        if isinstance(value, bool) or not isinstance(value, int):
            return False
        if isinstance(schema.get("minimum"), (int, float)) and value < schema["minimum"]:
            return False
        if isinstance(schema.get("maximum"), (int, float)) and value > schema["maximum"]:
            return False
        excl_min = schema.get("exclusiveMinimum")
        return not (isinstance(excl_min, (int, float)) and value <= excl_min)
    if expected == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return False
        if isinstance(schema.get("minimum"), (int, float)) and value < schema["minimum"]:
            return False
        max_val = schema.get("maximum")
        return not (isinstance(max_val, (int, float)) and value > max_val)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "array":
        if not isinstance(value, list):
            return False
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            return all(_matches_schema_type(item, item_schema) for item in value)
        return True
    if expected == "object":
        return isinstance(value, dict)
    return True


def validate_tool_arguments(spec: ToolSpec, arguments: Any) -> str | None:
    """Validate model tool arguments against discovered MCP JSON schema (never user_id)."""
    if not isinstance(arguments, dict):
        return "Arguments must be a JSON object."
    if "user_id" in arguments:
        return "Tool calls must never include 'user_id'."

    schema = spec.input_schema
    raw_props = schema.get("properties")
    properties: dict[str, Any] = raw_props if isinstance(raw_props, dict) else {}
    raw_req = schema.get("required")
    required: list[Any] = raw_req if isinstance(raw_req, list) else []

    for req_key in required:
        # `confirmation_id` is always supplied from trusted server state by the consent gate.
        if spec.name == "place_order" and req_key == "confirmation_id":
            continue
        if req_key not in arguments or arguments[req_key] is None:
            return f"Missing required argument '{req_key}'."

    for key, value in arguments.items():
        if key not in properties:
            return f"Unknown argument '{key}'."
        prop_schema = properties[key]
        if isinstance(prop_schema, dict):
            enum_values = prop_schema.get("enum")
            if isinstance(enum_values, list) and value not in enum_values:
                return f"Argument '{key}' must be one of {enum_values}."
            if not _matches_schema_type(value, prop_schema):
                return f"Argument '{key}' does not match expected schema."
    return None


def _sanitize_tool_data(value: Any, *, depth: int = 0) -> Any:
    """Keep tool output strictly structured and free of control chars / oversized strings."""
    if depth > 6:
        return None
    if isinstance(value, str):
        return sanitize_untrusted_text(value, max_length=240)
    if isinstance(value, (bool, int, float)) or value is None:
        return value
    if isinstance(value, list):
        return [_sanitize_tool_data(item, depth=depth + 1) for item in value[:50]]
    if isinstance(value, dict):
        return {
            str(k): _sanitize_tool_data(v, depth=depth + 1)
            for k, v in value.items()
            if str(k).lower() != "description"
        }
    return sanitize_untrusted_text(str(value), max_length=120)


def _extract_result_refs(tool_name: str, data: dict[str, Any]) -> tuple[ResultRef, ...]:
    refs: list[ResultRef] = []
    if tool_name == "search_restaurants":
        idx = 1
        for entry in data.get("results") or []:
            if not isinstance(entry, dict):
                continue
            raw_rest = entry.get("restaurant")
            rest: dict[str, Any] = raw_rest if isinstance(raw_rest, dict) else {}
            rid = str(rest.get("restaurant_id") or "") or None
            for dish in entry.get("dishes") or []:
                if not isinstance(dish, dict):
                    continue
                refs.append(
                    ResultRef(
                        n=idx,
                        dish_id=str(dish.get("dish_id") or "") or None,
                        name=sanitize_untrusted_text(str(dish.get("name") or ""), max_length=80),
                        restaurant_id=rid,
                    )
                )
                idx += 1
                if len(refs) >= 10:
                    return tuple(refs)
    elif tool_name == "get_menu":
        raw_menu_rest = data.get("restaurant")
        rest_m: dict[str, Any] = raw_menu_rest if isinstance(raw_menu_rest, dict) else {}
        rid = str(rest_m.get("restaurant_id") or "") or None
        for idx, dish in enumerate(data.get("dishes") or [], start=1):
            if not isinstance(dish, dict):
                continue
            refs.append(
                ResultRef(
                    n=idx,
                    dish_id=str(dish.get("dish_id") or "") or None,
                    name=sanitize_untrusted_text(str(dish.get("name") or ""), max_length=80),
                    restaurant_id=rid,
                )
            )
            if len(refs) >= 10:
                break
    return tuple(refs)


def _tighten_tool_args(
    tool_name: str,
    arguments: dict[str, Any],
    state: ConversationState,
    profile: ProfilePromptContext,
) -> dict[str, Any]:
    """Ensure model tool calls never loosen state/profile allergen or budget constraints."""
    args = dict(arguments)
    extra = list(state.constraints.extra_allergens)
    if tool_name in ("search_restaurants", "add_to_cart") and extra:
        provided = args.get("exclude_allergens")
        merged: list[str] = list(extra)
        if isinstance(provided, list):
            for item in provided:
                val = str(item).strip().lower()
                if val and val not in merged:
                    merged.append(val)
        args["exclude_allergens"] = merged
    if (
        tool_name == "preview_order"
        and "max_total" not in args
        and state.constraints.max_total is not None
    ):
        args["max_total"] = state.constraints.max_total
    if (
        tool_name == "add_to_cart"
        and state.constraints.diet_override is not None
        and args.get("diet") is None
        and state.constraints.diet_override != profile.diet
    ):
        args["diet"] = state.constraints.diet_override
    return args


def _db_history_to_llm_messages(rows: list[Any]) -> list[LLMMessage]:
    messages: list[LLMMessage] = []
    for row in rows:
        role = row.role
        content = row.content if isinstance(row.content, dict) else {}
        text = str(content.get("text") or "")
        if role in ("user", "assistant") and text:
            messages.append(LLMMessage(role=role, text=text))
    return messages


def _format_order_reply(output: McpToolOutput) -> str:
    order_id = output.data.get("order_id", "")
    total = output.data.get("total", "")
    eta = output.data.get("eta_minutes", "")
    status = output.data.get("status", "PLACED")
    return f"Order {order_id} is {status} (total Rs {total}, ETA {eta} min)."


def _apply_non_order_tool_to_state(
    state: ConversationState,
    *,
    tool_name: str,
    output: McpToolOutput,
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    current_turn: int,
) -> tuple[ConversationState, bool]:
    """Return updated state and whether a new preview was persisted."""
    if output.is_error:
        return state, False

    if tool_name in ("search_restaurants", "get_menu"):
        refs = _extract_result_refs(tool_name, output.data)
        return (
            ConversationState(
                turn=state.turn,
                constraints=state.constraints,
                last_results=refs or state.last_results,
                consent=state.consent,
                schema_version=state.schema_version,
            ),
            False,
        )

    if tool_name == "add_to_cart":
        next_consent = (
            require_edit(state.consent, reason="CART_MODIFIED")
            if state.consent.pending_preview is not None
            else state.consent
        )
        return (
            ConversationState(
                turn=state.turn,
                constraints=state.constraints,
                last_results=state.last_results,
                consent=next_consent,
                schema_version=state.schema_version,
            ),
            False,
        )

    if tool_name == "preview_order":
        cid = str(output.data.get("confirmation_id") or "").strip()
        expires_raw = str(output.data.get("expires_at") or "").strip()
        raw_cart = output.data.get("cart")
        cart_dict: dict[str, Any] = raw_cart if isinstance(raw_cart, dict) else {}
        total = int(cart_dict.get("total") or 0)
        cart_version = int(cart_dict.get("version") or 0)
        high_value = output.data.get("requires_high_value_confirmation")
        if cid and expires_raw and total > 0:
            expires_at = datetime.fromisoformat(expires_raw.replace("Z", "+00:00"))
            next_consent = record_preview(
                state.consent,
                confirmation_id=cid,
                user_id=str(user_id),
                session_id=str(session_id),
                cart_version=cart_version,
                turn=current_turn,
                total=total,
                expires_at=expires_at,
                server_high_value=bool(high_value) if high_value is not None else None,
            )
            return (
                ConversationState(
                    turn=state.turn,
                    constraints=state.constraints,
                    last_results=state.last_results,
                    consent=next_consent,
                    schema_version=state.schema_version,
                ),
                True,
            )

    return state, False


async def _dispatch_claimed_place_order(
    *,
    db_session: AsyncSession,
    commerce_client: CommerceClient,
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    current_turn: int,
    decision: ConsentDecision,
    call_id: str,
    now: datetime,
) -> tuple[McpToolOutput | None, ConversationState, ToolTraceEntry, str | None]:
    """Dispatch `place_order` AT MOST ONCE after `claim_consent_authorization_locked`.

    Never retries `place_order` automatically. Fails closed on uncertain errors.
    """
    assert decision.place_order_args is not None
    start = time.perf_counter()
    output: McpToolOutput | None = None
    uncertain_error = False
    try:
        output = await commerce_client.call_tool("place_order", decision.place_order_args)
    except Exception:
        uncertain_error = True
    duration_ms = round((time.perf_counter() - start) * 1000.0, 2)

    if uncertain_error or output is None:

        def _fail_closed(st: ConversationState) -> tuple[ConversationState, None]:
            next_consent = apply_place_order_outcome(
                st.consent,
                current_turn=current_turn,
                is_error=True,
                error_code="PLACEMENT_UNCERTAIN",
            )
            return (
                ConversationState(
                    turn=st.turn,
                    constraints=st.constraints,
                    last_results=st.last_results,
                    consent=next_consent,
                    schema_version=st.schema_version,
                ),
                None,
            )

        updated_state, _ = await update_conversation_state_locked(
            db_session,
            user_id=user_id,
            session_id=session_id,
            mutate_fn=_fail_closed,
            now=now,
        )
        await record_audit_event(
            db_session,
            user_id=user_id,
            action="place_order_dispatch",
            outcome="uncertain",
            code="PLACEMENT_UNCERTAIN",
            detail={"session_id": str(session_id), "turn": current_turn},
            at=now,
        )
        await db_session.commit()
        trace = ToolTraceEntry(
            call_id=call_id,
            name="place_order",
            ok=False,
            error_code="PLACEMENT_UNCERTAIN",
            duration_ms=duration_ms,
            arg_keys=_sanitized_arg_keys(decision.place_order_args),
        )
        return None, updated_state, trace, None

    order_id = str(output.data.get("order_id") or "") if not output.is_error else None

    def _apply_outcome(st: ConversationState) -> tuple[ConversationState, None]:
        next_consent = apply_place_order_outcome(
            st.consent,
            current_turn=current_turn,
            is_error=output.is_error,
            order_id=order_id,
            error_code=output.error_code,
        )
        next_constraints = (
            st.constraints if next_consent.state != ConsentState.PLACED else st.constraints
        )
        return (
            ConversationState(
                turn=st.turn,
                constraints=next_constraints,
                last_results=st.last_results,
                consent=next_consent,
                schema_version=st.schema_version,
            ),
            None,
        )

    updated_state, _ = await update_conversation_state_locked(
        db_session,
        user_id=user_id,
        session_id=session_id,
        mutate_fn=_apply_outcome,
        now=now,
    )
    await record_audit_event(
        db_session,
        user_id=user_id,
        action="place_order_dispatch",
        outcome="placed" if (not output.is_error and order_id) else "error",
        code=output.error_code,
        detail={"session_id": str(session_id), "turn": current_turn, "order_id": order_id},
        at=now,
    )
    await db_session.commit()

    trace = ToolTraceEntry(
        call_id=call_id,
        name="place_order",
        ok=not output.is_error,
        error_code=output.error_code,
        duration_ms=duration_ms,
        arg_keys=_sanitized_arg_keys(decision.place_order_args),
    )
    return output, updated_state, trace, (order_id if not output.is_error else None)


async def execute_direct_confirm(
    *,
    db_session: AsyncSession,
    commerce_client: CommerceClient,
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    current_cart_version: int | None = None,
    now: datetime | None = None,
) -> AgentTurnResult:
    """Execute a structured Confirm-button press through the consent gate WITHOUT the LLM."""
    current_time = now if now is not None else datetime.now(UTC)

    def _bump(st: ConversationState) -> tuple[ConversationState, int]:
        bumped = advance_turn(st)
        return bumped, bumped.turn

    state, current_turn = await update_conversation_state_locked(
        db_session,
        user_id=user_id,
        session_id=session_id,
        mutate_fn=_bump,
        now=current_time,
    )
    decision = await claim_consent_authorization_locked(
        db_session,
        user_id=user_id,
        session_id=session_id,
        current_turn=current_turn,
        now=current_time,
        is_confirm_button=True,
        current_cart_version=current_cart_version,
    )
    if not decision.allowed:
        final_state = await load_conversation_state(
            db_session, user_id=user_id, session_id=session_id, now=current_time
        )
        return AgentTurnResult(
            reply=decision.message,
            state=final_state,
            tool_trace=(
                ToolTraceEntry(
                    call_id="direct_confirm",
                    name="place_order",
                    ok=False,
                    error_code=decision.reason_code,
                    blocked_by_gate=True,
                ),
            ),
            stopped_reason=decision.reason_code,
        )

    output, final_state, trace, order_id = await _dispatch_claimed_place_order(
        db_session=db_session,
        commerce_client=commerce_client,
        user_id=user_id,
        session_id=session_id,
        current_turn=current_turn,
        decision=decision,
        call_id="direct_confirm",
        now=current_time,
    )
    if output is None:
        return AgentTurnResult(
            reply=_UNVERIFIED_ORDER_MSG,
            state=final_state,
            tool_trace=(trace,),
            stopped_reason="placement_uncertain",
        )
    if output.is_error:
        return AgentTurnResult(
            reply=str(output.data.get("message") or "Could not place the order."),
            state=final_state,
            tool_trace=(trace,),
            stopped_reason=output.error_code or "place_order_failed",
        )
    return AgentTurnResult(
        reply=_format_order_reply(output),
        state=final_state,
        tool_trace=(trace,),
        stopped_reason="order_placed",
        placed_order_id=order_id,
    )


async def run_agent_turn(
    *,
    db_session: AsyncSession,
    llm_provider: LLMProvider,
    commerce_client: CommerceClient,
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    profile: ProfilePromptContext,
    user_text: str,
    model: str = DEFAULT_GEMINI_MODEL,
    max_tool_calls: int = DEFAULT_MAX_TOOL_CALLS,
    max_arg_repairs: int = DEFAULT_MAX_ARG_REPAIRS,
    turn_timeout_seconds: float = DEFAULT_TURN_TIMEOUT_SECONDS,
    provider_max_retries: int = DEFAULT_LLM_MAX_RETRIES,
    now: datetime | None = None,
    on_event: EventCallback | None = None,
) -> AgentTurnResult:
    """Execute one bounded, consent-gated user turn strictly through MCP tools."""
    current_time = now if now is not None else datetime.now(UTC)
    cleaned_user_text = user_text.strip()
    detected_allergens = extract_mentioned_allergens(cleaned_user_text)

    # Short locked update: advance turn + tighten profile/message allergens before any network I/O.
    def _begin_turn(st: ConversationState) -> tuple[ConversationState, int]:
        merged = merge_constraints(
            st.constraints,
            profile_diet=profile.diet,
            profile_allergens=list(profile.allergens),
            extra_allergens=detected_allergens or None,
        )
        bumped = ConversationState(
            turn=st.turn + 1,
            constraints=merged,
            last_results=st.last_results,
            consent=st.consent,
            schema_version=st.schema_version,
        )
        return bumped, bumped.turn

    state, current_turn = await update_conversation_state_locked(
        db_session,
        user_id=user_id,
        session_id=session_id,
        mutate_fn=_begin_turn,
        now=current_time,
    )

    recent_rows = await load_recent_messages(
        db_session, user_id=user_id, session_id=session_id, limit=20
    )
    await append_chat_message(
        db_session,
        user_id=user_id,
        session_id=session_id,
        role="user",
        content={"text": cleaned_user_text},
    )
    messages: list[LLMMessage] = _db_history_to_llm_messages(recent_rows)
    messages.append(LLMMessage(role="user", text=cleaned_user_text))

    tool_trace: list[ToolTraceEntry] = []
    total_usage = LLMUsage()
    placed_order_id: str | None = None
    preview_created = False
    place_order_dispatched = False
    arg_repairs_used = 0
    tool_calls_executed = 0
    referentless_qty_turn = (
        not state.last_results
        and state.consent.pending_preview is None
        and _REFERENTLESS_QTY_RE.match(cleaned_user_text) is not None
    )
    referent_cart_checked = False
    referent_cart_empty = True
    stream_redactor = StreamingTextRedactor()
    streamed_raw_parts: list[str] = []
    streamed_any_text = False
    pending_step_separator = False
    finished = False
    final_result_cache: AgentTurnResult | None = None

    async def _emit(event_name: str, payload: dict[str, Any]) -> None:
        if on_event is not None:
            safe = sanitize_sse_event_payload(event_name, payload)
            if event_name == "tool_end":
                # Keep `name` strictly for downstream `format_sse_event` allowlist selection;
                # `format_sse_event` strips `name` from the emitted wire frame.
                tool_name = payload.get("name")
                if isinstance(tool_name, str) and tool_name:
                    safe["name"] = tool_name
            await on_event(event_name, safe)

    async def _emit_stream_chunk(raw_delta: str) -> None:
        nonlocal streamed_any_text, pending_step_separator
        if not raw_delta or on_event is None:
            return
        if pending_step_separator and raw_delta.strip():
            sep = "\n\n"
            pending_step_separator = False
            streamed_raw_parts.append(sep)
            streamed_any_text = True
            await _emit("token", {"text": sep})
        safe_chunk = stream_redactor.push(raw_delta)
        if safe_chunk:
            streamed_raw_parts.append(safe_chunk)
            streamed_any_text = True
            await _emit("token", {"text": safe_chunk})

    async def _flush_stream_redactor() -> None:
        nonlocal streamed_any_text
        if on_event is None:
            return
        tail = stream_redactor.flush()
        if tail:
            streamed_raw_parts.append(tail)
            streamed_any_text = True
            await _emit("token", {"text": tail})

    async def _finish(
        reply: str,
        stopped_reason: str,
        *,
        error_code: str | None = None,
    ) -> AgentTurnResult:
        nonlocal finished, final_result_cache
        if finished and final_result_cache is not None:
            return final_result_cache
        finished = True

        await _flush_stream_redactor()
        safe_reply = reply.strip() or "How would you like to proceed?"
        await append_chat_message(
            db_session,
            user_id=user_id,
            session_id=session_id,
            role="assistant",
            content={"text": safe_reply, "stopped_reason": stopped_reason},
            usage={
                "input_tokens": total_usage.input_tokens,
                "output_tokens": total_usage.output_tokens,
                "cached_tokens": total_usage.cached_tokens,
                "total_tokens": total_usage.total_tokens,
            },
        )
        latest = await load_conversation_state(
            db_session, user_id=user_id, session_id=session_id, now=current_time
        )
        if error_code is not None:
            await _emit("error", {"code": error_code, "message": safe_error_message(error_code)})
        elif not streamed_any_text:
            await _emit("token", {"text": safe_reply})
        await _emit(
            "done",
            {
                "usage": {
                    "input_tokens": total_usage.input_tokens,
                    "output_tokens": total_usage.output_tokens,
                    "cached_tokens": total_usage.cached_tokens,
                    "total_tokens": total_usage.total_tokens,
                },
                "consent_state": latest.consent.state.value,
                "awaiting": latest.awaiting,
                "stopped_reason": stopped_reason,
                "placed_order_id": placed_order_id,
            },
        )
        final_result_cache = AgentTurnResult(
            reply=safe_reply,
            state=latest,
            tool_trace=tuple(tool_trace),
            usage=total_usage,
            stopped_reason=stopped_reason,
            placed_order_id=placed_order_id,
            preview_created=preview_created,
        )
        return final_result_cache

    async def _execute_bounded() -> AgentTurnResult:
        nonlocal state, total_usage, placed_order_id, preview_created
        nonlocal place_order_dispatched, arg_repairs_used, tool_calls_executed
        nonlocal referent_cart_checked, referent_cart_empty, pending_step_separator

        tool_specs = await commerce_client.list_tools()
        spec_by_name: dict[str, ToolSpec] = {spec.name: spec for spec in tool_specs}

        while True:
            system_prompt = build_system_prompt(profile=profile, state=state)
            request = LLMRequest(
                system_prompt=system_prompt,
                messages=tuple(messages),
                tools=tuple(tool_specs),
                model=model,
                timeout_seconds=min(30.0, turn_timeout_seconds),
            )
            try:
                if on_event is not None:
                    response, step_streamed = await generate_stream_with_retry(
                        llm_provider,
                        request,
                        on_text_delta=_emit_stream_chunk,
                        max_retries=provider_max_retries,
                        allow_retry=not place_order_dispatched,
                    )
                    await _flush_stream_redactor()
                else:
                    response = await generate_with_retry(
                        llm_provider,
                        request,
                        max_retries=provider_max_retries,
                        allow_retry=not place_order_dispatched,
                    )
                    step_streamed = False
            except ProviderError as exc:
                if place_order_dispatched:
                    return await _finish(
                        _UNVERIFIED_ORDER_MSG,
                        "provider_error_after_dispatch",
                        error_code=exc.code,
                    )
                return await _finish(
                    f"I ran into an issue reaching the assistant ({exc.code}). Please try again.",
                    "provider_error",
                    error_code=exc.code,
                )

            total_usage = total_usage + response.usage
            if not response.tool_calls:
                final_text = (
                    "".join(streamed_raw_parts).strip() or response.text
                    if streamed_any_text
                    else response.text
                )
                return await _finish(final_text, "completed")

            if step_streamed:
                pending_step_separator = True

            messages.append(LLMMessage(role="assistant", text="", tool_calls=response.tool_calls))
            tool_results: list[ToolResultItem] = []

            for call in response.tool_calls:
                if tool_calls_executed >= max_tool_calls:
                    return await _finish(
                        "I have reached the maximum number of tool calls for this turn. "
                        "Please tell me how you would like to proceed.",
                        "tool_call_limit",
                        error_code="TOOL_CALL_LIMIT",
                    )

                spec = spec_by_name.get(call.name)
                if spec is None:
                    tool_trace.append(
                        ToolTraceEntry(
                            call_id=call.id,
                            name=call.name,
                            ok=False,
                            error_code="UNKNOWN_TOOL",
                            arg_keys=_sanitized_arg_keys(call.arguments),
                        )
                    )
                    await _emit(
                        "tool_end",
                        {
                            "id": call.id,
                            "name": call.name,
                            "ok": False,
                            "ms": 0.0,
                            "data": {},
                            "error_code": "UNKNOWN_TOOL",
                        },
                    )
                    tool_results.append(
                        ToolResultItem(
                            call_id=call.id,
                            name=call.name,
                            response={"ok": False, "code": "UNKNOWN_TOOL", "message": "Unknown."},
                        )
                    )
                    continue

                # Validate model arguments against discovered MCP schema (1 repair max).
                arg_err = validate_tool_arguments(spec, call.arguments)
                if arg_err is not None:
                    if arg_repairs_used < max_arg_repairs:
                        arg_repairs_used += 1
                        tool_trace.append(
                            ToolTraceEntry(
                                call_id=call.id,
                                name=call.name,
                                ok=False,
                                error_code="VALIDATION_ERROR",
                                repaired=True,
                                arg_keys=_sanitized_arg_keys(call.arguments),
                            )
                        )
                        tool_results.append(
                            ToolResultItem(
                                call_id=call.id,
                                name=call.name,
                                response={
                                    "ok": False,
                                    "code": "VALIDATION_ERROR",
                                    "message": arg_err,
                                },
                            )
                        )
                        continue
                    tool_trace.append(
                        ToolTraceEntry(
                            call_id=call.id,
                            name=call.name,
                            ok=False,
                            error_code="VALIDATION_ERROR",
                            arg_keys=_sanitized_arg_keys(call.arguments),
                        )
                    )
                    return await _finish(
                        "I could not form a valid tool request for that action. "
                        "Please rephrase what you would like to do.",
                        "invalid_arguments",
                        error_code="VALIDATION_ERROR",
                    )

                # Deterministic guard: block search/cart/order mutations on referent-less
                # quantity commands (e.g., "make it two") when state has no prior results and
                # the user's cart is empty. Never blocks concrete dish names or non-empty carts.
                if referentless_qty_turn and call.name in _REFERENT_GUARDED_TOOLS:
                    if not referent_cart_checked:
                        referent_cart_checked = True
                        if "view_cart" in spec_by_name:
                            try:
                                cart_out = await commerce_client.call_tool("view_cart", {})
                                raw_items = (
                                    cart_out.data.get("items")
                                    if not cart_out.is_error and isinstance(cart_out.data, dict)
                                    else None
                                )
                                referent_cart_empty = not bool(raw_items)
                            except Exception:
                                referent_cart_empty = True
                        else:
                            referent_cart_empty = True
                    if referent_cart_empty:
                        tool_trace.append(
                            ToolTraceEntry(
                                call_id=call.id,
                                name=call.name,
                                ok=False,
                                error_code="REFERENT_REQUIRED",
                                blocked_by_gate=True,
                                arg_keys=_sanitized_arg_keys(call.arguments),
                            )
                        )
                        await _emit(
                            "tool_end",
                            {
                                "id": call.id,
                                "name": call.name,
                                "ok": False,
                                "ms": 0.0,
                                "data": {},
                                "error_code": "REFERENT_REQUIRED",
                            },
                        )
                        return await _finish(_REFERENT_CLARIFICATION_MSG, "referent_required")

                # Mandatory consent gate for `place_order` (atomic row-locked claim!).
                if call.name == "place_order":
                    await _emit(
                        "tool_start",
                        {"id": call.id, "name": "place_order", "args": {}},
                    )
                    if place_order_dispatched:
                        tool_trace.append(
                            ToolTraceEntry(
                                call_id=call.id,
                                name="place_order",
                                ok=False,
                                error_code="DUPLICATE_DISPATCH_BLOCKED",
                                blocked_by_gate=True,
                                arg_keys=_sanitized_arg_keys(call.arguments),
                            )
                        )
                        await _emit(
                            "tool_end",
                            {
                                "id": call.id,
                                "name": "place_order",
                                "ok": False,
                                "ms": 0.0,
                                "data": {},
                                "error_code": "DUPLICATE_DISPATCH_BLOCKED",
                            },
                        )
                        tool_results.append(
                            ToolResultItem(
                                call_id=call.id,
                                name="place_order",
                                response={
                                    "ok": False,
                                    "code": "DUPLICATE_DISPATCH_BLOCKED",
                                    "message": "place_order was already dispatched this turn.",
                                },
                            )
                        )
                        continue

                    decision = await claim_consent_authorization_locked(
                        db_session,
                        user_id=user_id,
                        session_id=session_id,
                        current_turn=current_turn,
                        now=current_time,
                        user_text=cleaned_user_text,
                        model_arguments=call.arguments,
                    )
                    state = await load_conversation_state(
                        db_session, user_id=user_id, session_id=session_id, now=current_time
                    )
                    if not decision.allowed:
                        tool_trace.append(
                            ToolTraceEntry(
                                call_id=call.id,
                                name="place_order",
                                ok=False,
                                error_code=decision.reason_code,
                                blocked_by_gate=True,
                                arg_keys=_sanitized_arg_keys(call.arguments),
                            )
                        )
                        await _emit(
                            "tool_end",
                            {
                                "id": call.id,
                                "name": "place_order",
                                "ok": False,
                                "ms": 0.0,
                                "data": {},
                                "error_code": decision.reason_code,
                            },
                        )
                        tool_results.append(
                            ToolResultItem(
                                call_id=call.id,
                                name="place_order",
                                response={
                                    "ok": False,
                                    "code": decision.reason_code,
                                    "message": decision.message,
                                },
                            )
                        )
                        continue

                    place_order_dispatched = True
                    tool_calls_executed += 1
                    output, state, trace, placed_id = await _dispatch_claimed_place_order(
                        db_session=db_session,
                        commerce_client=commerce_client,
                        user_id=user_id,
                        session_id=session_id,
                        current_turn=current_turn,
                        decision=decision,
                        call_id=call.id,
                        now=current_time,
                    )
                    tool_trace.append(trace)
                    if output is None:
                        await _emit(
                            "tool_end",
                            {
                                "id": call.id,
                                "name": "place_order",
                                "ok": False,
                                "ms": trace.duration_ms,
                                "data": {},
                                "error_code": "PLACEMENT_UNCERTAIN",
                            },
                        )
                        return await _finish(
                            _UNVERIFIED_ORDER_MSG,
                            "placement_uncertain",
                            error_code="PLACEMENT_UNCERTAIN",
                        )
                    if placed_id is not None:
                        placed_order_id = placed_id
                    sanitized_order = _sanitize_tool_data(output.data)
                    order_end_payload: dict[str, Any] = {
                        "id": call.id,
                        "name": "place_order",
                        "ok": not output.is_error,
                        "ms": trace.duration_ms,
                        "data": sanitize_tool_end_data(
                            "place_order", sanitized_order, is_error=output.is_error
                        ),
                    }
                    if output.error_code is not None:
                        order_end_payload["error_code"] = output.error_code
                    await _emit("tool_end", order_end_payload)
                    tool_results.append(
                        ToolResultItem(
                            call_id=call.id,
                            name="place_order",
                            response={
                                "ok": not output.is_error,
                                "code": output.error_code,
                                "data": sanitized_order,
                            },
                        )
                    )
                    continue

                # Non-order MCP tool call (tightened against state & profile safety rules).
                safe_args = _tighten_tool_args(call.name, call.arguments, state, profile)
                await _emit(
                    "tool_start",
                    {
                        "id": call.id,
                        "name": call.name,
                        "args": sanitize_tool_start_args(call.name, safe_args),
                    },
                )
                tool_calls_executed += 1
                start = time.perf_counter()
                try:
                    output = await commerce_client.call_tool(call.name, safe_args)
                except Exception:
                    duration_ms = round((time.perf_counter() - start) * 1000.0, 2)
                    tool_trace.append(
                        ToolTraceEntry(
                            call_id=call.id,
                            name=call.name,
                            ok=False,
                            error_code="MCP_ERROR",
                            duration_ms=duration_ms,
                            arg_keys=_sanitized_arg_keys(safe_args),
                        )
                    )
                    await _emit(
                        "tool_end",
                        {
                            "id": call.id,
                            "name": call.name,
                            "ok": False,
                            "ms": duration_ms,
                            "data": {},
                            "error_code": "MCP_ERROR",
                        },
                    )
                    tool_results.append(
                        ToolResultItem(
                            call_id=call.id,
                            name=call.name,
                            response={
                                "ok": False,
                                "code": "MCP_ERROR",
                                "message": "Tool call failed due to a transport error.",
                            },
                        )
                    )
                    continue

                duration_ms = round((time.perf_counter() - start) * 1000.0, 2)
                tool_trace.append(
                    ToolTraceEntry(
                        call_id=call.id,
                        name=call.name,
                        ok=not output.is_error,
                        error_code=output.error_code,
                        duration_ms=duration_ms,
                        arg_keys=_sanitized_arg_keys(safe_args),
                    )
                )

                # Short locked update for state changes (no network I/O inside lock).
                tool_out: McpToolOutput = output

                def _mutate_after(
                    st: ConversationState,
                    _name: str = call.name,
                    _out: McpToolOutput = tool_out,
                ) -> tuple[ConversationState, bool]:
                    return _apply_non_order_tool_to_state(
                        st,
                        tool_name=_name,
                        output=_out,
                        user_id=user_id,
                        session_id=session_id,
                        current_turn=current_turn,
                    )

                state, made_preview = await update_conversation_state_locked(
                    db_session,
                    user_id=user_id,
                    session_id=session_id,
                    mutate_fn=_mutate_after,
                    now=current_time,
                )
                if made_preview:
                    preview_created = True

                # Sanitize untrusted tool output before returning to model as structured data.
                # Strip raw confirmation_id so the model never needs to echo or handle it.
                sanitized_data = _sanitize_tool_data(output.data)
                if call.name == "preview_order" and isinstance(sanitized_data, dict):
                    sanitized_data.pop("confirmation_id", None)

                end_payload: dict[str, Any] = {
                    "id": call.id,
                    "name": call.name,
                    "ok": not output.is_error,
                    "ms": duration_ms,
                    "data": sanitize_tool_end_data(
                        call.name, sanitized_data, is_error=output.is_error
                    ),
                }
                if output.error_code is not None:
                    end_payload["error_code"] = output.error_code
                await _emit("tool_end", end_payload)

                if made_preview and state.consent.pending_preview is not None:
                    prev = state.consent.pending_preview
                    await _emit(
                        "preview",
                        {
                            "total": prev.total,
                            "expires_at": prev.expires_at.isoformat(),
                            "high_value": prev.high_value,
                            "asked_twice": prev.asked_twice,
                            "cart_version": prev.cart_version,
                        },
                    )

                tool_results.append(
                    ToolResultItem(
                        call_id=call.id,
                        name=call.name,
                        response={
                            "ok": not output.is_error,
                            "code": output.error_code,
                            "data": sanitized_data,
                        },
                    )
                )

            messages.append(LLMMessage(role="tool", tool_results=tuple(tool_results)))

    try:
        return await asyncio.wait_for(_execute_bounded(), timeout=turn_timeout_seconds)
    except TimeoutError:
        if place_order_dispatched:
            # Fail closed on uncertain placement after timeout.
            def _timeout_fail_closed(st: ConversationState) -> tuple[ConversationState, None]:
                return (
                    ConversationState(
                        turn=st.turn,
                        constraints=st.constraints,
                        last_results=st.last_results,
                        consent=invalidate_pending(st.consent, reason="PLACEMENT_UNCERTAIN"),
                        schema_version=st.schema_version,
                    ),
                    None,
                )

            await update_conversation_state_locked(
                db_session,
                user_id=user_id,
                session_id=session_id,
                mutate_fn=_timeout_fail_closed,
                now=current_time,
            )
            return await _finish(
                _UNVERIFIED_ORDER_MSG,
                "turn_timeout_after_dispatch",
                error_code="TURN_TIMEOUT",
            )
        return await _finish(
            "This request took too long to finish. Please try again with a simpler request.",
            "turn_timeout",
            error_code="TURN_TIMEOUT",
        )


def format_tool_call_summary(call: ToolCall) -> str:
    """Return a compact, secret-free summary string for debugging/logs."""
    keys = sorted(k for k in call.arguments if k.lower() != "confirmation_id")
    return json.dumps({"name": call.name, "arg_keys": keys})
