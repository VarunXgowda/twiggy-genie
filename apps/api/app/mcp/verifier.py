"""MCP TokenVerifier reusing Phase 2 SHA-256 opaque bearer token validation."""

from __future__ import annotations

import logging
import uuid

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken, TokenVerifier
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.auth.tokens import authenticate_raw_token
from app.errors import AppError

logger = logging.getLogger("twiggy.mcp.auth")


class TwiggyTokenVerifier(TokenVerifier):
    """Authenticate MCP requests strictly from PostgreSQL-backed bearer token hashes."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def verify_token(self, token: str) -> AccessToken | None:
        """Return AccessToken with user_id in subject/claims, or None (triggers HTTP 401)."""
        try:
            async with self._session_factory() as session:
                auth = await authenticate_raw_token(session, token)
        except Exception:
            logger.exception("MCP token verification failed unexpectedly")
            return None

        if auth is None:
            return None

        return AccessToken(
            token=token,
            client_id=str(auth.user_id),
            scopes=["twiggy:commerce"],
            expires_at=int(auth.expires_at.timestamp()),
            subject=str(auth.user_id),
            claims={"is_eval": auth.is_eval, "token_kind": auth.token_kind},
        )


def require_authenticated_user_id() -> uuid.UUID:
    """Resolve authenticated user_id exclusively from the verified MCP AccessToken."""
    access_token = get_access_token()
    if access_token is None or not access_token.subject:
        raise AppError(
            code="UNAUTHENTICATED",
            message="Missing verified authentication context.",
            status_code=401,
        )
    try:
        return uuid.UUID(access_token.subject)
    except ValueError as exc:
        raise AppError(
            code="UNAUTHENTICATED",
            message="Invalid authenticated subject identifier.",
            status_code=401,
        ) from exc
