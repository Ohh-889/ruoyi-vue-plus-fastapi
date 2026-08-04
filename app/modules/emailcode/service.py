"""邮箱验证码的用例编排，本模块的业务规则都在这里。

这一层只认邮箱地址，不知道邮箱背后有没有账号——"给谁发"是调用方的策略。
`app/modules/auth/` 只给注册过的邮箱发，理由写在它的 README 里。

verify 和 captcha 一样没有对应的 HTTP 接口：单独开一个校验接口等于给攻击者一个不带
任何凭据、可以无限试答案的入口。
"""

from __future__ import annotations

import secrets
from datetime import timedelta

from app.infra.mail import Mailer
from app.modules.emailcode import mail
from app.modules.emailcode.constants import CODE_LENGTH
from app.modules.emailcode.exceptions import (
    EmailCodeExpired,
    EmailCodeMismatch,
    EmailCodeTooFrequent,
)
from app.modules.emailcode.repository import EmailCodeRepository


class EmailCodeService:
    def __init__(
        self,
        repository: EmailCodeRepository,
        mailer: Mailer,
        *,
        ttl: timedelta,
        resend_interval: timedelta,
    ) -> None:
        self._repository = repository
        self._mailer = mailer
        self._ttl = ttl
        self._resend_interval = resend_interval

    async def send(self, email: str) -> None:
        """出一个码，存进 redis 再发出去。

        先占冷却位：占不到说明上一封还在冷却期内，直接拒绝，一个码都不生成。冷却是这个
        接口目前唯一的防滥用手段——它没有任何身份凭据，谁都能调。

        存答案在发信之前。反过来的话，信到了而答案还没落库，用户填了会被告知"验证码已失效"。
        发信失败时冷却位不回滚，用户得等满一个间隔才能重试：回滚的话，一个发不出去的地址
        就成了不限速的重试入口。
        """
        if not await self._repository.start_cooldown(email):
            raise EmailCodeTooFrequent(email, int(self._resend_interval.total_seconds()))

        code = _new_code()
        await self._repository.save(email, code)
        await self._mailer.send(
            to=[email],
            subject=mail.SUBJECT,
            text=mail.render_text(code, self._ttl),
            html=mail.render_html(code, self._ttl),
        )

    async def verify(self, email: str, submitted: str) -> None:
        """校验用户填的码，不通过就抛异常。

        返回 None 而不是 bool，避免调用方写出 if verify(...) 然后忘了 else。

        **答错不作废**，用户可以接着重输同一个码。作废的话，手滑输错一个数字就得重新收一封
        信，而重发还卡着冷却。挡暴力猜码的是外面那层 `LoginLockout`：它按"租户 + 邮箱"计数，
        错几次就锁住，6 位码在这么少的机会里猜不中。
        """
        code = await self._repository.peek(email)
        if code is None:
            raise EmailCodeExpired(email)

        if not secrets.compare_digest(code, submitted.strip()):
            raise EmailCodeMismatch(email)

        # 答对了才作废。删不到说明并发的另一个请求已经用掉了它，这次不能也算数。
        if not await self._repository.consume(email):
            raise EmailCodeExpired(email)


def _new_code() -> str:
    """定长的纯数字码。

    用 secrets 不用 random：random 的序列可以从少量样本推出来，而这个码就是一次登录的
    全部凭据。
    """
    return f"{secrets.randbelow(10**CODE_LENGTH):0{CODE_LENGTH}d}"
