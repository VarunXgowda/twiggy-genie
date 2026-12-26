"""Authenticated chat session orchestration invoking Step 4 `run_agent_turn` directly.

Enforces:
- strict `user_id` ownership on every session read/write/confirm,
- non-blocking per-session turn guard preventing overlapping turns (`409 TURN_IN_PROGRESS`),
- PostgreSQL `FOR UPDATE` row locking delegated to `state.py` (never held across network I/O),
- zero raw `confirmation_id` leakage, and
- direct Confirm bypass via `execute_direct_confirm` (zero LLM calls).
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.llm import LLMProvider
from app.agent.loop import AgentTurnResult, execute_direct_confirm, run_agent_turn
from app.agent.mcp_client import CommerceClient, McpClientError, McpCommerceClient
from app.agent.prompt import ProfilePromptContext
from app.agent.sse import (
    HEARTBEAT_COMMENT,
    HEARTBEAT_INTERVAL_SECONDS,
    EventCallback,
    format_sse_event,
    safe_error_message,
)
from app.agent.state import (
    ConversationState,
    create_chat_session,
    get_owned_chat_session,
    load_conversation_state,
    load_recent_messages,
)
from app.config import Settings
from app.db.models import ChatMessage, ChatSession
from app.errors import AppError
from app.services.order_service import get_user_preference_memory
from app.services.profile_service import get_profile

DEFAULT_SESSION_LIST_LIMIT = 20
MAX_SESSION_LIST_LIMIT = 100
DEFAULT_HISTORY_LIMIT = 50
MAX_HISTORY_LIMIT = 100


class SessionTurnGuard:
    """In-process non-blocking guard rejecting overlapping turns on the same session."""

    def __init__(self) -> None:
        self._active: set[uuid.UUID] = set()

    @asynccontextmanager
    async def acquire(self, session_id: uuid.UUID) -> AsyncIterator[None]:
        if session_id in self._active:
            raise AppError(
                code="TURN_IN_PROGRESS",
                message="Another request is already running for this conversation. Please wait.",
                status_code=409,
            )
        self._active.add(session_id)
        try:
            yield
        finally:
            self._active.discard(session_id)


session_turn_guard = SessionTurnGuard()


@dataclass(frozen=True)
class SessionSummary:
    """Safe session list item (no secrets or raw confirmation IDs)."""

    id: uuid.UUID
    title: str
    consent_state: str
    awaiting: str | None
    turn: int
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class SessionDetail:
    """Full owned session view with ordered history and safe state summary."""

    summary: SessionSummary
    state: ConversationState
    messages: list[ChatMessage]


_LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})


def _is_loopback_url(url: str) -> bool:
    hostname = (urlsplit(url).hostname or "").lower()
    return hostname in _LOOPBACK_HOSTS


def resolve_mcp_endpoint_url(settings: Settings) -> str:
    """Resolve the Streamable HTTP MCP URL safely without loopback fallback in production.

    - In `production`: honor an explicit non-loopback `MCP_INTERNAL_URL`; otherwise derive
      `{PUBLIC_BASE_URL}/mcp` so DNS-rebinding `ALLOWED_HOSTS` matches cleanly. Fail fast
      if neither provides a non-loopback URL.
    - In non-production (`development`, `test`, `staging`): preserve `MCP_INTERNAL_URL`
      (default `http://127.0.0.1:8000/mcp`).
    """
    configured = settings.mcp_internal_url.strip()
    if settings.app_env == "production":
        if configured and not _is_loopback_url(configured):
            return configured
        public_base = settings.public_base_url.strip().rstrip("/")
        if public_base and not _is_loopback_url(public_base):
            return f"{public_base}/mcp"
        raise RuntimeError(
            "MCP_INTERNAL_URL (or a non-loopback PUBLIC_BASE_URL) must be configured in production."
        )
    if configured:
        return configured
    public_base = settings.public_base_url.strip().rstrip("/")
    return f"{public_base}/mcp"


def build_mcp_client_factory(
    settings: Settings,
) -> Callable[[str], McpCommerceClient]:
    """Build default Streamable HTTP MCP client factory targeting the resolved MCP URL."""
    endpoint_url = resolve_mcp_endpoint_url(settings)

    def _factory(raw_bearer_token: str) -> McpCommerceClient:
        return McpCommerceClient(endpoint_url, raw_bearer_token)

    return _factory


def _to_summary(
    row: ChatSession,
    *,
    updated_at: datetime | None = None,
    now: datetime | None = None,
) -> SessionSummary:
    state = ConversationState.from_dict(row.state, now=now)
    return SessionSummary(
        id=row.id,
        title=row.title,
        consent_state=state.consent.state.value,
        awaiting=state.awaiting,
        turn=state.turn,
        created_at=row.created_at,
        updated_at=updated_at if updated_at is not None else row.created_at,
    )


async def create_session(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    title: str = "",
) -> SessionSummary:
    """Create a new user-owned chat session with initial valid `ConversationState`."""
    row = await create_chat_session(db, user_id=user_id, title=title)
    return _to_summary(row, updated_at=row.created_at)


async def list_sessions(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    limit: int = DEFAULT_SESSION_LIST_LIMIT,
    offset: int = 0,
) -> tuple[list[SessionSummary], int]:
    """List owned sessions ordered by most recent message timestamp (falling back to created_at)."""
    bounded_limit = max(1, min(limit, MAX_SESSION_LIST_LIMIT))
    bounded_offset = max(0, offset)

    total = int(
        (
            await db.scalar(
                select(func.count()).select_from(ChatSession).where(ChatSession.user_id == user_id)
            )
        )
        or 0
    )

    last_msg_subq = (
        select(
            ChatMessage.session_id.label("session_id"),
            func.max(ChatMessage.created_at).label("last_msg_at"),
        )
        .group_by(ChatMessage.session_id)
        .subquery()
    )
    updated_expr = func.coalesce(last_msg_subq.c.last_msg_at, ChatSession.created_at)
    stmt = (
        select(ChatSession, updated_expr.label("updated_at"))
        .outerjoin(last_msg_subq, last_msg_subq.c.session_id == ChatSession.id)
        .where(ChatSession.user_id == user_id)
        .order_by(updated_expr.desc(), ChatSession.created_at.desc())
        .offset(bounded_offset)
        .limit(bounded_limit)
    )
    now = datetime.now(UTC)
    rows = (await db.execute(stmt)).all()
    summaries = [_to_summary(row, updated_at=upd, now=now) for row, upd in rows]
    return summaries, total


async def get_session_detail(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    history_limit: int = DEFAULT_HISTORY_LIMIT,
) -> SessionDetail:
    """Return owned session metadata, safe state, and ordered persisted messages."""
    row = await get_owned_chat_session(db, user_id=user_id, session_id=session_id)
    now = datetime.now(UTC)
    state = ConversationState.from_dict(row.state, now=now)
    bounded = max(1, min(history_limit, MAX_HISTORY_LIMIT))
    stmt = (
        select(ChatMessage)
        .where(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.id.desc())
        .limit(bounded)
    )
    messages = list((await db.execute(stmt)).scalars().all())
    messages.reverse()
    updated_at = messages[-1].created_at if messages else row.created_at
    return SessionDetail(
        summary=_to_summary(row, updated_at=updated_at, now=now),
        state=state,
        messages=messages,
    )


async def _load_profile_context(db: AsyncSession, user_id: uuid.UUID) -> ProfilePromptContext:
    profile = await get_profile(db, user_id=user_id)
    preference_memory = await get_user_preference_memory(db, user_id=user_id)
    return ProfilePromptContext(
        diet=profile.diet,
        allergens=tuple(profile.allergens),
        city=profile.city,
        default_budget=profile.default_budget,
        preference_memory=preference_memory if not preference_memory.is_empty else None,
    )


async def handle_chat_message(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    raw_bearer_token: str,
    message_text: str,
    llm_provider: LLMProvider,
    mcp_client_factory: Callable[[str], Any],
    settings: Settings,
    turn_guard: SessionTurnGuard = session_turn_guard,
    on_event: EventCallback | None = None,
) -> AgentTurnResult:
    """Verify ownership, guard overlapping turns, connect MCP, and run `run_agent_turn`."""
    await get_owned_chat_session(db, user_id=user_id, session_id=session_id)
    profile_ctx = await _load_profile_context(db, user_id)

    async with turn_guard.acquire(session_id):
        mcp_client = mcp_client_factory(raw_bearer_token)
        try:
            async with mcp_client as connected_client:
                client: CommerceClient = connected_client
                return await run_agent_turn(
                    db_session=db,
                    llm_provider=llm_provider,
                    commerce_client=client,
                    user_id=user_id,
                    session_id=session_id,
                    profile=profile_ctx,
                    user_text=message_text,
                    model=settings.llm_model,
                    on_event=on_event,
                )
        except McpClientError:
            raise
        except AppError:
            raise
        except Exception:
            raise AppError(
                code="AGENT_ERROR",
                message="Could not process the message right now. Please try again.",
                status_code=502,
            ) from None


async def stream_chat_message(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    raw_bearer_token: str,
    message_text: str,
    llm_provider: LLMProvider,
    mcp_client_factory: Callable[[str], Any],
    settings: Settings,
    turn_guard: SessionTurnGuard = session_turn_guard,
    heartbeat_seconds: float = HEARTBEAT_INTERVAL_SECONDS,
) -> AsyncIterator[str]:
    """Stream SSE frames from `run_agent_turn` with heartbeats and disconnect cleanup.

    Ownership and turn-guard checks MUST run before returning StreamingResponse so
    auth/ownership/conflict errors surface with HTTP 401/404/409.
    """
    queue: asyncio.Queue[str | None] = asyncio.Queue()
    saw_done = False
    saw_error = False

    async def _on_event(event_name: str, payload: dict[str, Any]) -> None:
        nonlocal saw_done, saw_error
        if event_name == "done":
            if saw_done:
                return
            saw_done = True
        elif event_name == "error":
            saw_error = True
        await queue.put(format_sse_event(event_name, payload))

    async def _runner() -> None:
        try:
            await handle_chat_message(
                db,
                user_id=user_id,
                session_id=session_id,
                raw_bearer_token=raw_bearer_token,
                message_text=message_text,
                llm_provider=llm_provider,
                mcp_client_factory=mcp_client_factory,
                settings=settings,
                turn_guard=turn_guard,
                on_event=_on_event,
            )
        except AppError as err:
            if not saw_error:
                await _on_event(
                    "error",
                    {"code": err.code, "message": safe_error_message(err.code)},
                )
            if not saw_done:
                await _on_event(
                    "done",
                    {
                        "usage": {},
                        "consent_state": "UNKNOWN",
                        "awaiting": None,
                        "stopped_reason": err.code,
                        "placed_order_id": None,
                    },
                )
        except Exception:
            if not saw_error:
                await _on_event(
                    "error",
                    {
                        "code": "AGENT_ERROR",
                        "message": safe_error_message("AGENT_ERROR"),
                    },
                )
            if not saw_done:
                await _on_event(
                    "done",
                    {
                        "usage": {},
                        "consent_state": "UNKNOWN",
                        "awaiting": None,
                        "stopped_reason": "AGENT_ERROR",
                        "placed_order_id": None,
                    },
                )
        finally:
            await queue.put(None)

    task = asyncio.create_task(_runner())
    try:
        while True:
            try:
                frame = await asyncio.wait_for(queue.get(), timeout=heartbeat_seconds)
            except TimeoutError:
                yield HEARTBEAT_COMMENT
                continue
            if frame is None:
                break
            yield frame
    finally:
        if not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task


async def handle_direct_confirm(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    raw_bearer_token: str,
    mcp_client_factory: Callable[[str], Any],
    turn_guard: SessionTurnGuard = session_turn_guard,
) -> AgentTurnResult:
    """Execute a structured Confirm action through `execute_direct_confirm` (zero LLM calls)."""
    await get_owned_chat_session(db, user_id=user_id, session_id=session_id)

    async with turn_guard.acquire(session_id):
        mcp_client = mcp_client_factory(raw_bearer_token)
        try:
            async with mcp_client as connected_client:
                client: CommerceClient = connected_client
                return await execute_direct_confirm(
                    db_session=db,
                    commerce_client=client,
                    user_id=user_id,
                    session_id=session_id,
                )
        except McpClientError:
            raise
        except AppError:
            raise
        except Exception:
            raise AppError(
                code="AGENT_ERROR",
                message="Could not confirm the order right now. Please check track_order.",
                status_code=502,
            ) from None


async def load_safe_history_preview(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    session_id: uuid.UUID,
) -> tuple[ConversationState, list[ChatMessage]]:
    """Helper returning validated state and recent <=20 messages for an owned session."""
    state = await load_conversation_state(db, user_id=user_id, session_id=session_id)
    msgs = await load_recent_messages(db, user_id=user_id, session_id=session_id, limit=20)
    return state, msgs
