"""本上下文需要外部提供的能力。

没有 `repositories.py`：验证码不是聚合，谈不上仓储，只有一个"临时寄存答案"的存储端口。
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from app.modules.captcha.domain.value_objects import Captcha, CaptchaCode


@runtime_checkable
class CaptchaFactory(Protocol):
    """出一道验证码。字符验证码和算术验证码是它的两个实现（`infrastructure/images.py`）。

    **声明成 async 是刻意的**：画图是 CPU 活（实测约 1ms/张），实现方需要有余地把它挪出
    事件循环，否则并发上来时每个请求都会把整个 loop 卡住 1ms。端口是 async 的，实现
    换成"调外部打码服务"这种真 IO 时，上层也一行不用改。
    """

    async def create(self) -> Captcha: ...


@runtime_checkable
class CaptchaCodeStore(Protocol):
    """答案的临时寄存处，按有效期自动失效。"""

    async def save(self, challenge_id: str, code: CaptchaCode) -> None:
        """存一次验证码的答案，超过有效期后自动失效。"""
        ...

    async def take(self, challenge_id: str) -> CaptchaCode | None:
        """取出答案并**同时作废**，不存在或已过期返回 None。

        取出即删是这个端口的核心语义，不是实现细节：留着的话，同一张验证码可以被反复
        提交试答案，4 位字符验证码几万次就能撞开——验证码防的正是这种自动化重试。
        实现必须保证取和删是原子的，否则并发提交时会有两个请求都拿到答案。
        """
        ...
