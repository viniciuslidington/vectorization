"""Public domain models and HTTP schemas for identity and authentication."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

type UserId = UUID
type UserStatus = Literal["active", "disabled", "pending_deletion"]


class User(BaseModel):
    """Authenticated user context injected into protected endpoints (AUTH-14)."""

    model_config = ConfigDict(frozen=True)

    id: UserId
    email_verified: bool
    token_version: int
    status: UserStatus = "active"
    sid: UUID | None = None


class RegisterRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)
    display_name: str = Field(default="", max_length=120)
    invite_code: str | None = Field(default=None, max_length=128)
    terms_accepted: bool = True
    terms_version: str | None = Field(default=None, max_length=64)

    @field_validator("terms_accepted")
    @classmethod
    def _validate_terms_accepted(cls, value: bool) -> bool:
        if not value:
            raise ValueError("terms_accepted must be true.")
        return value


class LoginRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)


class VerifyEmailRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    token: str = Field(min_length=16, max_length=512)


class ForgotPasswordRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    email: str = Field(min_length=3, max_length=254)


class ResetPasswordRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    token: str = Field(min_length=16, max_length=512)
    password: str = Field(min_length=1, max_length=256)


class SessionUserView(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UserId
    email: str
    display_name: str
    email_verified: bool
    has_password: bool
    providers: tuple[str, ...]


class SessionView(BaseModel):
    model_config = ConfigDict(frozen=True)

    authenticated: bool
    user: SessionUserView | None
    csrf_token: str


class DeviceSessionView(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID
    user_agent: str
    ip_prefix: str | None
    created_at: datetime
    last_used_at: datetime
    current: bool


class DeviceSessionListView(BaseModel):
    model_config = ConfigDict(frozen=True)

    items: tuple[DeviceSessionView, ...]


class MeView(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UserId
    email: str
    display_name: str
    email_verified: bool
    has_password: bool
    providers: tuple[str, ...]
    status: UserStatus
    terms_version: str | None
    accepted_at: datetime | None
    created_at: datetime
    last_login_at: datetime | None


class UpdateMeRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    display_name: str = Field(min_length=0, max_length=120)


class ChangePasswordRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


class DeleteAccountRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    password: str | None = Field(default=None, max_length=256)


class OkMessageView(BaseModel):
    model_config = ConfigDict(frozen=True)

    message: str
