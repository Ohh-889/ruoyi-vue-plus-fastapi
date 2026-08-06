"""字典管理 v1 路由。

RuoYi 那边是两个 Controller、两个前缀（`/system/dict/type` 和 `/system/dict/data`），这里照搬，
一个前缀一个模块。对外只导出合并后的 `router`，全局 `app/api/v1/router.py` 因此只挂一行。

合并不会把子路由的 `route_class` 弄丢，操作日志照常采集。tests/modules/dict/test_router.py 会
盯着这一点：真丢了的话写接口全都不进日志，而接口本身照样是 200。
"""

from fastapi import APIRouter

from app.modules.dict.api.v1.routes.dict_data_routes import router as dict_data_router
from app.modules.dict.api.v1.routes.dict_type_routes import router as dict_type_router

router = APIRouter()
router.include_router(dict_type_router)
router.include_router(dict_data_router)

__all__ = ["router"]
