"""Opaque bearer token generation, SHA-256 hashing, storage, verification, and revocation."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ApiToken, User

TOKEN_PREFIX = "tg_"
TOKEN_ENTROPY_BYTES = 32  # 256 bits of CSPRNG entropy


@dataclass(frozen=True)
class IssuedToken:
    """Returned once on token issuance; raw_token is never persisted."""

    raw_token: str
    token_hash: str
    kind: str
    expires_at: datetime


@dataclass(frozen=True)
class AuthContext:
    """Authenticated principal resolved strictly from a validated bearer token."""

    user_id: uuid.UUID
    token_hash: str
    token_kind: str
    is_eval: bool
    expires_at: datetime


def generate_raw_token() -> str:
    """Generate a high-entropy opaque bearer token (256 bits random)."""
    return f"{TOKEN_PREFIX}{secrets.token_urlsafe(TOKEN_ENTROPY_BYTES)}"


def hash_token(raw_token: str) -> str:
    """Compute the SHA-256 hex digest stored in api_tokens.token_hash."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


async def issue_token(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    kind: str,
    ttl_days: int,
    now: datetime | None = None,
) -> IssuedToken:
    """Create and stage a new ApiToken row storing only its SHA-256 hash."""
    issued_at = now if now is not None else datetime.now(UTC)
    expires_at = issued_at + timedelta(days=ttl_days)
    raw_token = generate_raw_token()
    token_hash = hash_token(raw_token)

    session.add(
        ApiToken(
            token_hash=token_hash,
            user_id=user_id,
            kind=kind,
            expires_at=expires_at,
            revoked_at=None,
            created_at=issued_at,
        )
    )
    return IssuedToken(
        raw_token=raw_token,
        token_hash=token_hash,
        kind=kind,
        expires_at=expires_at,
    )


async def authenticate_raw_token(
    session: AsyncSession,
    raw_token: str,
    *,
    now: datetime | None = None,
) -> AuthContext | None:
    """Validate an opaque bearer token against PostgreSQL and return AuthContext or None."""
    if not raw_token or any(ch.isspace() for ch in raw_token):
        return None
    if len(raw_token) > 256:
        return None

    check_time = now if now is not None else datetime.now(UTC)
    digest = hash_token(raw_token)

    stmt = (
        select(
            ApiToken.token_hash,
            ApiToken.user_id,
            ApiToken.kind,
            ApiToken.expires_at,
            ApiToken.revoked_at,
            User.is_eval,
        )
        .join(User, User.id == ApiToken.user_id)
        .where(ApiToken.token_hash == digest)
    )
    row = (await session.execute(stmt)).one_or_none()
    if row is None:
        return None

    token_hash, user_id, kind, expires_at, revoked_at, is_eval = row
    if revoked_at is not None:
        return None
    if expires_at <= check_time:
        return None

    return AuthContext(
        user_id=user_id,
        token_hash=token_hash,
        token_kind=kind,
        is_eval=bool(is_eval),
        expires_at=expires_at,
    )


async def revoke_token(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    token_hash: str,
    now: datetime | None = None,
) -> bool:
    """Revoke exactly one active token owned by user_id."""
    revoked_at = now if now is not None else datetime.now(UTC)
    stmt = (
        update(ApiToken)
        .where(
            ApiToken.token_hash == token_hash,
            ApiToken.user_id == user_id,
            ApiToken.revoked_at.is_(None),
        )
        .values(revoked_at=revoked_at)
    )
    result = await session.execute(stmt)
    return bool(result.rowcount)  # type: ignore[attr-defined]
