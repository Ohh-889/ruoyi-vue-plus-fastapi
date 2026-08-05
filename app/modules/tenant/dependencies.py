"""装配：把 service 需要的东西接上。全模块唯一一处。"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.api.deps import SessionDep
from app.config import get_settings
from app.modules.tenant.repository import TenantRepository
from app.modules.tenant.service import TenantService


def get_tenant_service(session: SessionDep) -> TenantService:
    return TenantService(TenantRepository(session), enabled=get_settings().tenant_enabled)


TenantServiceDep = Annotated[TenantService, Depends(get_tenant_service)]
