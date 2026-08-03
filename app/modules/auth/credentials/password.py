"""账号密码登录的凭据。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from app.modules.auth.constants import GrantType
from app.modules.auth.credentials.base import LoginCredentials


@dataclass(frozen=True, slots=True, kw_only=True)
class PasswordCredentials(LoginCredentials):
    """账号密码，外加这次填的图形验证码。"""

    grant_type: ClassVar[GrantType] = GrantType.PASSWORD

    username: str
    password: str
    # 两个都可空：验证码关掉时前端不传。开着却没传，落到 verify 里就是查不到答案。
    captcha_id: str | None = None
    captcha_answer: str | None = None

    @property
    def identity(self) -> str:
        return self.username
