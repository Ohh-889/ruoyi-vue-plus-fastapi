"""用户 v1 路由。

RuoYi 那边是两个 Controller（`SysUserController` 和 `SysProfileController`），这里照搬，一个
前缀一个模块。对外只导出合并后的 `router`，模块清单因此只挂一行。

**个人中心必须先 include**：`/system/user/profile` 会被用户管理那边的 `/system/user/{user_id}`
先匹配上，然后按"用户 id 不是整数"回 422。FastAPI 按注册顺序匹配，摆反了这三条接口就没了。

合并不会把子路由的 `route_class` 弄丢，操作日志照常采集。
"""

from fastapi import APIRouter

from app.modules.user.api.v1.routes.profile_routes import router as profile_router
from app.modules.user.api.v1.routes.user_routes import router as user_router

router = APIRouter()
router.include_router(profile_router)
router.include_router(user_router)

__all__ = ["router"]
