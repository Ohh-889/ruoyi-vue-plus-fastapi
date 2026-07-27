"""验证码模块测试用的替身。

两个替身都**不继承任何东西**就满足了端口——Protocol 而不是 ABC 的好处。
"""

from __future__ import annotations

import pytest

from app.modules.captcha.domain.value_objects import Captcha, CaptchaCode


class InMemoryCaptchaStore:
    """内存版存储，`take` 同样是取出即删——测试替身必须复刻端口的语义，
    否则"验一次就作废"这条规则在测试里根本没被验证。"""

    def __init__(self) -> None:
        self.saved: dict[str, str] = {}

    async def save(self, challenge_id: str, code: CaptchaCode) -> None:
        self.saved[challenge_id] = code.value

    async def take(self, challenge_id: str) -> CaptchaCode | None:
        value = self.saved.pop(challenge_id, None)
        return None if value is None else CaptchaCode(value)


class StubCaptchaFactory:
    """出固定的验证码，测试里断言答案就不用猜。"""

    def __init__(self, code: str = "AB12", image: str = "ZmFrZS1wbmc=") -> None:
        self.code = code
        self.image = image
        self.calls = 0

    async def create(self) -> Captcha:
        self.calls += 1
        return Captcha(code=CaptchaCode(self.code), image_base64=self.image)


@pytest.fixture
def store() -> InMemoryCaptchaStore:
    return InMemoryCaptchaStore()


@pytest.fixture
def factory() -> StubCaptchaFactory:
    return StubCaptchaFactory()
