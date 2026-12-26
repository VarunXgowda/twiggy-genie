"""Pydantic schemas for authenticated `/api/chat` endpoints (zero secret/ID leakage)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_CHAT_MESSAGE_LENGTH = 2000
MAX_SESSION_TITLE_LENGTH = 120


class CreateChatSessionRequest(BaseModel):
    """Create-session body (forbids `user_id` or unknown fields)."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(default="", max_length=MAX_SESSION_TITLE_LENGTH)


class ChatMessageRequest(BaseModel):
    """Send-message body enforcing non-empty bounded text (forbids `user_id`)."""

    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=MAX_CHAT_MESSAGE_LENGTH)

    @field_validator("message")
    @classmethod
    def _reject_whitespace_only(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Message must not be empty or whitespace-only.")
        return cleaned


class DirectConfirmRequest(BaseModel):
    """Structured Confirm action body (forbids client `confirmation_id` or `user_id`)."""

    model_config = ConfigDict(extra="forbid")


class PendingPreviewSummary(BaseModel):
    """Safe preview metadata exposed to callers — never includes raw `confirmation_id`."""

    total: int
    expires_at: datetime
    high_value: bool
    asked_twice: bool
    cart_version: int


class UsageSummary(BaseModel):
    """Aggregated token usage for a turn."""

    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    total_tokens: int = 0


class ToolTraceItem(BaseModel):
    """Observable summary of one tool attempt."""

    call_id: str
    name: str
    ok: bool
    error_code: str | None = None
    duration_ms: float = 0.0
    blocked_by_gate: bool = False
    repaired: bool = False


class ChatSessionSummaryResponse(BaseModel):
    """Metadata summary for one chat session."""

    id: uuid.UUID
    title: str
    consent_state: str
    awaiting: str | None = None
    turn: int
    created_at: datetime
    updated_at: datetime


class ChatSessionListResponse(BaseModel):
    """Paginated list of authenticated user's chat sessions."""

    sessions: list[ChatSessionSummaryResponse]
    total: int
    limit: int
    offset: int


class ChatMessageItemResponse(BaseModel):
    """Persisted message item returned in conversation history."""

    id: int
    role: str
    content: dict[str, Any]
    usage: dict[str, Any] | None = None
    created_at: datetime


class ChatSessionDetailResponse(BaseModel):
    """Session metadata, safe state summary, and ordered conversation history."""

    session: ChatSessionSummaryResponse
    constraints: dict[str, Any]
    pending_preview: PendingPreviewSummary | None = None
    last_order_id: str | None = None
    messages: list[ChatMessageItemResponse]


class ChatTurnResponse(BaseModel):
    """Response from `POST /messages` or `POST /confirm`."""

    session_id: uuid.UUID
    reply: str
    turn: int
    consent_state: str
    awaiting: str | None = None
    stopped_reason: str
    preview_created: bool = False
    placed_order_id: str | None = None
    pending_preview: PendingPreviewSummary | None = None
    tool_trace: list[ToolTraceItem] = Field(default_factory=list)
    usage: UsageSummary = Field(default_factory=UsageSummary)
