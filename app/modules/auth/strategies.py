"""每种登录方式怎么认人。

对应 RuoYi 的 `IAuthStrategy` 那一组实现，但只保留了**各方式真正不同的那一步**：验它自己的
挑战、把凭据换成一个用户。客户端校验、租户校验、记最后登录、签发令牌在所有方式里一模一样，
留在 `AuthService.login` 里。RuoYi 的五个策略各自抄了一遍建 token 的六行代码，改令牌时长
要改五处。

加一种登录方式：`constants.py` 的 `GrantType` 加成员、`schemas.py` 加请求体变体、这里加一个
类、`dependencies.py` 的注册表加一行。`AuthService` 不动。
"""

from __future__ import annotations

from typing import Protocol

from app.modules.auth.lockout import LoginLockout
from app.modules.auth.schemas import (
    EmailCodeRequest,
    EmailLoginRequest,
    LoginRequestBase,
    PasswordLoginRequest,
)
from app.modules.captcha.service import CaptchaService
from app.modules.emailcode.service import EmailCodeService
from app.modules.user.service import AuthenticatedUser, UserService


class LoginStrategy[RequestT: LoginRequestBase](Protocol):
    """一种登录方式：从请求里认出这是谁，认不出就抛异常。"""

    async def identify(self, request: RequestT) -> AuthenticatedUser: ...


class PasswordLogin:
    """账号密码 + 图形验证码。"""

    def __init__(self, users: UserService, captcha: CaptchaService, lockout: LoginLockout) -> None:
        self._users = users
        self._captcha = captcha
        self._lockout = lockout

    async def identify(self, request: PasswordLoginRequest) -> AuthenticatedUser:
        """先验图形验证码再查账号：它便宜，又正是用来挡批量试密码的。

        只有比密码那一步进 `guard`。验证码错不算一次输错——不知道密码的人也能触发它，
        算进去就等于给了任何人一个锁死别人账号的开关。
        """
        if self._captcha.enabled:
            # 开着验证码却没传，落到 verify 里就是查不到答案，报"验证码已失效"
            await self._captcha.verify(request.uuid or "", request.code or "")

        async with self._lockout.guard(request.tenant_id, request.username):
            return await self._users.authenticate(
                tenant_id=request.tenant_id,
                username=request.username,
                password=request.password,
            )


class EmailLogin:
    """邮箱验证码。没有图形验证码那一步——发码接口自己带冷却，收得到信才有码可填。

    发码和验码都在这里。挑战由谁发出、由谁判对错，是同一个决定：改发码的范围（比如以后
    允许给未注册地址发）而忘了改验码那边，就是一条能绕过的登录路。
    """

    def __init__(self, users: UserService, codes: EmailCodeService, lockout: LoginLockout) -> None:
        self._users = users
        self._codes = codes
        self._lockout = lockout

    async def send_code(self, request: EmailCodeRequest) -> None:
        """给邮箱发一个登录验证码。

        只给这个租户下真实存在的邮箱发。不查的话（RuoYi 就不查），任何人都能拿这个接口
        用我们的 SMTP 账号往任意地址发信，几轮下来发信域名就进黑名单了。

        地址没注册时当作成功返回，不告诉调用方。回一个"该邮箱未注册"等于开放了一个枚举
        用户邮箱的接口，而这个接口不需要任何凭据。
        """
        if not await self._users.email_exists(request.tenant_id, request.email):
            return
        await self._codes.send(request.email)

    async def identify(self, request: EmailLoginRequest) -> AuthenticatedUser:
        """先验码再查账号。

        顺序反过来的话，"这个邮箱有没有注册"就能靠随便填一个码试出来：查不到账号和码填错
        是两个不同的响应。先验码则要求对方先收得到那封信。

        这里的凭据就是那个码，所以 `guard` 圈的是验码，不是查账号：查账号失败说明这个邮箱
        没注册，那不是"输错了"。
        """
        async with self._lockout.guard(request.tenant_id, request.email):
            await self._codes.verify(request.email, request.email_code)

        return await self._users.get_active_by_email(request.tenant_id, request.email)
