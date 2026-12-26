"""Authenticated `/api/chat` endpoints wired to Step 4 `run_agent_turn` / direct confirm."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.llm import LLMProvider, build_llm_provider
from app.agent.loop import AgentTurnResult
from app.agent.service import (
    DEFAULT_HISTORY_LIMIT,
    DEFAULT_SESSION_LIST_LIMIT,
    MAX_HISTORY_LIMIT,
    MAX_SESSION_LIST_LIMIT,
    SessionSummary,
    build_mcp_client_factory,
    create_session,
    get_session_detail,
    handle_chat_message,
    handle_direct_confirm,
    list_sessions,
    stream_chat_message,
)
from app.agent.sse import HEARTBEAT_INTERVAL_SECONDS, SSE_HEADERS
from app.agent.state import ConversationState, get_owned_chat_session
from app.api.chat_schemas import (
    ChatMessageItemResponse,
    ChatMessageRequest,
    ChatSessionDetailResponse,
    ChatSessionListResponse,
    ChatSessionSummaryResponse,
    ChatTurnResponse,
    CreateChatSessionRequest,
    DirectConfirmRequest,
    PendingPreviewSummary,
    ToolTraceItem,
    UsageSummary,
)
from app.auth.dependencies import extract_bearer_token, get_current_auth
from app.auth.rate_limit import SlidingWindowRateLimiter, enforce_rate_limit
from app.auth.tokens import AuthContext
from app.config import get_settings
from app.db.session import get_db_session

router = APIRouter(prefix="/api/chat", tags=["chat"])

# Rate limit chat endpoints to protect LLM quota against runaway loops/abuse.
chat_rate_limiter = SlidingWindowRateLimiter(max_requests=120, window_seconds=60.0)


def get_llm_provider() -> LLMProvider:
    """FastAPI dependency returning the configured LLMProvider (overridable in tests)."""
    return build_llm_provider(get_settings())


def get_mcp_client_factory() -> Callable[[str], Any]:
    """FastAPI dependency returning per-user MCP client factory (overridable in tests)."""
    return build_mcp_client_factory(get_settings())


def get_chat_heartbeat_seconds() -> float:
    """FastAPI dependency for SSE heartbeat interval (overridable in tests)."""
    return HEARTBEAT_INTERVAL_SECONDS


def _to_session_summary(summary: SessionSummary) -> ChatSessionSummaryResponse:
    return ChatSessionSummaryResponse(
        id=summary.id,
        title=summary.title,
        consent_state=summary.consent_state,
        awaiting=summary.awaiting,
        turn=summary.turn,
        created_at=summary.created_at,
        updated_at=summary.updated_at,
    )


def _to_preview_summary(state: ConversationState) -> PendingPreviewSummary | None:
    preview = state.consent.pending_preview
    if preview is None:
        return None
    return PendingPreviewSummary(
        total=preview.total,
        expires_at=preview.expires_at,
        high_value=preview.high_value,
        asked_twice=preview.asked_twice,
        cart_version=preview.cart_version,
    )


def _to_turn_response(session_id: uuid.UUID, result: AgentTurnResult) -> ChatTurnResponse:
    return ChatTurnResponse(
        session_id=session_id,
        reply=result.reply,
        turn=result.state.turn,
        consent_state=result.state.consent.state.value,
        awaiting=result.state.awaiting,
        stopped_reason=result.stopped_reason,
        preview_created=result.preview_created,
        placed_order_id=result.placed_order_id,
        pending_preview=_to_preview_summary(result.state),
        tool_trace=[
            ToolTraceItem(
                call_id=t.call_id,
                name=t.name,
                ok=t.ok,
                error_code=t.error_code,
                duration_ms=t.duration_ms,
                blocked_by_gate=t.blocked_by_gate,
                repaired=t.repaired,
            )
            for t in result.tool_trace
        ],
        usage=UsageSummary(
            input_tokens=result.usage.input_tokens,
            output_tokens=result.usage.output_tokens,
            cached_tokens=result.usage.cached_tokens,
            total_tokens=result.usage.total_tokens,
        ),
    )


@router.post(
    "/sessions",
    response_model=ChatSessionSummaryResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_chat_session_route(
    payload: CreateChatSessionRequest | None = None,
    auth: AuthContext = Depends(get_current_auth),  # noqa: B008
    db: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> ChatSessionSummaryResponse:
    """Create a new chat session owned strictly by the authenticated user."""
    req = payload or CreateChatSessionRequest()
    summary = await create_session(db, user_id=auth.user_id, title=req.title)
    return _to_session_summary(summary)


@router.get("/sessions", response_model=ChatSessionListResponse)
async def list_chat_sessions_route(
    limit: int = Query(default=DEFAULT_SESSION_LIST_LIMIT, ge=1, le=MAX_SESSION_LIST_LIMIT),
    offset: int = Query(default=0, ge=0),
    auth: AuthContext = Depends(get_current_auth),  # noqa: B008
    db: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> ChatSessionListResponse:
    """List the authenticated user's chat sessions ordered by most recently updated."""
    summaries, total = await list_sessions(db, user_id=auth.user_id, limit=limit, offset=offset)
    return ChatSessionListResponse(
        sessions=[_to_session_summary(s) for s in summaries],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/sessions/{session_id}", response_model=ChatSessionDetailResponse)
async def get_chat_session_route(
    session_id: uuid.UUID,
    history_limit: int = Query(default=DEFAULT_HISTORY_LIMIT, ge=1, le=MAX_HISTORY_LIMIT),
    auth: AuthContext = Depends(get_current_auth),  # noqa: B008
    db: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> ChatSessionDetailResponse:
    """Retrieve one owned session, its safe state summary, and ordered message history."""
    detail = await get_session_detail(
        db,
        user_id=auth.user_id,
        session_id=session_id,
        history_limit=history_limit,
    )
    return ChatSessionDetailResponse(
        session=_to_session_summary(detail.summary),
        constraints=detail.state.constraints.to_dict(),
        pending_preview=_to_preview_summary(detail.state),
        last_order_id=detail.state.consent.last_order_id,
        messages=[
            ChatMessageItemResponse(
                id=m.id,
                role=m.role,
                content=m.content,
                usage=m.usage,
                created_at=m.created_at,
            )
            for m in detail.messages
        ],
    )


@router.post("/sessions/{session_id}/messages", response_model=ChatTurnResponse)
async def send_chat_message_route(
    session_id: uuid.UUID,
    payload: ChatMessageRequest,
    request: Request,
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
    auth: AuthContext = Depends(get_current_auth),  # noqa: B008
    db: AsyncSession = Depends(get_db_session),  # noqa: B008
    llm_provider: LLMProvider = Depends(get_llm_provider),  # noqa: B008
    mcp_factory: Callable[[str], Any] = Depends(get_mcp_client_factory),  # noqa: B008
) -> ChatTurnResponse:
    """Send a message to Genie using the authenticated user's session and MCP bearer token."""
    enforce_rate_limit(chat_rate_limiter, request, scope="chat_message")
    raw_token = extract_bearer_token(authorization)
    result = await handle_chat_message(
        db,
        user_id=auth.user_id,
        session_id=session_id,
        raw_bearer_token=raw_token,
        message_text=payload.message,
        llm_provider=llm_provider,
        mcp_client_factory=mcp_factory,
        settings=get_settings(),
    )
    return _to_turn_response(session_id, result)


@router.post("/sessions/{session_id}/messages/stream")
async def stream_chat_message_route(
    session_id: uuid.UUID,
    payload: ChatMessageRequest,
    request: Request,
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
    auth: AuthContext = Depends(get_current_auth),  # noqa: B008
    db: AsyncSession = Depends(get_db_session),  # noqa: B008
    llm_provider: LLMProvider = Depends(get_llm_provider),  # noqa: B008
    mcp_factory: Callable[[str], Any] = Depends(get_mcp_client_factory),  # noqa: B008
    heartbeat_seconds: float = Depends(get_chat_heartbeat_seconds),  # noqa: B008
) -> StreamingResponse:
    """Stream SSE events for one bounded agent turn using the existing `run_agent_turn`."""
    enforce_rate_limit(chat_rate_limiter, request, scope="chat_message")
    raw_token = extract_bearer_token(authorization)
    # Enforce session ownership before opening the SSE stream so unauthorized users get 404.
    await get_owned_chat_session(db, user_id=auth.user_id, session_id=session_id)
    stream = stream_chat_message(
        db,
        user_id=auth.user_id,
        session_id=session_id,
        raw_bearer_token=raw_token,
        message_text=payload.message,
        llm_provider=llm_provider,
        mcp_client_factory=mcp_factory,
        settings=get_settings(),
        heartbeat_seconds=heartbeat_seconds,
    )
    return StreamingResponse(
        stream,
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )


@router.post("/sessions/{session_id}/confirm", response_model=ChatTurnResponse)
async def confirm_pending_order_route(
    session_id: uuid.UUID,
    request: Request,
    payload: DirectConfirmRequest | None = None,
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
    auth: AuthContext = Depends(get_current_auth),  # noqa: B008
    db: AsyncSession = Depends(get_db_session),  # noqa: B008
    mcp_factory: Callable[[str], Any] = Depends(get_mcp_client_factory),  # noqa: B008
) -> ChatTurnResponse:
    """Confirm the active preview directly through the consent gate (bypasses LLM)."""
    _ = payload
    enforce_rate_limit(chat_rate_limiter, request, scope="chat_confirm")
    raw_token = extract_bearer_token(authorization)
    result = await handle_direct_confirm(
        db,
        user_id=auth.user_id,
        session_id=session_id,
        raw_bearer_token=raw_token,
        mcp_client_factory=mcp_factory,
    )
    return _to_turn_response(session_id, result)
