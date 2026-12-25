"""User-isolated cart routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.commerce_mappers import to_cart_response
from app.api.commerce_schemas import CartItemWriteRequest, CartResponse
from app.auth.dependencies import get_current_auth
from app.auth.tokens import AuthContext
from app.db.session import get_db_session
from app.services.cart_service import change_cart_item, clear_cart, get_cart

router = APIRouter(prefix="/api/cart", tags=["cart"])


@router.get("", response_model=CartResponse)
async def read_cart(
    auth: AuthContext = Depends(get_current_auth),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> CartResponse:
    """Return the authenticated user's active cart."""
    view = await get_cart(session, user_id=auth.user_id)
    return to_cart_response(view)


@router.post("/items", response_model=CartResponse)
async def mutate_cart_item(
    payload: CartItemWriteRequest,
    auth: AuthContext = Depends(get_current_auth),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> CartResponse:
    """Add, increment, set, remove (quantity=0), or replace items with full policy checks."""
    view = await change_cart_item(
        session,
        user_id=auth.user_id,
        dish_id=payload.dish_id,
        quantity=payload.quantity,
        mode=payload.mode,
        replace_cart=payload.replace_cart,
        exclude_allergens=payload.exclude_allergens,
        diet_override=payload.diet,
    )
    return to_cart_response(view)


@router.delete("", response_model=CartResponse)
async def delete_cart(
    auth: AuthContext = Depends(get_current_auth),  # noqa: B008
    session: AsyncSession = Depends(get_db_session),  # noqa: B008
) -> CartResponse:
    """Clear all items and session restrictions from the authenticated user's cart."""
    view = await clear_cart(session, user_id=auth.user_id)
    return to_cart_response(view)
