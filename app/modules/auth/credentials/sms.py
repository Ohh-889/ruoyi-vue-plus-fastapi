"""手机验证码登录的凭据。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from app.modules.auth.constants import GrantType
from app.modules.auth.credentials.base import LoginCredentials


@dataclass(frozen=True, slots=True, kw_only=True)
class SmsCredentials(LoginCredentials):
    """手机号和发到这个号码上的验证码。"""

    grant_type: ClassVar[GrantType] = GrantType.SMS

    phone: str
    sms_code: str

    @property
    def identity(self) -> str:
        return self.phone
