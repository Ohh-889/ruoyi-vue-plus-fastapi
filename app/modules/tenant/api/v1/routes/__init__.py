"""租户管理 v1 路由。

RuoYi 那边是两个 Controller、两个前缀（`/system/tenant` 和 `/system/tenant/package`），这里
照搬，一个前缀一个模块。对外只导出合并后的 `router`，全局 `app/api/v1/router.py` 因此只挂
一行。

**整个路由只在 `TENANT_ENABLED` 打开时挂载**，对应 RuoYi 那个
`@ConditionalOnProperty(value = "tenant.enable", havingValue = "true")`。关着的时候这几条路径
根本不存在，回的是 404。

套餐那一份先 include：`/system/tenant/package/...` 比 `/system/tenant/{record_id}` 多一段，
两边本来就不会串味，但顺序摆对了，以后往租户那边加两段路径的接口时不用重新想一遍。

合并不会把子路由的 `route_class` 弄丢，操作日志照常采集。
"""

from fastapi import APIRouter

from app.modules.tenant.api.v1.routes.tenant_package_routes import router as package_router
from app.modules.tenant.api.v1.routes.tenant_routes import router as tenant_router

router = APIRouter()
router.include_router(package_router)
router.include_router(tenant_router)

__all__ = ["router"]
