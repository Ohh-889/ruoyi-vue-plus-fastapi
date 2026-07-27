"""验证码的业务异常，以及它们对外表现成什么 HTTP。

异常类本身不带 HTTP 语义，状态码只出现在下面那张表里。

这两个异常目前由登录流程触发，不是本模块的接口抛的。映射表按异常归属的模块放，
不按谁抛的，否则同一个异常会在几个模块里各登记一份。
"""

from __future__ import annotations

from http import HTTPStatus

from app.core.exceptions import ErrorMapping


class CaptchaError(Exception):
    """验证码模块的业务异常基类。"""


class CaptchaExpired(CaptchaError):
    """答案已经不在存储里：超过有效期，或者这张验证码已经被提交过一次。

    和"答错了"分开，是因为前端的处理不同：过期要自动换一张图重来，
    答错只需要提示看清楚再填。
    """

    def __init__(self, challenge_id: str) -> None:
        super().__init__(f"验证码已失效：{challenge_id}")
        self.challenge_id = challenge_id


class CaptchaMismatch(CaptchaError):
    """用户填的和答案对不上。

    异常里不带正确答案，它会进日志，而日志的可见范围远大于这次请求。
    """

    def __init__(self, challenge_id: str) -> None:
        super().__init__(f"验证码错误：{challenge_id}")
        self.challenge_id = challenge_id


# 由 app/main.py 在启动时登记进全局映射表。
#
# 用 BAD_REQUEST 而不是 UNAUTHORIZED：验证码填错属于请求内容不对，还没走到身份认证那一步。
# 不给单独的业务码，前端拿到它只是弹 msg 并换一张图。
CAPTCHA_ERROR_MAPPINGS: dict[type[Exception], ErrorMapping] = {
    # 文案要让用户知道去重新获取，这张图已经作废了，再填也不会对。
    CaptchaExpired: ErrorMapping(HTTPStatus.BAD_REQUEST, "验证码已失效，请重新获取"),
    CaptchaMismatch: ErrorMapping(HTTPStatus.BAD_REQUEST, "验证码错误，请重新获取"),
}
