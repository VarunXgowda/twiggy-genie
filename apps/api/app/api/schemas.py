"""Pydantic request and response schemas for Phase 2 auth, profile, and eval endpoints."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StrictInt, field_validator

from app.auth.passwords import MAX_PASSWORD_LENGTH, MIN_PASSWORD_LENGTH
from app.services.profile_rules import normalize_allergens, normalize_city, normalize_diet


class SignupRequest(BaseModel):
    """Account registration payload with optional initial profile defaults."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=MAX_PASSWORD_LENGTH)
    name: str = Field(default="", max_length=120)
    diet: str = "nonveg"
    allergens: list[str] = Field(default_factory=list)
    address: str = Field(default="", max_length=300)
    city: str = "Bengaluru"
    default_budget: StrictInt | None = Field(default=None, gt=0)

    @field_validator("diet")
    @classmethod
    def validate_diet(cls, value: str) -> str:
        return normalize_diet(value)

    @field_validator("allergens")
    @classmethod
    def validate_allergens(cls, value: list[str]) -> list[str]:
        return normalize_allergens(value)

    @field_validator("city")
    @classmethod
    def validate_city(cls, value: str) -> str:
        canonical, _lat, _lng = normalize_city(value)
        return canonical


class LoginRequest(BaseModel):
    """Email/password authentication payload."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH)


class UserResponse(BaseModel):
    """Public user representation (never includes password_hash or tokens)."""

    id: uuid.UUID
    email: str | None
    is_eval: bool
    created_at: datetime


class ProfileResponse(BaseModel):
    """Authenticated user's persisted profile."""

    user_id: uuid.UUID
    name: str
    diet: str
    allergens: list[str]
    address: str
    city: str
    lat: float
    lng: float
    default_budget: int | None
    updated_at: datetime


class SignupResponse(BaseModel):
    """Safe signup response (raw tokens are issued via /api/auth/login)."""

    user: UserResponse
    profile: ProfileResponse


class LoginResponse(BaseModel):
    """One-time bearer token response returned on successful login."""

    token: str
    token_type: str = "bearer"
    expires_at: datetime
    user: UserResponse


class LogoutResponse(BaseModel):
    """Logout acknowledgement response."""

    status: str = "ok"


class ProfilePatchRequest(BaseModel):
    """Partial profile update payload preserving omitted fields."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=120)
    diet: str | None = None
    allergens: list[str] | None = None
    address: str | None = Field(default=None, max_length=300)
    city: str | None = None
    default_budget: StrictInt | None = Field(default=None, gt=0)

    @field_validator("diet")
    @classmethod
    def validate_diet(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return normalize_diet(value)

    @field_validator("allergens")
    @classmethod
    def validate_allergens(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return normalize_allergens(value)

    @field_validator("city")
    @classmethod
    def validate_city(cls, value: str | None) -> str | None:
        if value is None:
            return None
        canonical, _lat, _lng = normalize_city(value)
        return canonical


class EvalTokenRequest(BaseModel):
    """Automated evaluation contract payload (blueprint Section 7.2 / C1)."""

    model_config = ConfigDict(extra="forbid")

    diet: str
    allergens: list[str] = Field(default_factory=list)
    city: str
    budget: StrictInt | None = Field(default=None, gt=0)

    @field_validator("diet")
    @classmethod
    def validate_diet(cls, value: str) -> str:
        return normalize_diet(value)

    @field_validator("allergens")
    @classmethod
    def validate_allergens(cls, value: list[str]) -> list[str]:
        return normalize_allergens(value)

    @field_validator("city")
    @classmethod
    def validate_city(cls, value: str) -> str:
        canonical, _lat, _lng = normalize_city(value)
        return canonical


class EvalTokenResponse(BaseModel):
    """Exact required response contract for POST /api/eval/token."""

    token: str
