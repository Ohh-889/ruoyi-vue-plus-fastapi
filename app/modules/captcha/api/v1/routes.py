"""验证码路由。

路径挂在 /auth 下，对前端来说它就是登录流程的一步。auth 模块的路由也用这个前缀，
不冲突，FastAPI 按完整路径匹配。

不标 @oper_log：每次打开登录页都会调一次，记操作日志会把表撑爆，也没有审计价值。
"""

from __future__ import annotations

from fastapi import APIRouter

from app.core.response import R
from app.modules.captcha.api.deps import CaptchaServiceDep
from app.modules.captcha.api.v1.schemas import CaptchaResponse

router = APIRouter(prefix="/auth", tags=["captcha"])


@router.get("/code", response_model=R[CaptchaResponse], summary="获取图形验证码", tags=["验证码"])
async def get_captcha_code(service: CaptchaServiceDep) -> R[CaptchaResponse]:
    return R.ok(CaptchaResponse.from_challenge(await service.issue()))
