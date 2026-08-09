"""邮箱验证码登录，连同它的发码入口。"""

from __future__ import annotations

import structlog

from app.modules.auth.credentials import EmailCredentials
from app.modules.auth.lockout import LoginLockout
from app.modules.emailcode.service import EmailCodeService
from app.modules.user.service import AuthenticatedUser, UserService

logger = structlog.get_logger(__name__)


class EmailLogin:
    """邮箱验证码。没有图形验证码那一步——发码接口自己带冷却，收得到信才有码可填。

    发码和验码都在这里。挑战由谁发出、由谁判对错，是同一个决定：改发码的范围（比如以后
    允许给未注册地址发）而忘了改验码那边，就是一条能绕过的登录路。
    """

    def __init__(self, users: UserService, codes: EmailCodeService, lockout: LoginLockout) -> None:
        self._users = users
        self._codes = codes
        self._lockout = lockout

    async def send_code(self, email: str, *, tenant_id: str) -> None:
        """给邮箱发一个登录验证码。

        只给这个租户下真实存在的邮箱发。不查的话（RuoYi 就不查），任何人都能拿这个接口
        用我们的 SMTP 账号往任意地址发信，几轮下来发信域名就进黑名单了。

        地址没注册时当作成功返回，不告诉调用方。回一个"该邮箱未注册"等于开放了一个枚举
        用户邮箱的接口，而这个接口不需要任何凭据。
        """
        if not await self._users.email_exists(tenant_id, email):
            # "点了发送没收到"从接口响应和邮件日志里都看不出原因。
            logger.info("邮箱未注册，跳过发码", tenant_id=tenant_id, email=email)
            return
        await self._codes.send(email)

    async def identify(self, credentials: EmailCredentials) -> AuthenticatedUser:
        """先验码再查账号。

        顺序反过来的话，"这个邮箱有没有注册"就能靠随便填一个码试出来：查不到账号和码填错
        是两个不同的响应。先验码则要求对方先收得到那封信。

        这里的凭据就是那个码，所以 `guard` 圈的是验码，不是查账号：查账号失败说明这个邮箱
        没注册，那不是"输错了"。
        """
        async with self._lockout.guard(credentials.tenant_id, credentials.email):
            await self._codes.verify(credentials.email, credentials.email_code)

        return await self._users.get_active_by_email(credentials.tenant_id, credentials.email)
