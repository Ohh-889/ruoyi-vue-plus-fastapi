"""Aggregates all v1 endpoint routers."""

from fastapi import APIRouter

from app.api.manifests import all_manifests
from app.api.v1.endpoints import general, health, sse, websocket
from app.config import get_settings

router = APIRouter()
# 无主接口（不属于任何业务上下文）
router.include_router(general.router)
router.include_router(health.router)
router.include_router(websocket.router)
router.include_router(sse.router)

# 业务模块：路由定义在模块自己的目录里，由各自的 manifest.py 声明，这里只负责挂载。
# 挂不挂得上（比如租户管理只在多租户部署下存在）是模块自己的判断，写在它的
# manifest.router_enabled 里，理由跟着条件走。
_settings = get_settings()
for _manifest in all_manifests():
    if _manifest.v1_router is not None and _manifest.router_enabled(_settings):
        router.include_router(_manifest.v1_router)
