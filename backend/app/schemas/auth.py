from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class AuthPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BootstrapAdminRequest(AuthPayload):
    username: str = Field(min_length=3, max_length=80)
    full_name: str = Field(min_length=2, max_length=200)
    password: str = Field(min_length=12, max_length=256)

    @field_validator("username", "full_name")
    @classmethod
    def strip_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Value cannot be blank")
        return value


class LoginRequest(AuthPayload):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=256)


class UserCreate(AuthPayload):
    username: str = Field(min_length=3, max_length=80)
    full_name: str = Field(min_length=2, max_length=200)
    password: str = Field(min_length=12, max_length=256)
    role_name: Literal["Admin", "Teacher", "Reviewer"] = "Teacher"

    @field_validator("username", "full_name")
    @classmethod
    def strip_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Value cannot be blank")
        return value


class RegisterRequest(AuthPayload):
    """Public self-registration; new accounts are always Teachers."""
    username: str = Field(min_length=3, max_length=80)
    full_name: str = Field(min_length=2, max_length=200)
    password: str = Field(min_length=12, max_length=256)

    @field_validator("username", "full_name")
    @classmethod
    def strip_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Value cannot be blank")
        return value


class UserUpdate(AuthPayload):
    full_name: str | None = Field(default=None, min_length=2, max_length=200)
    role_name: Literal["Admin", "Teacher", "Reviewer"] | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=12, max_length=256)

    @field_validator("full_name")
    @classmethod
    def strip_optional_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("Value cannot be blank")
        return value

