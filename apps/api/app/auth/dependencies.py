"""Reusable FastAPI bearer authentication dependencies (shared with future MCP verifier)."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Header
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.tokens import AuthContext, authenticate_raw_token
from app.db.session import get_db_session
from app.errors import AppError

_WWW_AUTH_HEADERS = {"WWW-Authenticate": "Bearer"}


def extract_bearer_token(authorization: str | None) -> str:
    """Strictly extract a bearer token from an Authorization header."""
    if not authorization:
        raise AppError(
            code="UNAUTHENTICATED",
            message="Missing Authorization bearer token.",
            status_code=401,
            headers=_WWW_AUTH_HEADERS,
        )
    parts = authorization.split()
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1]:
        raise AppError(
            code="UNAUTHENTICATED",
            message="Malformed Authorization header. Expected 'Bearer <token>'.",
            status_code=401,
            headers=_WWW_AUTH_HEADERS,
        )
    return parts[1]


async def get_current_auth(
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> AuthContext:
    """Authenticate the current request from its bearer token and return AuthContext."""
    raw_token = extract_bearer_token(authorization)
    auth = await authenticate_raw_token(session, raw_token)
    if auth is None:
        raise AppError(
            code="UNAUTHENTICATED",
            message="Invalid, expired, or revoked bearer token.",
            status_code=401,
            headers=_WWW_AUTH_HEADERS,
        )
    return auth
