"""验证码用例：出题、验答案。

两个用例都是写操作（都会动存储），所以都在 commands 里，没有 `queries.py`。

**为什么 `verify_captcha` 没有对应的 HTTP 接口**：它不是"以后可能用到"的预留（CLAUDE.md
第 7 条禁止那种），而是这个功能的另一半——出题时存进去的答案如果没人取，整个模块就只是个
画图工具。校验发生在**登录用例内部**，不是一个独立接口：单独暴露 `POST /auth/code/verify`
反而会给攻击者一个不带账号密码、可以无限试答案的靶子。auth 模块落地时按 CLAUDE.md 2.2 的
跨模块规则调这里：

    from app.modules.captcha.application import commands as captcha_commands
    await captcha_commands.verify_captcha(body.uuid, body.code, store=store)
"""

from __future__ import annotations

from uuid import uuid4

from app.modules.captcha.application.dto import CaptchaView
from app.modules.captcha.domain.exceptions import CaptchaExpired, CaptchaMismatch
from app.modules.captcha.domain.ports import CaptchaCodeStore, CaptchaFactory


async def issue_captcha(
    *,
    factory: CaptchaFactory,
    store: CaptchaCodeStore,
    enabled: bool,
) -> CaptchaView:
    """出一张验证码：图发给前端，答案留在存储里。

    `enabled` 由接口层从配置读出来传进来，**判断本身留在这里**——接口层里不写业务 if
    （CLAUDE.md 2.1）。关掉时提前返回，一次 redis 都不打。
    """
    if not enabled:
        return CaptchaView(enabled=False)

    challenge_id = uuid4().hex
    captcha = await factory.create()
    # 先出图再存答案：反过来的话，画图失败会在存储里留下一个永远等不到人来验的答案。
    await store.save(challenge_id, captcha.code)

    return CaptchaView(
        enabled=True,
        challenge_id=challenge_id,
        image_base64=captcha.image_base64,
    )


async def verify_captcha(challenge_id: str, submitted: str, *, store: CaptchaCodeStore) -> None:
    """校验用户填的验证码，不通过就抛异常。

    **验证码关闭时调用方直接别调这个函数**，而不是在这里判开关：开关一旦漏到这里，
    "关掉验证码"就变成了"任何答案都算对"，两者在代码里长得一模一样，出事时查不出来。

    返回 None 而不是 bool，是为了让调用方没法写出 `if verify(...)` 然后忘记处理 else ——
    校验失败必须中断登录，那就该是异常。
    """
    code = await store.take(challenge_id)
    if code is None:
        raise CaptchaExpired(challenge_id)
    if not code.matches(submitted):
        # 答错也已经把答案取走了（take 的语义），用户必须换一张新的重来，
        # 否则同一张图可以一直试。
        raise CaptchaMismatch(challenge_id)
