"""装配：把 service 需要的东西接上。全模块唯一一处。

模块还没有 HTTP 接口，所以装配放在模块根上而不是 api/deps.py。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.api.deps import SessionDep
from app.modules.role.repository import RoleRepository
from app.modules.role.service import RoleService
from app.modules.user.dependencies import UserServiceDep


def get_role_service(session: SessionDep, users: UserServiceDep) -> RoleService:
    return RoleService(RoleRepository(session), users)


RoleServiceDep = Annotated[RoleService, Depends(get_role_service)]
