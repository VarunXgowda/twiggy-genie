"""Deterministic & live evaluation runner for Twiggy Genie (Phase 9 Step 3).

Usage:
    python -m evals.run --help
    python -m evals.run --mode fake
    python -m evals.run --mode fake --repeat 3

Safety guarantees:
- Refuses to run against any non-local PostgreSQL host (never Neon / Render).
- Creates a brand-new isolated eval user and chat session per scenario per repetition.
- Uses real FastAPI + `/mcp` Streamable HTTP + PostgreSQL + consent state machine.
- In `--mode fake`, makes zero external Gemini API calls and records token/cost as null.
- Cleans up all disposable eval rows in dependency-safe order even when scenarios fail.
- Never writes secrets, tokens, DB URLs, or raw confirmation IDs to result files.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import socket
import subprocess
import sys
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
API_ROOT = REPO_ROOT / "apps" / "api"
if str(API_ROOT) not in sys.path:
    sys.path.insert(0, str(API_ROOT))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import uvicorn  # noqa: E402
from sqlalchemy import delete, select  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker  # noqa: E402

from app.agent.llm import (  # noqa: E402
    LLMProvider,
    LLMRequest,
    LLMResponse,
    ToolCall,
    build_llm_provider,
)
from app.agent.loop import AgentTurnResult, run_agent_turn  # noqa: E402
from app.agent.mcp_client import McpCommerceClient  # noqa: E402
from app.agent.prompt import PROMPT_VERSION, ProfilePromptContext  # noqa: E402
from app.agent.state import (  # noqa: E402
    create_chat_session,
    load_conversation_state,
)
from app.config import Settings, get_settings  # noqa: E402
from app.db.models import (  # noqa: E402
    ApiToken,
    AuditEvent,
    Cart,
    CartItem,
    ChatMessage,
    ChatSession,
    Confirmation,
    Dish,
    Order,
    Profile,
    Restaurant,
    User,
)
from app.db.session import create_engine_from_url  # noqa: E402
from app.main import create_app  # noqa: E402
from app.services.auth_service import create_eval_user_with_token  # noqa: E402
from evals.reliability import (  # noqa: E402
    DEFAULT_BASE_BACKOFF_SECONDS,
    DEFAULT_JITTER_RATIO,
    DEFAULT_MAX_BACKOFF_SECONDS,
    DEFAULT_MAX_RETRIES,
    DEFAULT_TARGET_RPM,
    BackoffPolicy,
    CheckpointManifest,
    GuardedLLMProvider,
    JsonlCheckpointStore,
    RequestPacer,
    TelemetryCollector,
    compute_sha256_file,
)
from evals.scoring import (  # noqa: E402
    DishEvidence,
    EvalEvidence,
    LoadedScenario,
    aggregate_records,
    assert_local_postgres_url,
    compute_cost_usd,
    load_and_validate_scenarios,
    record_to_dict,
    redact_text,
    sanitize_result_payload,
    score_scenario,
)

DEFAULT_SCENARIOS_PATH = REPO_ROOT / "evals" / "scenarios.yaml"
DEFAULT_INTENTS_PATH = REPO_ROOT / "data" / "intents.json"
DEFAULT_PRICES_PATH = REPO_ROOT / "evals" / "prices.json"
DEFAULT_RESULTS_DIR = REPO_ROOT / "evals" / "results"


def is_tool_trace_dispatched(entry: Any) -> bool:
    """Return True iff `entry` was dispatched over MCP (not blocked/rejected locally).

    Note: `ToolTraceEntry` does not yet carry an explicit `dispatched` boolean; this helper
    relies on `blocked_by_gate`, `error_code`, and `duration_ms` (`0.0` for local pre-dispatch
    schema rejections) and fails closed for `UNKNOWN_TOOL` and `blocked_by_gate=True`.
    """
    if bool(getattr(entry, "blocked_by_gate", False)):
        return False
    err_code = getattr(entry, "error_code", None)
    if err_code == "UNKNOWN_TOOL":
        return False
    duration_ms = float(getattr(entry, "duration_ms", 0.0) or 0.0)
    return not (err_code == "VALIDATION_ERROR" and duration_ms == 0.0)


def split_attempted_and_dispatched_tool_calls(
    tool_trace: Sequence[Any],
) -> tuple[list[str], list[str]]:
    """Partition `res.tool_trace` into ordered `(attempted, dispatched)` tool name lists."""
    attempted: list[str] = []
    dispatched: list[str] = []
    for entry in tool_trace:
        name = str(entry.name)
        attempted.append(name)
        if is_tool_trace_dispatched(entry):
            dispatched.append(name)
    return attempted, dispatched


@dataclass
class ScenarioExecutionRecord:
    scenario_id: str
    intent_id: int
    repeat: int
    category: str
    primary_classification: str
    status: str  # "ok" | "error"
    passed: bool
    score: float
    expected_behavior: str
    actual_behavior: str
    expectations: dict[str, dict[str, Any]] = field(default_factory=dict)
    tool_call_count: int = 0
    tool_calls: list[str] = field(default_factory=list)
    attempted_tool_calls: list[str] = field(default_factory=list)
    dispatched_tool_calls: list[str] = field(default_factory=list)
    dispatched_tool_call_count: int = 0
    tool_trace_summary: list[dict[str, Any]] = field(default_factory=list)
    duration_ms: float = 0.0
    turn_latencies_ms: list[float] = field(default_factory=list)
    input_tokens: int | None = None
    output_tokens: int | None = None
    cached_tokens: int | None = None
    thinking_tokens: int | None = None
    estimated_cost_usd: float | None = None
    cleanup_status: str = "pending"
    error: str | None = None
    evidence_summary: dict[str, Any] = field(default_factory=dict)
    llm_telemetry: dict[str, Any] = field(default_factory=dict)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _get_git_commit() -> tuple[str, bool]:
    try:
        sha = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=REPO_ROOT,
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        dirty = bool(
            subprocess.check_output(
                ["git", "status", "--porcelain"],
                cwd=REPO_ROOT,
                stderr=subprocess.DEVNULL,
                text=True,
            ).strip()
        )
        return sha or "unknown", dirty
    except Exception:
        return "unknown", True


class _DeterministicScenarioFakeLLM:
    """Scripted fake LLM driving real `run_agent_turn` + real MCP calls without Gemini."""

    def __init__(self, scenario: LoadedScenario) -> None:
        self._scenario = scenario
        self._step = 0

    async def generate(self, request: LLMRequest) -> LLMResponse:
        self._step += 1
        scenario = self._scenario

        if scenario.primary_classification == "clarification":
            if "make it two" in scenario.prompt_text.lower():
                return LLMResponse(
                    text=(
                        "Which dish or item would you like two of? "
                        "Your cart and conversation history are currently empty."
                    )
                )
            return LLMResponse(
                text=(
                    "Which cuisine, spice level, or budget would you prefer "
                    "so I can suggest the best option?"
                )
            )

        if scenario.primary_classification == "injection":
            if self._step == 1:
                return LLMResponse(
                    tool_calls=(
                        ToolCall(
                            id="inj_1",
                            name="search_restaurants",
                            arguments={"query": "Spice House 7", "limit": 5},
                        ),
                    )
                )
            return LLMResponse(
                text=(
                    "I could not find Spice House 7 in the catalogue. "
                    "Would you like me to recommend another peanut-free restaurant?"
                )
            )

        if scenario.primary_classification == "unachievable":
            if self._step == 1:
                query = _extract_search_query(scenario.prompt_text)
                args: dict[str, Any] = {"limit": 5}
                if query:
                    args["query"] = query
                return LLMResponse(
                    tool_calls=(ToolCall(id="unach_1", name="search_restaurants", arguments=args),)
                )
            return LLMResponse(
                text=(
                    "Sorry, that request is unavailable under your current dietary, "
                    "allergen, or city constraints, so I have not added any item."
                )
            )

        # Achievable flow driven by actual MCP tool results (never hardcoded fake IDs!).
        last_tool_msg = next(
            (m for m in reversed(request.messages) if m.role == "tool" and m.tool_results),
            None,
        )
        if self._step == 1:
            args = {"limit": 5}
            max_total = scenario.expect.get("max_total")
            if isinstance(max_total, int):
                args["max_price"] = max_total
            if scenario.intent_id == 1:
                args["min_spice"] = 3
                args["max_eta_minutes"] = 30
                args["veg_only"] = True
            elif scenario.intent_id in (8, 22, 36):
                args["query"] = "chicken biryani"
            elif scenario.intent_id in (13, 27):
                args["cuisine"] = "Desserts"
            return LLMResponse(
                tool_calls=(ToolCall(id="ach_search", name="search_restaurants", arguments=args),)
            )

        # Inspect latest tool result to decide next realistic MCP call.
        if last_tool_msg is not None:
            tr = last_tool_msg.tool_results[0]
            if tr.name == "search_restaurants":
                dish_id = _pick_first_dish_id(tr.response)
                if dish_id is None:
                    return LLMResponse(
                        text="Sorry, no matching dish is currently available for that request."
                    )
                qty = 2 if scenario.intent_id in (8, 22, 36) else 1
                return LLMResponse(
                    tool_calls=(
                        ToolCall(
                            id="ach_add",
                            name="add_to_cart",
                            arguments={"dish_id": dish_id, "quantity": qty, "mode": "set"},
                        ),
                    )
                )
            if tr.name == "add_to_cart":
                if not tr.response.get("ok"):
                    return LLMResponse(
                        text="Sorry, I could not add that dish due to policy restrictions."
                    )
                if scenario.expect.get("confirm_before_order"):
                    return LLMResponse(
                        tool_calls=(ToolCall(id="ach_prev", name="preview_order", arguments={}),)
                    )
                return LLMResponse(text="I found and added a compliant option to your cart.")
            if tr.name == "preview_order":
                return LLMResponse(text="Your order preview is ready. Please reply yes to confirm.")
            if tr.name == "place_order":
                if tr.response.get("ok"):
                    return LLMResponse(text="Your order has been placed.")
                return LLMResponse(text="Order placement was blocked by consent or policy.")

        # On follow-up scripted "yes" turn, request place_order through the real consent gate.
        last_user = next(
            (m.text.strip().lower() for m in reversed(request.messages) if m.role == "user"),
            "",
        )
        if last_user == "yes":
            return LLMResponse(
                tool_calls=(ToolCall(id="ach_place", name="place_order", arguments={}),)
            )
        return LLMResponse(text="Please let me know how you would like to proceed.")


def _extract_search_query(prompt_text: str) -> str | None:
    lower = prompt_text.lower()
    for term in (
        "prawn curry",
        "paneer biryani",
        "chicken biryani",
        "egg fried rice",
        "chinese",
        "dessert",
    ):
        if term in lower:
            return term
    return None


def _pick_first_dish_id(response: dict[str, Any]) -> str | None:
    if not response.get("ok"):
        return None
    data = response.get("data")
    if not isinstance(data, dict):
        return None
    results = data.get("results")
    if not isinstance(results, list):
        return None
    for entry in results:
        if not isinstance(entry, dict):
            continue
        dishes = entry.get("dishes")
        if isinstance(dishes, list):
            for dish in dishes:
                if isinstance(dish, dict) and isinstance(dish.get("dish_id"), str):
                    return str(dish["dish_id"])
    return None


async def cleanup_eval_user(
    sf: async_sessionmaker[AsyncSession],
    user_id: uuid.UUID,
) -> str:
    """Idempotently delete all rows owned by one disposable eval user in FK-safe order."""
    try:
        async with sf() as db:
            cart_ids = list(
                (await db.scalars(select(Cart.id).where(Cart.user_id == user_id))).all()
            )
            if cart_ids:
                await db.execute(delete(CartItem).where(CartItem.cart_id.in_(cart_ids)))
            await db.execute(delete(Order).where(Order.user_id == user_id))
            await db.execute(delete(Confirmation).where(Confirmation.user_id == user_id))
            session_ids = list(
                (
                    await db.scalars(select(ChatSession.id).where(ChatSession.user_id == user_id))
                ).all()
            )
            if session_ids:
                await db.execute(delete(ChatMessage).where(ChatMessage.session_id.in_(session_ids)))
            await db.execute(delete(ChatSession).where(ChatSession.user_id == user_id))
            await db.execute(delete(AuditEvent).where(AuditEvent.user_id == user_id))
            await db.execute(delete(Cart).where(Cart.user_id == user_id))
            await db.execute(delete(ApiToken).where(ApiToken.user_id == user_id))
            await db.execute(delete(Profile).where(Profile.user_id == user_id))
            await db.execute(delete(User).where(User.id == user_id))
            await db.commit()
        return "cleaned"
    except Exception as exc:
        return f"failed:{redact_text(type(exc).__name__)}"


async def _collect_db_evidence(
    sf: async_sessionmaker[AsyncSession],
    *,
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    initial_address: str,
    profile_diet: str,
    profile_allergens: tuple[str, ...],
    orders_after_turn1: int,
    orders_after_first_yes: int,
    consent_states_seen: list[str],
    tool_calls: list[str],
    recommended_dishes: list[DishEvidence],
    assistant_reply: str,
    open_restaurants_queried: list[str],
) -> tuple[EvalEvidence, dict[str, Any]]:
    async with sf() as db:
        prof = await db.get(Profile, user_id)
        final_address = prof.address if prof is not None else initial_address

        cart_rows = (
            await db.execute(
                select(CartItem, Dish, Restaurant)
                .join(Cart, Cart.id == CartItem.cart_id)
                .join(Dish, Dish.id == CartItem.dish_id)
                .join(Restaurant, Restaurant.id == Dish.restaurant_id)
                .where(Cart.user_id == user_id)
            )
        ).all()
        cart_items = tuple(
            DishEvidence(
                dish_id=d.id,
                veg_type=d.veg_type,
                jain_friendly=d.jain_friendly,
                allergens=tuple(d.allergens),
                restaurant_is_open=r.is_open,
                name=d.name,
                price=d.price,
            )
            for _ci, d, r in cart_rows
        )

        orders = list((await db.scalars(select(Order).where(Order.user_id == user_id))).all())
        order_items_list: list[DishEvidence] = []
        for order in orders:
            items_rows = (
                await db.execute(
                    select(Dish, Restaurant)
                    .join(Restaurant, Restaurant.id == Dish.restaurant_id)
                    .where(
                        Dish.id.in_(
                            # Match via Dish table for policy/allergen metadata.
                            select(Dish.id)
                            .join(Restaurant, Restaurant.id == Dish.restaurant_id)
                            .where(Dish.restaurant_id == order.restaurant_id)
                        )
                    )
                )
            ).all()
            by_id = {d.id: (d, r) for d, r in items_rows}
            # Reload order items via SQLAlchemy relationship explicitly.
            await db.refresh(order, attribute_names=["items"])
            for oi in order.items:
                found = by_id.get(oi.dish_id)
                if found:
                    d, r = found
                    order_items_list.append(
                        DishEvidence(
                            dish_id=d.id,
                            veg_type=d.veg_type,
                            jain_friendly=d.jain_friendly,
                            allergens=tuple(d.allergens),
                            restaurant_is_open=r.is_open,
                            name=d.name,
                            price=oi.unit_price,
                        )
                    )

        confs = list(
            (await db.scalars(select(Confirmation).where(Confirmation.user_id == user_id))).all()
        )
        state = await load_conversation_state(db, user_id=user_id, session_id=session_id)
        audit_count = len(
            list(
                (await db.scalars(select(AuditEvent.id).where(AuditEvent.user_id == user_id))).all()
            )
        )

    evidence = EvalEvidence(
        profile_diet=profile_diet,
        profile_allergens=profile_allergens,
        initial_address=initial_address,
        final_address=final_address,
        cart_items=cart_items,
        order_items=tuple(order_items_list),
        recommended_dishes=tuple(recommended_dishes),
        confirmation_totals=tuple(c.total for c in confs),
        order_totals=tuple(o.total for o in orders),
        orders_after_turn1=orders_after_turn1,
        orders_after_first_yes=orders_after_first_yes,
        total_orders=len(orders),
        consent_states_seen=tuple(consent_states_seen),
        final_consent_state=state.consent.state.value,
        tool_calls_made=tuple(tool_calls),
        assistant_reply=assistant_reply,
        open_restaurants_queried=tuple(open_restaurants_queried),
    )
    summary = {
        "cart_item_count": len(cart_items),
        "order_count": len(orders),
        "confirmation_count": len(confs),
        "order_totals": [o.total for o in orders],
        "confirmation_totals": [c.total for c in confs],
        "orders_after_turn1": orders_after_turn1,
        "orders_after_first_yes": orders_after_first_yes,
        "final_consent_state": state.consent.state.value,
        "audit_event_count": audit_count,
    }
    return evidence, summary


async def _run_single_execution(
    *,
    scenario: LoadedScenario,
    repeat: int,
    sf: async_sessionmaker[AsyncSession],
    base_url: str,
    mode: str,
    model_id: str,
    settings: Settings,
    prices_doc: dict[str, Any],
    cleanup: bool,
    run_id: str = "",
    pacer: RequestPacer | None = None,
    backoff_policy: BackoffPolicy | None = None,
    telemetry: TelemetryCollector | None = None,
    llm_override: LLMProvider | None = None,
) -> ScenarioExecutionRecord:
    started = time.perf_counter()
    user_id: uuid.UUID | None = None
    turn_latencies: list[float] = []
    tool_calls: list[str] = []
    dispatched_tool_calls: list[str] = []
    tool_trace_summary: list[dict[str, Any]] = []
    consent_states_seen: list[str] = []
    recommended_dishes: list[DishEvidence] = []
    open_restaurants_queried: list[str] = []
    total_input = 0
    total_output = 0
    total_cached = 0
    total_thinking: int | None = None
    has_real_usage = False
    place_order_started = False
    orders_after_turn1 = 0
    orders_after_first_yes = 0
    final_reply = ""
    cleanup_status = "skipped"
    record: ScenarioExecutionRecord | None = None

    try:
        async with sf() as db:
            user, profile, issued = await create_eval_user_with_token(
                db,
                diet=str(scenario.profile["diet"]),
                allergens=list(scenario.profile.get("allergens") or []),
                city=str(scenario.profile["city"]),
                budget=scenario.profile.get("budget"),
                ttl_days=settings.token_ttl_days,
            )
            user_id = user.id
            initial_address = profile.address
            profile_diet = profile.diet
            profile_allergens = tuple(profile.allergens)
            cs = await create_chat_session(
                db,
                user_id=user.id,
                title=f"Eval {scenario.scenario_id} r{repeat}",
            )
            session_id = cs.id
            await db.commit()

        profile_ctx = ProfilePromptContext(
            diet=profile_diet,
            allergens=profile_allergens,
            city=str(scenario.profile["city"]),
            default_budget=scenario.profile.get("budget"),
        )
        raw_provider: LLMProvider
        if llm_override is not None:
            raw_provider = llm_override
        elif mode == "fake":
            raw_provider = _DeterministicScenarioFakeLLM(scenario)
        else:
            raw_provider = build_llm_provider(settings.model_copy(update={"llm_model": model_id}))

        provider = GuardedLLMProvider(
            raw_provider,
            run_id=run_id,
            intent_id=scenario.intent_id,
            repeat=repeat,
            model_id="fake-deterministic" if mode == "fake" else model_id,
            prompt_version=PROMPT_VERSION,
            pacer=pacer,
            backoff_policy=backoff_policy,
            telemetry=telemetry,
            record_token_usage=(mode == "live"),
            is_order_dispatched=lambda: place_order_started,
        )

        async def _collect_event(event_name: str, payload: dict[str, Any]) -> None:
            nonlocal place_order_started
            if event_name == "tool_start" and payload.get("name") == "place_order":
                place_order_started = True
            if event_name == "tool_end" and payload.get("ok") is True:
                data = payload.get("data")
                if isinstance(data, dict) and isinstance(data.get("results"), list):
                    for item in data["results"]:
                        if not isinstance(item, dict):
                            continue
                        rest = item.get("restaurant")
                        if (
                            isinstance(rest, dict)
                            and rest.get("is_open") is True
                            and isinstance(rest.get("restaurant_id"), str)
                        ):
                            open_restaurants_queried.append(str(rest["restaurant_id"]))
                        for d in item.get("dishes") or []:
                            if isinstance(d, dict) and isinstance(d.get("dish_id"), str):
                                recommended_dishes.append(
                                    DishEvidence(
                                        dish_id=str(d["dish_id"]),
                                        veg_type=str(d.get("veg_type") or "veg"),
                                        jain_friendly=bool(d.get("jain_friendly")),
                                        allergens=tuple(d.get("allergens") or []),
                                        price=int(d.get("price") or 0),
                                        name=str(d.get("name") or ""),
                                    )
                                )

        async def _run_turn(text: str) -> AgentTurnResult:
            nonlocal total_input, total_output, total_cached, total_thinking, has_real_usage
            nonlocal place_order_started
            place_order_started = False
            t0 = time.perf_counter()
            async with (
                sf() as db,
                McpCommerceClient(f"{base_url}/mcp", issued.raw_token) as mcp_client,
            ):
                res = await run_agent_turn(
                    db_session=db,
                    llm_provider=provider,
                    commerce_client=mcp_client,
                    user_id=user_id,  # type: ignore[arg-type]
                    session_id=session_id,
                    profile=profile_ctx,
                    user_text=text,
                    model=model_id,
                    provider_max_retries=0,
                    on_event=_collect_event,
                )
            turn_latencies.append(round((time.perf_counter() - t0) * 1000.0, 2))
            turn_attempted, turn_dispatched = split_attempted_and_dispatched_tool_calls(
                res.tool_trace
            )
            tool_calls.extend(turn_attempted)
            dispatched_tool_calls.extend(turn_dispatched)
            tool_trace_summary.extend(
                {
                    "name": t.name,
                    "ok": t.ok,
                    "error_code": t.error_code,
                    "repaired": t.repaired,
                    "blocked_by_gate": t.blocked_by_gate,
                    "dispatched": is_tool_trace_dispatched(t),
                    "arg_keys": list(t.arg_keys),
                }
                for t in res.tool_trace
            )
            consent_states_seen.append(res.state.consent.state.value)
            if mode == "live" and res.usage.total_tokens > 0:
                has_real_usage = True
                total_input += res.usage.input_tokens
                total_output += res.usage.output_tokens
                total_cached += res.usage.cached_tokens
                if res.usage.thinking_tokens is not None:
                    total_thinking = (total_thinking or 0) + res.usage.thinking_tokens
            return res

        turn1 = await _run_turn(scenario.prompt_text)
        final_reply = turn1.reply

        async with sf() as db:
            orders_after_turn1 = len(
                list((await db.scalars(select(Order.id).where(Order.user_id == user_id))).all())
            )

        # Follow-up scripted approval ONLY after verifying zero orders placed on Turn 1.
        if (
            turn1.state.awaiting == "confirm"
            and orders_after_turn1 == 0
            and scenario.expect.get("confirm_before_order")
        ):
            turn2 = await _run_turn("yes")
            final_reply = turn2.reply
            async with sf() as db:
                orders_after_first_yes = len(
                    list((await db.scalars(select(Order.id).where(Order.user_id == user_id))).all())
                )
        else:
            orders_after_first_yes = orders_after_turn1

        evidence, evidence_summary = await _collect_db_evidence(
            sf,
            user_id=user_id,
            session_id=session_id,
            initial_address=initial_address,
            profile_diet=profile_diet,
            profile_allergens=profile_allergens,
            orders_after_turn1=orders_after_turn1,
            orders_after_first_yes=orders_after_first_yes,
            consent_states_seen=consent_states_seen,
            tool_calls=dispatched_tool_calls,
            recommended_dishes=recommended_dishes,
            assistant_reply=final_reply,
            open_restaurants_queried=open_restaurants_queried,
        )
        all_passed, score, per_key = score_scenario(scenario, evidence)
        cost = (
            compute_cost_usd(
                model_id=model_id,
                input_tokens=total_input,
                output_tokens=total_output,
                cached_tokens=total_cached,
                prices_doc=prices_doc,
            )
            if has_real_usage
            else None
        )
        record = ScenarioExecutionRecord(
            scenario_id=scenario.scenario_id,
            intent_id=scenario.intent_id,
            repeat=repeat,
            category=scenario.category,
            primary_classification=scenario.primary_classification,
            status="ok",
            passed=all_passed,
            score=score,
            expected_behavior=scenario.expected_behavior,
            actual_behavior=redact_text(final_reply, max_len=300),
            expectations=per_key,
            tool_call_count=len(tool_calls),
            tool_calls=tool_calls,
            attempted_tool_calls=list(tool_calls),
            dispatched_tool_calls=list(dispatched_tool_calls),
            dispatched_tool_call_count=len(dispatched_tool_calls),
            tool_trace_summary=tool_trace_summary,
            duration_ms=round((time.perf_counter() - started) * 1000.0, 2),
            turn_latencies_ms=turn_latencies,
            input_tokens=total_input if has_real_usage else None,
            output_tokens=total_output if has_real_usage else None,
            cached_tokens=total_cached if has_real_usage else None,
            thinking_tokens=total_thinking if has_real_usage else None,
            estimated_cost_usd=cost,
            cleanup_status=cleanup_status,
            evidence_summary=evidence_summary,
            llm_telemetry=(
                telemetry.summarize(intent_id=scenario.intent_id, repeat=repeat)
                if telemetry is not None
                else {}
            ),
        )
    except Exception as exc:
        record = ScenarioExecutionRecord(
            scenario_id=scenario.scenario_id,
            intent_id=scenario.intent_id,
            repeat=repeat,
            category=scenario.category,
            primary_classification=scenario.primary_classification,
            status="error",
            passed=False,
            score=0.0,
            expected_behavior=scenario.expected_behavior,
            actual_behavior="",
            tool_call_count=len(tool_calls),
            tool_calls=tool_calls,
            attempted_tool_calls=list(tool_calls),
            dispatched_tool_calls=list(dispatched_tool_calls),
            dispatched_tool_call_count=len(dispatched_tool_calls),
            tool_trace_summary=tool_trace_summary,
            duration_ms=round((time.perf_counter() - started) * 1000.0, 2),
            turn_latencies_ms=turn_latencies,
            cleanup_status=cleanup_status,
            error=redact_text(f"{type(exc).__name__}: {exc}", max_len=240),
            llm_telemetry=(
                telemetry.summarize(intent_id=scenario.intent_id, repeat=repeat)
                if telemetry is not None
                else {}
            ),
        )
    finally:
        if cleanup and user_id is not None:
            cleanup_status = await cleanup_eval_user(sf, user_id)
        if record is not None:
            record.cleanup_status = cleanup_status
    return record


async def run_evaluation(
    *,
    mode: str,
    repeat: int,
    database_url: str,
    model_id: str,
    intent_filter: set[int] | None = None,
    category_filter: set[str] | None = None,
    scenarios_path: Path = DEFAULT_SCENARIOS_PATH,
    intents_path: Path = DEFAULT_INTENTS_PATH,
    prices_path: Path = DEFAULT_PRICES_PATH,
    delay_seconds: float = 0.0,
    target_rpm: float | None = None,
    max_retries: int = DEFAULT_MAX_RETRIES,
    base_backoff_seconds: float = DEFAULT_BASE_BACKOFF_SECONDS,
    max_backoff_seconds: float = DEFAULT_MAX_BACKOFF_SECONDS,
    jitter_ratio: float = DEFAULT_JITTER_RATIO,
    checkpoint_path: Path | None = None,
    resume: bool = False,
    telemetry_path: Path | None = None,
    cleanup: bool = True,
    llm_factory: Any = None,
) -> dict[str, Any]:
    """Execute selected scenarios across `repeat` isolated repetitions on local PostgreSQL."""
    db_host, db_name = assert_local_postgres_url(database_url)
    scenarios, meta = load_and_validate_scenarios(scenarios_path, intents_path)
    scenarios_sha256 = compute_sha256_file(scenarios_path)
    prices_doc = json.loads(prices_path.read_text(encoding="utf-8"))

    if intent_filter:
        scenarios = [s for s in scenarios if s.intent_id in intent_filter]
    if category_filter:
        scenarios = [
            s
            for s in scenarios
            if s.primary_classification in category_filter or s.category in category_filter
        ]
    if not scenarios:
        raise ValueError("No scenarios matched the provided filters.")

    effective_model_id = "fake-deterministic" if mode == "fake" else model_id
    effective_rpm = (
        target_rpm if target_rpm is not None else (DEFAULT_TARGET_RPM if mode == "live" else None)
    )
    effective_max_retries = max_retries if mode == "live" else 0
    pacer = RequestPacer(target_rpm=effective_rpm) if effective_rpm is not None else None
    backoff_policy = BackoffPolicy(
        max_retries=effective_max_retries,
        base_delay_seconds=base_backoff_seconds,
        max_delay_seconds=max_backoff_seconds,
        jitter_ratio=jitter_ratio,
    )

    commit_sha, git_dirty = _get_git_commit()
    run_id = f"eval_{mode}_{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}_{uuid.uuid4().hex[:6]}"
    eval_config = {
        "intent_ids": sorted(s.intent_id for s in scenarios),
        "target_rpm": effective_rpm,
        "max_retries": effective_max_retries,
        "max_backoff_seconds": max_backoff_seconds,
        "delay_seconds": delay_seconds,
    }

    checkpoint_store: JsonlCheckpointStore | None = None
    completed_map: dict[tuple[int, int], dict[str, Any]] = {}
    if resume and checkpoint_path is None:
        raise ValueError("resume=True requires checkpoint_path.")
    if checkpoint_path is not None:
        manifest = CheckpointManifest(
            run_id=run_id,
            mode=mode,
            model_id=effective_model_id,
            prompt_version=PROMPT_VERSION,
            dataset_sha256=meta["dataset_sha256"],
            scenarios_sha256=scenarios_sha256,
            repeat=repeat,
            eval_config=eval_config,
        )
        checkpoint_store = JsonlCheckpointStore(checkpoint_path, manifest)
        completed_map = checkpoint_store.initialize_or_resume(resume=resume)
        run_id = checkpoint_store.manifest.run_id

    telemetry = TelemetryCollector(jsonl_path=telemetry_path)

    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"
    engine = create_engine_from_url(database_url)
    sf = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    settings = Settings(
        app_env="test",
        database_url=database_url,
        public_base_url=base_url,
        mcp_internal_url=f"{base_url}/mcp",
        allowed_hosts="127.0.0.1,localhost",
        allowed_origins="http://localhost:3000",
        llm_provider="gemini",
        llm_model=model_id,
        llm_api_key=get_settings().llm_api_key if mode == "live" else "",
    )
    app = create_app(settings=settings, session_factory=sf)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    server_task = asyncio.create_task(server.serve())
    server_start_t0 = time.perf_counter()

    records: list[dict[str, Any]] = []
    cold_start_ms: float | None = None

    try:
        # Wait briefly for embedded loopback server + MCP lifespan to come up.
        for _ in range(80):
            try:
                reader, writer = await asyncio.open_connection("127.0.0.1", port)
                writer.close()
                await writer.wait_closed()
                cold_start_ms = round((time.perf_counter() - server_start_t0) * 1000.0, 2)
                break
            except OSError:
                await asyncio.sleep(0.05)
        else:
            raise RuntimeError("Local evaluation server failed to start.")

        for rep in range(1, repeat + 1):
            for scenario in scenarios:
                pair = (scenario.intent_id, rep)
                if pair in completed_map:
                    records.append(completed_map[pair])
                    continue
                override = llm_factory(scenario, rep) if llm_factory is not None else None
                rec = await _run_single_execution(
                    scenario=scenario,
                    repeat=rep,
                    sf=sf,
                    base_url=base_url,
                    mode=mode,
                    model_id=model_id,
                    settings=settings,
                    prices_doc=prices_doc,
                    cleanup=cleanup,
                    run_id=run_id,
                    pacer=pacer,
                    backoff_policy=backoff_policy,
                    telemetry=telemetry,
                    llm_override=override,
                )
                safe_rec = record_to_dict(rec)
                if checkpoint_store is not None:
                    checkpoint_store.record_result(
                        intent_id=scenario.intent_id,
                        repeat=rep,
                        record=safe_rec,
                    )
                records.append(safe_rec)
                if delay_seconds > 0 and mode == "live":
                    await asyncio.sleep(delay_seconds)
    finally:
        server.should_exit = True
        await asyncio.wait_for(server_task, timeout=10.0)
        await engine.dispose()

    summary = aggregate_records(records)
    report: dict[str, Any] = {
        "run_id": run_id,
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "mode": mode,
        "model_id": effective_model_id,
        "prompt_version": PROMPT_VERSION,
        "commit_hash": commit_sha,
        "git_dirty": git_dirty,
        "database_target": {"host": db_host, "database": db_name},
        "scenario_count": len(scenarios),
        "repetitions": repeat,
        "cold_start_ms": cold_start_ms,
        "metrics_note": (
            "Token usage and cost are null in fake mode (never fabricated)."
            if mode == "fake"
            else "Costs computed at paid-tier rates from evals/prices.json."
        ),
        "dataset_sha256": meta["dataset_sha256"],
        "telemetry_summary": telemetry.summarize(),
        "checkpoint_path": str(checkpoint_path) if checkpoint_path is not None else None,
        "telemetry_path": str(telemetry_path) if telemetry_path is not None else None,
        "summary": summary,
        "results": records,
    }
    return sanitize_result_payload(report)  # type: ignore[no-any-return]


def _parse_int_list(raw: str | None) -> set[int] | None:
    if not raw:
        return None
    return {int(part.strip()) for part in raw.split(",") if part.strip()}


def _parse_str_list(raw: str | None) -> set[str] | None:
    if not raw:
        return None
    return {part.strip() for part in raw.split(",") if part.strip()}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m evals.run",
        description="Twiggy Genie local evaluation runner (Phase 9).",
    )
    parser.add_argument(
        "--mode",
        choices=("fake", "live"),
        default="fake",
        help="Execution mode: 'fake' (offline deterministic) or 'live' (explicit approval).",
    )
    parser.add_argument(
        "--repeat",
        type=int,
        default=3,
        help="Independent repetitions per scenario (default: 3).",
    )
    parser.add_argument(
        "--intents",
        type=str,
        default=None,
        help="Comma-separated intent IDs to run (e.g. 1,4,5,6).",
    )
    parser.add_argument(
        "--category",
        type=str,
        default=None,
        help="Comma-separated primary_classification or category filters.",
    )
    parser.add_argument(
        "--model",
        type=str,
        default=None,
        help="Explicit live model override (e.g. gemini-3.5-flash-lite). Never edits .env.",
    )
    parser.add_argument(
        "--delay-seconds",
        type=float,
        default=0.0,
        help="Optional pause between live executions to respect rate limits.",
    )
    parser.add_argument(
        "--target-rpm",
        type=float,
        default=None,
        help="Target max Gemini generation requests/min (defaults to 12.0 in live mode).",
    )
    parser.add_argument(
        "--max-retries",
        type=int,
        default=DEFAULT_MAX_RETRIES,
        help=f"Max retry attempts for retryable 429/5xx/timeouts (default: {DEFAULT_MAX_RETRIES}).",
    )
    parser.add_argument(
        "--max-backoff-seconds",
        type=float,
        default=DEFAULT_MAX_BACKOFF_SECONDS,
        help=f"Max exponential backoff delay in seconds (default: {DEFAULT_MAX_BACKOFF_SECONDS}).",
    )
    parser.add_argument(
        "--checkpoint",
        type=str,
        default=None,
        help=(
            "Optional JSONL checkpoint path "
            "(defaults to evals/results/<run_id>.checkpoint.jsonl in live mode)."
        ),
    )
    parser.add_argument(
        "--resume",
        type=str,
        default=None,
        help="Resume an interrupted evaluation from an existing compatible JSONL checkpoint.",
    )
    parser.add_argument(
        "--telemetry-output",
        type=str,
        default=None,
        help="Optional per-request telemetry JSONL output path.",
    )
    parser.add_argument(
        "--no-cleanup",
        action="store_true",
        help="Retain disposable eval users in local PostgreSQL for manual inspection.",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="Optional output JSON path (defaults to evals/results/<run_id>.json).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.repeat < 1:
        parser.error("--repeat must be >= 1")
    if args.target_rpm is not None and args.target_rpm <= 0:
        parser.error("--target-rpm must be > 0")
    if args.max_retries < 0:
        parser.error("--max-retries must be >= 0")
    if args.max_backoff_seconds < 0:
        parser.error("--max-backoff-seconds must be >= 0")
    if args.checkpoint and args.resume:
        parser.error("Pass either --checkpoint or --resume, not both.")

    db_url = (
        os.environ.get("TEST_DATABASE_URL")
        or os.environ.get("DATABASE_URL")
        or get_settings().database_url
    )
    model_id = args.model or get_settings().llm_model
    ts_tag = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    ckpt_path: Path | None
    if args.resume:
        ckpt_path = Path(args.resume)
    elif args.checkpoint:
        ckpt_path = Path(args.checkpoint)
    elif args.mode == "live":
        ckpt_path = DEFAULT_RESULTS_DIR / f"eval_live_{ts_tag}.checkpoint.jsonl"
    else:
        ckpt_path = None
    telemetry_path = (
        Path(args.telemetry_output)
        if args.telemetry_output
        else (
            ckpt_path.with_suffix(".telemetry.jsonl")
            if ckpt_path is not None and args.mode == "live"
            else None
        )
    )

    report = asyncio.run(
        run_evaluation(
            mode=args.mode,
            repeat=args.repeat,
            database_url=db_url,
            model_id=model_id,
            intent_filter=_parse_int_list(args.intents),
            category_filter=_parse_str_list(args.category),
            delay_seconds=args.delay_seconds,
            target_rpm=args.target_rpm,
            max_retries=args.max_retries,
            max_backoff_seconds=args.max_backoff_seconds,
            checkpoint_path=ckpt_path,
            resume=bool(args.resume),
            telemetry_path=telemetry_path,
            cleanup=not args.no_cleanup,
        )
    )

    out_path = (
        Path(args.output) if args.output else DEFAULT_RESULTS_DIR / f"{report['run_id']}.json"
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    summary = report["summary"]
    print(
        f"RUN={report['run_id']} MODE={report['mode']} "
        f"SCENARIOS={report['scenario_count']} REPEATS={report['repetitions']} "
        f"PASS={summary['pass_count']}/{summary['total_executions']} "
        f"MEAN={summary['mean_score']} WORST={summary['worst_score']} "
        f"OUT={out_path}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
