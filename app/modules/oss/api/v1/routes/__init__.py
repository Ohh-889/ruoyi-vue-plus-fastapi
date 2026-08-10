"""oss 模块 v1 路由。

RuoYi 那边是两个 Controller、两个前缀（`/resource/oss` 和 `/resource/oss/config`），这里照搬，
一个前缀一个模块。对外只导出合并后的 `router`，全局 `app/api/v1/router.py` 因此只挂一行。

**配置路由必须先挂**：它的前缀是文件路由的前缀加一段，而文件路由上有 `DELETE /{oss_ids}`。
反过来的话 `DELETE /resource/oss/config/1` 会先撞上文件那条，`config/1` 过不了 id 的正则，
回 422。

合并不会把子路由的 `route_class` 弄丢，操作日志照常采集。
"""

from fastapi import APIRouter

from app.modules.oss.api.v1.routes.oss_config_routes import router as oss_config_router
from app.modules.oss.api.v1.routes.oss_routes import router as oss_router

router = APIRouter()
router.include_router(oss_config_router)
router.include_router(oss_router)

__all__ = ["router"]
