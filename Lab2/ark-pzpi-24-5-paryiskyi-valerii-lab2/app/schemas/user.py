"""Schemas for authentication, user profiles and consents."""

import uuid
from datetime import datetime
from typing import Annotated, Literal
from zoneinfo import available_timezones

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.models.enums import ConsentType, UnitSystem, UserRole
from app.schemas.common import ORMModel

Password = Annotated[str, Field(min_length=8, max_length=128)]
Locale = Literal["uk", "en"]


def _check_timezone(value: str | None) -> str | None:
    if value is not None and value not in available_timezones():
        raise ValueError("unknown IANA time zone")
    return value


class UserRegister(BaseModel):
    email: EmailStr
    password: Password
    display_name: Annotated[str, Field(min_length=1, max_length=100)]
    locale: Locale = "uk"
    timezone: str = "Europe/Kyiv"

    _tz = field_validator("timezone")(_check_timezone)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int = Field(description="Час життя токена в секундах")


class UserRead(ORMModel):
    id: uuid.UUID
    email: EmailStr
    display_name: str
    role: UserRole
    locale: str
    timezone: str
    unit_system: UnitSystem
    is_active: bool
    created_at: datetime
    updated_at: datetime


class UserUpdateMe(BaseModel):
    """Fields a user may change in their own profile (all optional – partial update)."""

    display_name: Annotated[str, Field(min_length=1, max_length=100)] | None = None
    password: Password | None = None
    locale: Locale | None = None
    timezone: str | None = None
    unit_system: UnitSystem | None = None

    _tz = field_validator("timezone")(_check_timezone)


class UserAdminUpdate(BaseModel):
    """Fields only an administrator may change."""

    role: UserRole | None = None
    is_active: bool | None = None
    display_name: Annotated[str, Field(min_length=1, max_length=100)] | None = None


class ConsentCreate(BaseModel):
    consent_type: ConsentType


class ConsentRead(ORMModel):
    id: uuid.UUID
    consent_type: ConsentType
    granted_at: datetime
    revoked_at: datetime | None
