"""缓存监控 v1 路由。

路径沿用 RuoYi 的 `/monitor/cache`，前端不用改。

没有挂 `OperLogRoute`：这里只有一条查询接口，查询接口本来就不记操作日志。以后加了清理缓存
那类写接口，记得把 route_class 补上，它不从父路由继承。
"""

from __future__ import annotations

from fastapi import APIRouter

from app.core.response import R
from app.modules.auth.dependencies import require_perm
from app.modules.cache.api.deps import CacheMonitorServiceDep
from app.modules.cache.api.v1.schemas import CacheInfoResponse
from app.modules.cache.constants import CachePerm

router = APIRouter(prefix="/monitor/cache", tags=["monitor-cache"])


@router.get(
    "",
    response_model=R[CacheInfoResponse],
    dependencies=[require_perm(CachePerm.LIST)],
    summary="获取缓存监控信息",
)
async def get_cache_info(service: CacheMonitorServiceDep) -> R[CacheInfoResponse]:
    """redis 的运行信息、key 总数和命令调用次数。"""
    overview = await service.overview()
    return R.ok(CacheInfoResponse.from_overview(overview))
