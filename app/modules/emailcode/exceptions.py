"""邮箱验证码的业务异常，以及它们对外表现成什么 HTTP。

异常类本身不带 HTTP 语义，状态码只出现在下面那张表里。
"""

from __future__ import annotations

from http import HTTPStatus

from app.core.exceptions import ErrorMapping


class EmailCodeError(Exception):
    """邮箱验证码模块的业务异常基类。"""


class EmailCodeExpired(EmailCodeError):
    """答案已经不在存储里：超过有效期，或者这个码已经被用过一次。"""

    def __init__(self, email: str) -> None:
        super().__init__(f"邮箱验证码已失效：{email}")
        self.email = email


class EmailCodeMismatch(EmailCodeError):
    """用户填的和发出去的对不上。

    异常里不带正确答案，它会进日志，而日志的可见范围远大于这次请求。
    """

    def __init__(self, email: str) -> None:
        super().__init__(f"邮箱验证码错误：{email}")
        self.email = email


class EmailCodeTooFrequent(EmailCodeError):
    """上一封还在冷却期内，不给重发。"""

    def __init__(self, email: str, retry_after_seconds: int) -> None:
        super().__init__(f"{email} 的验证码还在冷却期，{retry_after_seconds} 秒后可重发")
        self.email = email
        self.retry_after_seconds = retry_after_seconds


# 由 app/main.py 在启动时登记进全局映射表。
EMAIL_CODE_ERROR_MAPPINGS: dict[type[Exception], ErrorMapping] = {
    # 和图形验证码一样用 400：填错属于请求内容不对，还没走到身份认证那一步。
    EmailCodeExpired: ErrorMapping(HTTPStatus.BAD_REQUEST, "验证码已失效，请重新获取"),
    EmailCodeMismatch: ErrorMapping(HTTPStatus.BAD_REQUEST, "验证码错误，请重新获取"),
    # 429 而不是 400：请求本身没毛病，是发得太密了，等一会儿同样的请求就能成功。
    # 表里不填 Retry-After：还要等几秒取决于上一封发出去多久，异常实例上的
    # retry_after_seconds 会盖掉这里，见 core.exceptions.retry_after_for。
    EmailCodeTooFrequent: ErrorMapping(
        HTTPStatus.TOO_MANY_REQUESTS, "验证码发送过于频繁，请稍后再试"
    ),
}
