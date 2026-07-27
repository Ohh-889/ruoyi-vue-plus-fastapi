"""验证码 v1 路由。

**路径挂在 `/auth` 下**（对标 RuoYi 的 `GET /auth/code`）：对前端来说它就是登录流程的一步。
模块之所以独立于将来的 auth 上下文，是因为验证码有自己的一套规则和存储，auth 只需要通过
`application/commands.py` 调它（CLAUDE.md 2.2 的跨模块规则）——两个模块共用 `/auth` 前缀
不冲突，FastAPI 按完整路径匹配。

**没有 `@oper_log`**：这是每次打开登录页都会调一次的接口，记操作日志会把表撑爆，而且
"有人取了张验证码"没有任何审计价值（CLAUDE.md 4.1）。因此也不需要 `route_class=OperLogRoute`。
"""

from __future__ import annotations

from fastapi import APIRouter

from app.core.response import R
from app.modules.captcha.api.v1.deps import (
    CaptchaEnabledDep,
    CaptchaFactoryDep,
    CaptchaStoreDep,
)
from app.modules.captcha.api.v1.schemas import CaptchaResponse
from app.modules.captcha.application import commands

router = APIRouter(prefix="/auth", tags=["captcha"])


@router.get("/code", response_model=R[CaptchaResponse], summary="获取图形验证码")
async def get_captcha_code(
    factory: CaptchaFactoryDep,
    store: CaptchaStoreDep,
    enabled: CaptchaEnabledDep,
) -> R[CaptchaResponse]:
    view = await commands.issue_captcha(factory=factory, store=store, enabled=enabled)
    return R.ok(CaptchaResponse.from_view(view))
