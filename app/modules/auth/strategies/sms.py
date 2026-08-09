"""手机验证码登录，连同它的发码入口。"""

from __future__ import annotations

import structlog

from app.modules.auth.credentials import SmsCredentials
from app.modules.auth.lockout import LoginLockout
from app.modules.smscode.service import SmsCodeService
from app.modules.user.service import AuthenticatedUser, UserService

logger = structlog.get_logger(__name__)


class SmsLogin:
    """手机验证码。没有图形验证码那一步——发码接口自己带冷却，收得到短信才有码可填。

    发码和验码都在这里，理由同 `EmailLogin`：挑战由谁发出、由谁判对错是同一个决定，
    改发码的范围而忘了改验码那边，就是一条能绕过的登录路。
    """

    def __init__(self, users: UserService, codes: SmsCodeService, lockout: LoginLockout) -> None:
        self._users = users
        self._codes = codes
        self._lockout = lockout

    async def send_code(self, phone: str, *, tenant_id: str) -> None:
        """给手机号发一个登录验证码。

        只给这个租户下真实存在的号码发。不查的话，任何人都能拿这个接口花我们的短信费往
        任意号码发短信，还会被运营商按骚扰短信处理。

        号码没注册时当作成功返回，不告诉调用方。回一个"该号码未注册"等于开放了一个枚举
        用户手机号的接口，而这个接口不需要任何凭据。
        """
        if not await self._users.phone_exists(tenant_id, phone):
            # 同 EmailLogin：对调用方是一次成功，服务端日志里必须留下没发的理由
            logger.info("手机号未注册，跳过发码", tenant_id=tenant_id, phone=phone)
            return
        await self._codes.send(phone)

    async def identify(self, credentials: SmsCredentials) -> AuthenticatedUser:
        """先验码再查账号。

        顺序反过来的话，"这个号码有没有注册"就能靠随便填一个码试出来：查不到账号和码填错
        是两个不同的响应。先验码则要求对方先收得到那条短信。

        这里的凭据就是那个码，所以 `guard` 圈的是验码，不是查账号：查账号失败说明这个号码
        没注册，那不是"输错了"。
        """
        async with self._lockout.guard(credentials.tenant_id, credentials.phone):
            await self._codes.verify(credentials.phone, credentials.sms_code)

        return await self._users.get_active_by_phone(credentials.tenant_id, credentials.phone)
