"""账号密码登录。图形验证码和连错锁定只长在这条路上。"""

from __future__ import annotations

from app.modules.auth.credentials import PasswordCredentials
from app.modules.auth.lockout import LoginLockout
from app.modules.captcha.service import CaptchaService
from app.modules.user.service import AuthenticatedUser, UserService


class PasswordLogin:
    """账号密码 + 图形验证码。"""

    def __init__(self, users: UserService, captcha: CaptchaService, lockout: LoginLockout) -> None:
        self._users = users
        self._captcha = captcha
        self._lockout = lockout

    async def identify(self, credentials: PasswordCredentials) -> AuthenticatedUser:
        """先验图形验证码再查账号：它便宜，又正是用来挡批量试密码的。

        只有比密码那一步进 `guard`。验证码错不算一次输错——不知道密码的人也能触发它，
        算进去就等于给了任何人一个锁死别人账号的开关。

        账号状态在 `guard` 外面判，所以密码对但账号被停用时不计数：那不是"输错了"，算进去
        的话这个人每次登录都往锁定上走一格，第 N 次拿到的是"登录失败次数过多"，中间几次
        还会被接上一句"还可以再试几次"。代价是多一次主键点查。
        """
        if self._captcha.enabled:
            # 开着验证码却没传，落到 verify 里就是查不到答案，报"验证码已失效"
            await self._captcha.verify(
                credentials.captcha_id or "", credentials.captcha_answer or ""
            )

        async with self._lockout.guard(credentials.tenant_id, credentials.username):
            user_id = await self._users.verify_credentials(
                tenant_id=credentials.tenant_id,
                username=credentials.username,
                password=credentials.password,
            )

        return await self._users.get_active(user_id)
