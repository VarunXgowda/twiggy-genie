"""Redacting audit-event helpers reusing the existing `audit_events` table."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AuditEvent

_BLOCKED_AUDIT_KEYS: frozenset[str] = frozenset(
    {
        "authorization",
        "bearer",
        "token",
        "raw_token",
        "api_key",
        "llm_api_key",
        "password",
        "password_hash",
        "confirmation_id",
        "database_url",
        "secret",
        "email",
        "address",
        "lat",
        "lng",
        "phone",
        "name",
    }
)

_SECRET_VALUE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\btg_[A-Za-z0-9_-]{8,}\b"),
    re.compile(r"\bcnf_[A-Za-z0-9_-]{8,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{16,}\b"),
    re.compile(r"\bsk-(?:ant-)?[A-Za-z0-9_-]{12,}\b"),
    re.compile(r"Bearer\s+[A-Za-z0-9._-]+", re.IGNORECASE),
    re.compile(r"postgres(?:ql)?(?:\+asyncpg)?://\S+", re.IGNORECASE),
)


def _redact_string(value: str) -> str:
    cleaned = value
    for pattern in _SECRET_VALUE_PATTERNS:
        cleaned = pattern.sub("[REDACTED]", cleaned)
    return cleaned[:240]


def sanitize_audit_detail(detail: dict[str, Any] | None) -> dict[str, Any]:
    """Drop sensitive keys and redact secret-like tokens before persisting to `audit_events`."""
    if not detail:
        return {}
    safe: dict[str, Any] = {}
    for key, value in detail.items():
        if key.lower() in _BLOCKED_AUDIT_KEYS:
            continue
        if isinstance(value, str):
            safe[key] = _redact_string(value)
        elif isinstance(value, (bool, int, float)) or value is None:
            safe[key] = value
        elif isinstance(value, list):
            safe[key] = [
                _redact_string(item)
                if isinstance(item, str)
                else (item if isinstance(item, (bool, int, float)) or item is None else str(item))
                for item in value[:20]
            ]
        elif isinstance(value, dict):
            safe[key] = sanitize_audit_detail(value)
        else:
            safe[key] = _redact_string(str(value))
    return safe


def build_audit_event(
    *,
    user_id: uuid.UUID,
    action: str,
    outcome: str,
    code: str | None = None,
    detail: dict[str, Any] | None = None,
    at: datetime | None = None,
) -> AuditEvent:
    """Create a sanitized `AuditEvent` ORM instance (caller commits transaction)."""
    return AuditEvent(
        user_id=user_id,
        action=action[:80],
        outcome=outcome[:40],
        code=code[:80] if code is not None else None,
        detail=sanitize_audit_detail(detail),
        at=at if at is not None else datetime.now(UTC),
    )


async def record_audit_event(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    action: str,
    outcome: str,
    code: str | None = None,
    detail: dict[str, Any] | None = None,
    at: datetime | None = None,
) -> AuditEvent:
    """Stage a sanitized `AuditEvent` row on the current database session."""
    event = build_audit_event(
        user_id=user_id,
        action=action,
        outcome=outcome,
        code=code,
        detail=detail,
        at=at,
    )
    session.add(event)
    return event
