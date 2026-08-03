"""`POST /auth/refreshToken` 的请求体。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class RefreshTokenRequest(BaseModel):
    """POST /auth/refreshToken 的请求体。"""

    model_config = ConfigDict(populate_by_name=True)

    refresh_token: str = Field(alias="refreshToken", description="登录时拿到的刷新令牌")
