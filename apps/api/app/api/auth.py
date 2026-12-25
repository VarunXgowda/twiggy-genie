"""Authentication routes: signup, login, and logout."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import (
    LoginRequest,
    LoginResponse,
    LogoutResponse,
    ProfileResponse,
    SignupRequest,
    SignupResponse,
    UserResponse,
)
from app.auth.dependencies import get_current_auth
from app.auth.rate_limit import SlidingWindowRateLimiter, enforce_rate_limit
from app.auth.tokens import AuthContext
from app.config import get_settings
from app.db.models import Profile, User
from app.db.session import get_db_session
from app.services.auth_service import login_user, logout_current_token, signup_user

router = APIRouter(prefix="/api/auth", tags=["auth"])

auth_rate_limiter = SlidingWindowRateLimiter(max_requests=60, window_seconds=60.0)


def _to_user_response(user: User) -> UserResponse:
    return UserResponse(
        id=user.id,
        email=user.email,
        is_eval=user.is_eval,
        created_at=user.created_at,
    )


def _to_profile_response(profile: Profile) -> ProfileResponse:
    return ProfileResponse(
        user_id=profile.user_id,
        name=profile.name,
        diet=profile.diet,
        allergens=list(profile.allergens),
        address=profile.address,
        city=profile.city,
        lat=profile.lat,
        lng=profile.lng,
        default_budget=profile.default_budget,
        updated_at=profile.updated_at,
    )


@router.post("/signup", response_model=SignupResponse, status_code=status.HTTP_201_CREATED)
async def signup(
    payload: SignupRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> SignupResponse:
    """Register a new account and initial profile atomically."""
    enforce_rate_limit(auth_rate_limiter, request, scope="auth_signup")
    user, profile = await signup_user(
        session,
        email=str(payload.email),
        password=payload.password,
        name=payload.name,
        diet=payload.diet,
        allergens=payload.allergens,
        address=payload.address,
        city=payload.city,
        default_budget=payload.default_budget,
    )
    return SignupResponse(user=_to_user_response(user), profile=_to_profile_response(profile))


@router.post("/login", response_model=LoginResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> LoginResponse:
    """Authenticate with email/password and issue a one-time opaque bearer token."""
    enforce_rate_limit(auth_rate_limiter, request, scope="auth_login")
    settings = get_settings()
    user, issued = await login_user(
        session,
        email=str(payload.email),
        password=payload.password,
        ttl_days=settings.token_ttl_days,
    )
    return LoginResponse(
        token=issued.raw_token,
        expires_at=issued.expires_at,
        user=_to_user_response(user),
    )


@router.post("/logout", response_model=LogoutResponse)
async def logout(
    auth: AuthContext = Depends(get_current_auth),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> LogoutResponse:
    """Revoke only the bearer token presented on this request."""
    await logout_current_token(session, auth)
    return LogoutResponse()
