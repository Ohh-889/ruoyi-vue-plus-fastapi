"""装配：把 service 需要的东西接上，并把配置读成参数。

**全模块唯一一处**知道"用哪个生成器、答案存哪、开关在哪读"的地方。这个注入口子是普通档
唯一不许省的东西（CLAUDE.md 2.3）：省掉之后测试只能 monkeypatch 模块属性，换个 import
写法就断；有它就能一行换掉实现——

    app.dependency_overrides[get_captcha_service] = lambda: FakeService()

按配置在两种验证码之间选一个是**装配**，不是业务判断（业务判断指"要不要出验证码"，
那在 `service.py` 里）。

生成器**每个请求新建一个**：它内部持有 PIL 字体对象，多线程共用不安全，而新建的代价约
0.15ms（见 `generator.py` 的说明）。
"""

from __future__ import annotations

from datetime import timedelta
from typing import Annotated

from fastapi import Depends

from app.api.deps import RedisDep
from app.config import get_settings
from app.modules.captcha.generator import (
    CaptchaGenerator,
    CharCaptchaGenerator,
    MathCaptchaGenerator,
)
from app.modules.captcha.repository import CaptchaRepository
from app.modules.captcha.service import CaptchaService


def get_captcha_generator() -> CaptchaGenerator:
    settings = get_settings()
    if settings.captcha_type == "math":
        return MathCaptchaGenerator(number_length=settings.captcha_number_length)
    return CharCaptchaGenerator(length=settings.captcha_char_length)


def get_captcha_repository(redis: RedisDep) -> CaptchaRepository:
    ttl = timedelta(minutes=get_settings().captcha_expire_minutes)
    return CaptchaRepository(redis, ttl=ttl)


def get_captcha_service(
    repository: Annotated[CaptchaRepository, Depends(get_captcha_repository)],
    generator: Annotated[CaptchaGenerator, Depends(get_captcha_generator)],
) -> CaptchaService:
    return CaptchaService(repository, generator, enabled=get_settings().captcha_enabled)


CaptchaServiceDep = Annotated[CaptchaService, Depends(get_captcha_service)]
