"""`POST /auth/register` 的响应体。"""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.modules.auth.registration import RegisteredAccount


class RegisterResponse(BaseModel):
    """注册成功后返回的账号信息。注册不发令牌，前端拿到之后跳登录页。"""

    user_id: int = Field(description="新账号的用户 ID")
    username: str = Field(description="新账号的账号名")

    @classmethod
    def from_account(cls, account: RegisteredAccount) -> RegisterResponse:
        return cls(user_id=account.user_id, username=account.username)
