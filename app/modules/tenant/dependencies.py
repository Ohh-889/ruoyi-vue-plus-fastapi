"""装配：把 service 需要的东西接上。全模块唯一一处。"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.api.deps import SessionDep
from app.modules.tenant.repository import TenantRepository
from app.modules.tenant.service import TenantService


def get_tenant_repository(session: SessionDep) -> TenantRepository:
    return TenantRepository(session)


def get_tenant_service(
    repository: Annotated[TenantRepository, Depends(get_tenant_repository)],
) -> TenantService:
    return TenantService(repository)


TenantServiceDep = Annotated[TenantService, Depends(get_tenant_service)]
