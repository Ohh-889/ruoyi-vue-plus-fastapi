"""装配：把 service 需要的东西接上。全模块唯一一处。"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.api.deps import RedisDep
from app.modules.cache.service import CacheMonitorService


def get_cache_monitor_service(redis: RedisDep) -> CacheMonitorService:
    return CacheMonitorService(redis)


CacheMonitorServiceDep = Annotated[CacheMonitorService, Depends(get_cache_monitor_service)]
