"""所有登录方式共同的形状。"""

from __future__ import annotations

from typing import Protocol

from app.modules.auth.credentials import LoginCredentials
from app.modules.user.service import AuthenticatedUser


class LoginStrategy[CredentialsT: LoginCredentials](Protocol):
    """一种登录方式：从凭据里认出这是谁，认不出就抛异常。

    实现不继承它，靠形状匹配 —— 同一个包里的 `PasswordLogin` / `EmailLogin` 都是普通类。
    哪个 `GrantType` 用哪个实现在 `api/deps.py` 的 `get_login_strategies`。

    收的是 `credentials/` 里的凭据，不是请求体。一种凭据对着这个包里的一种方式。让策略认对外
    契约的话，改一次别名或者出一版 v2 就要动到每一种登录方式。
    """

    async def identify(self, credentials: CredentialsT) -> AuthenticatedUser: ...
