from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GoogleStartRequest(_Strict):
    redirect_uri: str = Field(max_length=200)
    scope_profile: Literal["base", "assistant", "manage"] = "base"


class GoogleStartResponse(BaseModel):
    authorization_url: str
    state: str


class GoogleCallbackRequest(_Strict):
    code: str = Field(min_length=1, max_length=2048)
    state: str = Field(min_length=16, max_length=256)
    redirect_uri: str = Field(max_length=200)


class RefreshRequest(_Strict):
    refresh_token: str = Field(min_length=10, max_length=256)


class UserOut(BaseModel):
    id: uuid.UUID
    email: str
    display_name: str | None


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105 — token type name, not a secret
    expires_in: int
    user: UserOut
