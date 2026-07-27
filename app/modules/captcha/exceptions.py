"""验证码的业务异常，以及它们对外表现成什么 HTTP。

**异常和映射放同一个文件**是普通档的取舍（CLAUDE.md 2.3）：改文案和加异常几乎总是同一次
改动，复杂档把它们分在 `domain/exceptions.py` 和 `api/errors.py` 是为了让领域层不知道
HTTP 的存在——这个模块没有领域层，那条约束也就没有对象。

**异常类本身仍然不带 HTTP 语义**：状态码只出现在下面那张表里，抛异常的地方不知道自己会
变成 400 还是 409。这一条两档都不许破。

**注意这两个异常目前由登录流程触发，不是本模块的接口抛的**（`service.verify` 是给 auth
模块调的）。映射表按**异常归属的模块**放，不按"谁抛的"，否则同一个异常会在多个模块里各
登记一份，改文案要改好几处。
"""

from __future__ import annotations

from http import HTTPStatus

from app.core.exceptions import ErrorMapping


class CaptchaError(Exception):
    """验证码模块的业务异常基类。

    单独设基类是为了让上层能一眼分辨"业务上说不行"和"程序出错了"：前者是预期内的结果，
    记日志不需要堆栈；后者才要报警。
    """


class CaptchaExpired(CaptchaError):
    """答案已经不在存储里了：超过有效期，或者这张验证码已经被提交过一次。

    **和"答错了"分开是有意义的**：前端对这两种情况的处理不同——过期要自动换一张图重来，
    答错只需要提示用户看清楚再填。
    """

    def __init__(self, challenge_id: str) -> None:
        super().__init__(f"验证码已失效：{challenge_id}")
        self.challenge_id = challenge_id


class CaptchaMismatch(CaptchaError):
    """用户填的和答案对不上。

    异常里**不带**正确答案：它会进日志，而日志的可见范围远大于这次请求。
    """

    def __init__(self, challenge_id: str) -> None:
        super().__init__(f"验证码错误：{challenge_id}")
        self.challenge_id = challenge_id


#: 由组装根（`app/main.py`）在启动时登记进 `core.exceptions` 的全局映射表。
#:
#: `BAD_REQUEST` 而不是 `UNAUTHORIZED`：验证码填错属于"请求内容不对"，还没走到身份认证那一步。
#: 也不给单独的业务码——前端拿到它只是弹 `msg` 并换一张图，不需要 `app/core/codes.py` 那种
#: 跨仓库流程码。
CAPTCHA_ERROR_MAPPINGS: dict[type[Exception], ErrorMapping] = {
    # 文案要让用户知道"重新获取"，因为这张图已经作废了，再填也不会对
    CaptchaExpired: ErrorMapping(HTTPStatus.BAD_REQUEST, "验证码已失效，请重新获取"),
    CaptchaMismatch: ErrorMapping(HTTPStatus.BAD_REQUEST, "验证码错误，请重新获取"),
}
