"""Automated evaluation token endpoint (blueprint contract C1)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import EvalTokenRequest, EvalTokenResponse
from app.auth.rate_limit import SlidingWindowRateLimiter, enforce_rate_limit
from app.config import get_settings
from app.db.session import get_db_session
from app.services.auth_service import create_eval_user_with_token

router = APIRouter(prefix="/api/eval", tags=["eval"])

# Generous IP rate limit (60/minute) per blueprint Section 7.2.
eval_rate_limiter = SlidingWindowRateLimiter(max_requests=60, window_seconds=60.0)


@router.post("/token", response_model=EvalTokenResponse)
async def issue_eval_token(
    payload: EvalTokenRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> EvalTokenResponse:
    """Create a fresh profiled evaluation user and return exactly {'token': '...'}."""
    enforce_rate_limit(eval_rate_limiter, request, scope="eval_token")
    settings = get_settings()
    _user, _profile, issued = await create_eval_user_with_token(
        session,
        diet=payload.diet,
        allergens=payload.allergens,
        city=payload.city,
        budget=payload.budget,
        ttl_days=settings.token_ttl_days,
    )
    return EvalTokenResponse(token=issued.raw_token)
