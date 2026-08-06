"""装配：把 service 需要的东西接上。全模块唯一一处。

装配放在模块根上而不是 `api/deps.py`：menu 模块要拿 `RoleServiceDep`，而跨模块 import 对方的
`api/` 是不允许的。

接的是 user 和 dept 模块的用例入口，不是它们的仓储。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.api.deps import SessionDep
from app.modules.dept.dependencies import DeptServiceDep
from app.modules.dict.api.deps import DictDataServiceDep
from app.modules.role.api.labels import RoleLabels, load_role_labels
from app.modules.role.repository import RoleRepository
from app.modules.role.service import RoleAdminService, RoleService
from app.modules.user.dependencies import UserServiceDep


def get_role_service(
    session: SessionDep, users: UserServiceDep, depts: DeptServiceDep
) -> RoleService:
    return RoleService(RoleRepository(session), users, depts)


RoleServiceDep = Annotated[RoleService, Depends(get_role_service)]


def get_role_admin_service(session: SessionDep, users: UserServiceDep) -> RoleAdminService:
    # service 和仓储共用这一个会话对象，事务边界因此落在用例上
    return RoleAdminService(session, RoleRepository(session), users)


RoleAdminServiceDep = Annotated[RoleAdminService, Depends(get_role_admin_service)]


async def get_role_labels(dicts: DictDataServiceDep) -> RoleLabels:
    return await load_role_labels(dicts)


RoleLabelsDep = Annotated[RoleLabels, Depends(get_role_labels)]
