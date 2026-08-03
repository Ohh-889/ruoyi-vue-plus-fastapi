"""`POST /auth/login` 的 password 变体。"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from app.modules.auth.api.v1.schemas.login_request_base import LoginRequestBase
from app.modules.auth.constants import (
    LOGIN_PASSWORD_MAX_LENGTH,
    LOGIN_USERNAME_MAX_LENGTH,
    GrantType,
)
from app.modules.auth.credentials import PasswordCredentials


class PasswordLoginRequest(LoginRequestBase):
    """账号密码登录。"""

    grant_type: Literal[GrantType.PASSWORD] = Field(alias="grantType", description="授权类型")
    username: str = Field(
        alias="userName",
        max_length=LOGIN_USERNAME_MAX_LENGTH,
        description="账号",
    )
    password: str = Field(max_length=LOGIN_PASSWORD_MAX_LENGTH, description="密码明文")
    code: str | None = Field(None, description="图形验证码的答案，验证码关闭时不用传")
    uuid: str | None = Field(None, description="GET /auth/code 返回的 uuid，验证码关闭时不用传")

    def to_credentials(self) -> PasswordCredentials:
        # uuid / code 这两个名字沿用 RuoYi，对已经在用的调用方是既成事实。内部不跟着它们叫。
        return PasswordCredentials(
            client_id=self.client_id,
            tenant_id=self.tenant_id,
            username=self.username,
            password=self.password,
            captcha_id=self.uuid,
            captcha_answer=self.code,
        )
