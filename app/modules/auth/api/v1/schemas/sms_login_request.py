"""`POST /auth/login` 的 sms 变体。"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from app.modules.auth.api.v1.schemas.login_request_base import LoginRequestBase
from app.modules.auth.constants import (
    PHONE_LENGTH,
    PHONE_PATTERN,
    SMS_CODE_MAX_LENGTH,
    GrantType,
)
from app.modules.auth.credentials import SmsCredentials


class SmsLoginRequest(LoginRequestBase):
    """手机验证码登录。没有图形验证码——收得到短信本身就是一次所有权验证。"""

    grant_type: Literal[GrantType.SMS] = Field(alias="grantType", description="授权类型")
    phone: str = Field(
        pattern=PHONE_PATTERN,
        max_length=PHONE_LENGTH,
        description="账号绑定的手机号",
    )
    sms_code: str = Field(
        alias="smsCode",
        min_length=1,
        max_length=SMS_CODE_MAX_LENGTH,
        description="POST /auth/sms/code 发到手机上的验证码",
    )

    def to_credentials(self) -> SmsCredentials:
        return SmsCredentials(
            client_id=self.client_id,
            tenant_id=self.tenant_id,
            phone=self.phone,
            sms_code=self.sms_code,
        )
