"""`POST /auth/login` 的 email 变体。"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, field_validator

from app.core.emailaddr import normalize_email
from app.modules.auth.api.v1.schemas.login_request_base import LoginRequestBase
from app.modules.auth.constants import (
    EMAIL_CODE_MAX_LENGTH,
    EMAIL_MAX_LENGTH,
    EMAIL_PATTERN,
    GrantType,
)
from app.modules.auth.credentials import EmailCredentials


class EmailLoginRequest(LoginRequestBase):
    """邮箱验证码登录。没有图形验证码——邮件本身就是一次所有权验证。"""

    grant_type: Literal[GrantType.EMAIL] = Field(alias="grantType", description="授权类型")
    email: str = Field(
        pattern=EMAIL_PATTERN,
        max_length=EMAIL_MAX_LENGTH,
        description="账号绑定的邮箱",
    )
    email_code: str = Field(
        alias="emailCode",
        min_length=1,
        max_length=EMAIL_CODE_MAX_LENGTH,
        description="POST /auth/email/code 发到邮箱里的验证码",
    )

    # 必须和发码那个接口归一到同一个值：验证码在 redis 里就是按这个地址存的，登录页和发码
    # 时大小写填得不一样，用户收到了信也会被告知"验证码已失效"
    _normalized_email = field_validator("email", mode="before")(normalize_email)

    def to_credentials(self) -> EmailCredentials:
        return EmailCredentials(
            client_id=self.client_id,
            tenant_id=self.tenant_id,
            email=self.email,
            email_code=self.email_code,
        )
