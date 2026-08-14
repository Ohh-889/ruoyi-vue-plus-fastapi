"""装配：查询侧的 service。

放在模块根上而不是 `api/deps.py`：menu 模块要拿 `RoleServiceDep`，而跨模块 import 对方的
`api/` 是不允许的。

写侧的 `RoleAdminService` 在 `api/deps.py`：只有本模块的路由用得着，而且它要拿 menu 模块的
`MenuHierarchy` 校验菜单授权闭不闭合 —— 装配层的分层里 menu 排在 role 上面，在这里 import
它就成了反向依赖，CI 会拦。

接的是 user 和 dept 模块的用例入口，不是它们的仓储。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.api.deps import SessionDep
from app.modules.dept.dependencies import DeptServiceDep
from app.modules.role.repository import RoleRepository
from app.modules.role.service import RoleService
from app.modules.user.dependencies import UserServiceDep


def get_role_service(
    session: SessionDep, users: UserServiceDep, depts: DeptServiceDep
) -> RoleService:
    return RoleService(RoleRepository(session), users, depts)


RoleServiceDep = Annotated[RoleService, Depends(get_role_service)]
