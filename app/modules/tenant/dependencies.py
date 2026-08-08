"""装配：把读侧的两个 service 需要的东西接上。

放模块根上而不是 `api/deps.py`：auth、user、menu 三个模块要拿 `TenantServiceDep`，auth 还要
拿 `DynamicTenantServiceDep`（每个已登录请求都要问一次切没切租户），而跨模块 import 对方的
`api/` 是不允许的。

写侧的 `TenantAdminService` 在 `api/deps.py`：它要拖上五个上下文的开通入口，只有本模块的路由
用得着，摆在这里会让上面那三个模块的对象图跟着一起长。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.api.deps import RedisDep, SessionDep
from app.config import get_settings
from app.modules.tenant.dynamic import DynamicTenantStore
from app.modules.tenant.repository import TenantRepository
from app.modules.tenant.service import DynamicTenantService, TenantService


def get_tenant_service(session: SessionDep) -> TenantService:
    return TenantService(TenantRepository(session), enabled=get_settings().tenant_enabled)


TenantServiceDep = Annotated[TenantService, Depends(get_tenant_service)]


def get_dynamic_tenant_service(session: SessionDep, redis: RedisDep) -> DynamicTenantService:
    return DynamicTenantService(
        TenantRepository(session),
        DynamicTenantStore(redis),
        enabled=get_settings().tenant_enabled,
    )


DynamicTenantServiceDep = Annotated[DynamicTenantService, Depends(get_dynamic_tenant_service)]
