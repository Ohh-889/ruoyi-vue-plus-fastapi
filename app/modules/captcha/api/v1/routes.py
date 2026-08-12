"""验证码路由。

路径挂在 /auth 下，对前端来说它就是登录流程的一步。auth 模块的路由也用这个前缀，
不冲突，FastAPI 按完整路径匹配。

不标 @oper_log：每次打开登录页都会调一次，记操作日志会把表撑爆，也没有审计价值。
"""

from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends

from app.api.ratelimit import rate_limit
from app.core.response import R
from app.modules.captcha.api.deps import CaptchaServiceDep
from app.modules.captcha.api.v1.schemas import CaptchaResponse

router = APIRouter(prefix="/auth", tags=["captcha"])


@router.get(
    "/code",
    response_model=R[CaptchaResponse],
    summary="获取图形验证码",
    tags=["验证码"],
    # 画一张图是 1ms 级的 CPU 活，不限的话单个 IP 循环调用就是一条廉价的资源耗尽路径。
    # 阈值沿用 RuoYi 的 60 秒 10 次：打开登录页只调一次，剩下的额度留给"看不清，换一张"。
    # 限的是 IP，所以 NAT 后面的一整个办公网共用这 10 次。真撞上了调大 limit，别改成不限。
    dependencies=[Depends(rate_limit("captcha_code_ip", limit=10, window=timedelta(minutes=1)))],
)
async def get_captcha_code(service: CaptchaServiceDep) -> R[CaptchaResponse]:
    return R.ok(CaptchaResponse.from_challenge(await service.issue()))
