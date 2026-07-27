"""验证码领域异常。

**这里不出现任何 HTTP 语义**。映射登记在 `app/modules/captcha/api/errors.py`。
"""

from __future__ import annotations


class CaptchaError(Exception):
    """验证码上下文的业务异常基类。"""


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
