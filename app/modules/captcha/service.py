"""验证码的用例编排：出题、验答案。

**这个模块的业务规则全在这个文件里**（普通档的约定，CLAUDE.md 2.3）：

- 开关关闭时不出图、不写 redis，只告诉前端别显示输入框
- 什么样的输入算答对（大小写不敏感、忽略两端空白、空答案永不通过）
- 答错也照样作废，必须换一张新的

规则长到第 4 条、或者开始出现状态流转时，就该按 2.3 的升档信号拆成
`domain/` + `application/`。现在还差得远。

**为什么 `verify` 没有对应的 HTTP 接口**：它不是"以后可能用到"的预留（CLAUDE.md 第 7 条禁止
那种），而是这个功能的另一半——出题时存进去的答案如果没人取，整个模块就只是个画图工具。
校验发生在**登录用例内部**，不是独立接口：单独暴露 `POST /auth/code/verify` 等于给攻击者一个
不带账号密码、可以无限试答案的靶子。auth 模块落地时按 2.2 的跨模块规则调这里：

    from app.modules.captcha.service import CaptchaService
    await captcha_service.verify(body.uuid, body.code)
"""

from __future__ import annotations

from uuid import uuid4

from app.modules.captcha.exceptions import CaptchaExpired, CaptchaMismatch
from app.modules.captcha.generator import CaptchaGenerator
from app.modules.captcha.repository import CaptchaRepository
from app.modules.captcha.schemas import CaptchaResponse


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

    async def issue(self) -> CaptchaResponse:
        """出一张验证码：图发给前端，答案留在 redis 里。

        开关判断在这里而不是 `router.py`——接口层不写业务 if（CLAUDE.md 2.1）。
        关掉时提前返回，一次 redis 都不打。
        """
        if not self._enabled:
            return CaptchaResponse(captcha_enabled=False)

        challenge_id = uuid4().hex
        captcha = await self._generator.create()
        # 先出图再存答案：反过来的话，画图失败会在 redis 里留下一个永远等不到人来验的答案。
        await self._repository.save(challenge_id, captcha.code)

        return CaptchaResponse(
            captcha_enabled=True,
            uuid=challenge_id,
            img=captcha.image_base64,
        )

    async def verify(self, challenge_id: str, submitted: str) -> None:
        """校验用户填的验证码，不通过就抛异常。

        **验证码关闭时调用方直接别调这个方法**，而不是在这里判开关：开关一旦漏进来，
        "关掉验证码"就变成了"任何答案都算对"，两者在代码里长得一模一样，出事时查不出来。

        返回 None 而不是 bool，是为了让调用方没法写出 `if verify(...)` 然后忘了处理
        else——校验失败必须中断登录，那就该是异常。
        """
        code = await self._repository.take(challenge_id)
        if code is None:
            raise CaptchaExpired(challenge_id)
        if not answer_matches(code, submitted):
            # 答错也已经把答案取走了（take 的语义），用户必须换一张新的重来，
            # 否则同一张图可以一直试。
            raise CaptchaMismatch(challenge_id)


def answer_matches(expected: str, submitted: str) -> bool:
    """用户输入的算不算对。

    **大小写不敏感**：图上画的是大写，用户不会去按 shift，区分大小写只会制造无效失败，
    并不提高安全性（字符集本来就排除了易混字符）。两端空白一律容忍——手机端输入法自动补的
    那个空格不该让人重来一次。

    `expected` 判空是必须的：空答案会让任何输入都算对，等于验证码形同虚设。生成器不会产出
    空答案，但这条兜底不能省——它挡的是"以后有人把长度配成 0"那类改动。
    """
    return bool(expected) and expected.casefold() == submitted.strip().casefold()
