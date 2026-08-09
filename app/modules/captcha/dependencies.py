"""装配：把 service 需要的东西接上，并把配置读成参数。

全模块唯一一处知道用哪个生成器、答案存哪、开关在哪读的地方。测试里换实现走这里：

    app.dependency_overrides[get_captcha_service] = lambda: FakeService()

生成器每个请求新建一个，它内部持有的 PIL 字体对象多线程共用不安全（见 generators/base.py）。

放模块根上而不是 `api/deps.py`：auth 的密码登录要拿 `CaptchaServiceDep` 校验验证码，而跨模块
import 对方的 `api/` 是不允许的。
"""

from __future__ import annotations

from datetime import timedelta
from typing import Annotated

from fastapi import Depends

from app.api.deps import RedisDep
from app.config import get_settings
from app.modules.captcha.generators import (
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
