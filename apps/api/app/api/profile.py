"""User profile routes scoped strictly to the authenticated bearer principal."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import ProfilePatchRequest, ProfileResponse
from app.auth.dependencies import get_current_auth
from app.auth.tokens import AuthContext
from app.db.models import Profile
from app.db.session import get_db_session
from app.services.profile_service import get_profile, patch_profile

router = APIRouter(prefix="/api/profile", tags=["profile"])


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


@router.get("", response_model=ProfileResponse)
async def read_profile(
    auth: AuthContext = Depends(get_current_auth),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> ProfileResponse:
    """Return the authenticated user's profile."""
    profile = await get_profile(session, user_id=auth.user_id)
    return _to_profile_response(profile)


@router.patch("", response_model=ProfileResponse)
async def update_profile(
    payload: ProfilePatchRequest,
    auth: AuthContext = Depends(get_current_auth),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> ProfileResponse:
    """Partially update the authenticated user's profile, preserving omitted fields."""
    profile = await patch_profile(
        session,
        user_id=auth.user_id,
        fields_set=set(payload.model_fields_set),
        name=payload.name,
        diet=payload.diet,
        allergens=payload.allergens,
        address=payload.address,
        city=payload.city,
        default_budget=payload.default_budget,
    )
    return _to_profile_response(profile)
