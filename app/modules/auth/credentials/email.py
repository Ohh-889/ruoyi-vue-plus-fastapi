"""邮箱验证码登录的凭据。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from app.modules.auth.constants import GrantType
from app.modules.auth.credentials.base import LoginCredentials


@dataclass(frozen=True, slots=True, kw_only=True)
class EmailCredentials(LoginCredentials):
    """邮箱和发到邮箱里的验证码。"""

    grant_type: ClassVar[GrantType] = GrantType.EMAIL

    email: str
    email_code: str

    @property
    def identity(self) -> str:
        return self.email
