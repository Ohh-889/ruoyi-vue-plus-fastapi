"""验证码的用例编排，本模块的业务规则都在这里。

verify 没有对应的 HTTP 接口。校验发生在登录用例内部，单独开一个校验接口等于
给攻击者一个不带账号密码、可以无限试答案的入口。auth 模块这样调：

    await captcha_service.verify(body.uuid, body.code)

issue 交回的是下面那个 `Challenge`，不是响应体。响应体在 `api/v1/schemas.py`，
出 v2 时新建一个 `api/v2/` 就够了，这个文件一行不用动。
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import uuid4

from app.modules.captcha.exceptions import CaptchaExpired, CaptchaMismatch
from app.modules.captcha.generators import CaptchaGenerator
from app.modules.captcha.repository import CaptchaRepository


@dataclass(frozen=True, slots=True)
class Challenge:
    """出好的一张验证码：给前端的图，和它的标识。

    答案不在里面，它从生成器直接进了 repository，不经过用例的出参。
    """

    challenge_id: str
    # PNG 的 base64，不带 data:image/png;base64, 前缀。
    image_base64: str


class CaptchaService:
    def __init__(
        self,
        repository: CaptchaRepository,
        generator: CaptchaGenerator,
        *,
        enabled: bool,
    ) -> None:
        self._repository = repository
        self._generator = generator
        self._enabled = enabled

    @property
    def enabled(self) -> bool:
        """要不要校验验证码。

        调用方（登录、注册）据此决定调不调 verify。它们自己去读配置也行，但那样开关就
        散在几个模块里，改一处漏一处的结果是某个入口悄悄不再校验。
        """
        return self._enabled

    async def issue(self) -> Challenge | None:
        """出一张验证码：图发给前端，答案留在 redis 里。

        关掉时返回 None，一次 redis 都不打。
        """
        if not self._enabled:
            return None

        challenge_id = uuid4().hex
        captcha = await self._generator.create()
        # 先出图再存答案。反过来的话画图失败会留下一个没人来验的答案。
        await self._repository.save(challenge_id, captcha.code)

        return Challenge(challenge_id=challenge_id, image_base64=captcha.image_base64)

    async def verify(self, challenge_id: str, submitted: str) -> None:
        """校验用户填的验证码，不通过就抛异常。

        验证码关闭时调用方直接别调这个方法。开关漏进来的话，"关掉验证码"
        就变成了"任何答案都算对"，两者在代码里长得一样，出事时查不出来。

        返回 None 而不是 bool，避免调用方写出 if verify(...) 然后忘了 else。
        """
        code = await self._repository.take(challenge_id)
        if code is None:
            raise CaptchaExpired(challenge_id)
        if not answer_matches(code, submitted):
            # 答错时答案也已经被 take 取走，用户必须换一张新的，否则可以一直试。
            raise CaptchaMismatch(challenge_id)


def answer_matches(expected: str, submitted: str) -> bool:
    """用户输入的算不算对。

    不区分大小写：图上是大写，用户不会去按 shift，区分只会制造无效失败。
    两端空白也容忍，手机输入法常自动补一个空格。

    expected 判空是兜底：空答案会让任何输入都算对，挡的是以后有人把长度配成 0。
    """
    return bool(expected) and expected.casefold() == submitted.strip().casefold()
