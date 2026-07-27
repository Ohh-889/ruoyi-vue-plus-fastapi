"""本模块的装配点：把端口接上具体实现，并把配置读成参数。

**唯一一处 `domain` 的 Protocol 和 `infrastructure` 的实现同时出现的地方。**
这里按配置在两种验证码之间选一个——那是装配，不是业务判断（业务判断指"要不要出验证码"，
它在 `application/commands.py` 里）。

工厂**每个请求新建一个**：它内部持有 PIL 字体对象，多线程共用不安全，而新建的代价约
0.15ms（见 `infrastructure/images.py` 的说明）。
"""

from __future__ import annotations

from datetime import timedelta
from typing import Annotated

from fastapi import Depends

from app.api.deps import RedisDep
from app.config import get_settings
from app.modules.captcha.domain.ports import CaptchaCodeStore, CaptchaFactory
from app.modules.captcha.infrastructure.images import CharCaptchaFactory, MathCaptchaFactory
from app.modules.captcha.infrastructure.store import RedisCaptchaStore


def get_captcha_factory() -> CaptchaFactory:
    settings = get_settings()
    if settings.captcha_type == "math":
        return MathCaptchaFactory(number_length=settings.captcha_number_length)
    return CharCaptchaFactory(length=settings.captcha_char_length)


def get_captcha_store(redis: RedisDep) -> CaptchaCodeStore:
    return RedisCaptchaStore(redis, ttl=timedelta(minutes=get_settings().captcha_expire_minutes))


def captcha_enabled() -> bool:
    """把开关做成依赖而不是让用例自己读配置：应用层不认识 `app.config`，
    测试里也能用 `dependency_overrides` 一行切换，不必去改全局 Settings。"""
    return get_settings().captcha_enabled


CaptchaFactoryDep = Annotated[CaptchaFactory, Depends(get_captcha_factory)]
CaptchaStoreDep = Annotated[CaptchaCodeStore, Depends(get_captcha_store)]
CaptchaEnabledDep = Annotated[bool, Depends(captcha_enabled)]
