"""装配从模块根的 `dependencies.py` 再导出。

auth 要拿 `CaptchaServiceDep`，跨模块 import 对方的 `api/` 是不允许的，所以定义搬去了模块根。
本模块的路由和测试照旧从 `api/deps` 拿，`dependency_overrides` 的 key 也还是同一个函数对象。
"""

from __future__ import annotations

from app.modules.captcha.dependencies import (
    CaptchaServiceDep,
    get_captcha_generator,
    get_captcha_repository,
    get_captcha_service,
)

__all__ = [
    "CaptchaServiceDep",
    "get_captcha_generator",
    "get_captcha_repository",
    "get_captcha_service",
]
