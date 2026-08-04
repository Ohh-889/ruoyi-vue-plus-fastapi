"""手机验证码的用例编排，本模块的业务规则都在这里。

这一层只认手机号，不知道号码背后有没有账号——"给谁发"是调用方的策略。
`app/modules/auth/` 只给注册过的号码发，理由写在它的 README 里。

verify 和图形验证码一样没有对应的 HTTP 接口：单独开一个校验接口等于给攻击者一个不带
任何凭据、可以无限试答案的入口。
"""

from __future__ import annotations

import secrets
from datetime import timedelta

from app.infra.sms import SmsSender
from app.modules.smscode.constants import CODE_LENGTH, CODE_PARAM
from app.modules.smscode.exceptions import SmsCodeExpired, SmsCodeMismatch, SmsCodeTooFrequent
from app.modules.smscode.repository import SmsCodeRepository


class SmsCodeService:
    def __init__(
        self,
        repository: SmsCodeRepository,
        sender: SmsSender,
        *,
        template_id: str,
        ttl: timedelta,
        resend_interval: timedelta,
    ) -> None:
        self._repository = repository
        self._sender = sender
        self._template_id = template_id
        self._ttl = ttl
        self._resend_interval = resend_interval

    async def send(self, phone: str) -> None:
        """出一个码，存进 redis 再发出去。

        先占冷却位：占不到说明上一条还在冷却期内，直接拒绝，一个码都不生成。冷却是这个
        接口目前唯一的防滥用手段——它没有任何身份凭据，谁都能调，而短信按条计费。

        存答案在发短信之前。反过来的话，短信到了而答案还没落库，用户填了会被告知
        "验证码已失效"。

        发送失败时冷却位不回滚，用户得等满一个间隔才能重试：回滚的话，一个发不出去的
        号码就成了不限速的重试入口。
        """
        if not await self._repository.start_cooldown(phone):
            raise SmsCodeTooFrequent(phone, int(self._resend_interval.total_seconds()))

        code = _new_code()
        await self._repository.save(phone, code)
        await self._sender.send(to=phone, template_id=self._template_id, params={CODE_PARAM: code})

    async def verify(self, phone: str, submitted: str) -> None:
        """校验用户填的码，不通过就抛异常。

        返回 None 而不是 bool，避免调用方写出 if verify(...) 然后忘了 else。

        **答错不作废**，用户可以接着重输同一个码。作废的话，手滑输错一个数字就得重新发一条
        短信，而重发还卡着 60 秒冷却——两条规则单独看都对，合起来就是每次手滑罚站一分钟
        外加一条短信的钱。挡暴力猜码的是外面那层 `LoginLockout`：它按"租户 + 手机号"计数，
        错几次就锁住，6 位码在这么少的机会里猜不中。
        """
        code = await self._repository.peek(phone)
        if code is None:
            raise SmsCodeExpired(phone)

        if not secrets.compare_digest(code, submitted.strip()):
            raise SmsCodeMismatch(phone)

        # 答对了才作废。删不到说明并发的另一个请求已经用掉了它，这次不能也算数。
        if not await self._repository.consume(phone):
            raise SmsCodeExpired(phone)


def _new_code() -> str:
    """定长的纯数字码。

    用 secrets 不用 random：random 的序列可以从少量样本推出来，而这个码就是一次登录的
    全部凭据。
    """
    return f"{secrets.randbelow(10**CODE_LENGTH):0{CODE_LENGTH}d}"
