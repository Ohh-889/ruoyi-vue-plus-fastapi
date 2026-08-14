"""装配：写侧的 service，加本模块路由要的标签依赖。

查询侧的 `RoleServiceDep` 在模块根的 `dependencies.py`（menu 模块要拿它），这里从那边再导出，
路由和测试一处拿全，`dependency_overrides` 的 key 还是同一个函数对象。

`RoleAdminService` 装在这里而不是 `dependencies.py`，两个理由叠在一起：它只有本模块的路由
用得着；而它要拿 menu 模块的 `MenuHierarchy` 校验菜单授权闭不闭合，装配层的分层里 menu 排在
role 上面，写进 `dependencies.py` 就是反向依赖。api 层不在那条分层契约里，和 tenant 开通租户
时在 `api/deps.py` 接别的上下文是同一个位置。

标签留在 api 层：它依赖 `api/labels.py`，是展示关注点。放回 `dependencies.py` 会让每个
import 本模块装配的人都传递地依赖上本模块的 `api/`，CI 会拦。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.api.deps import RedisDep, SessionDep
from app.modules.dict.dependencies import DictDataServiceDep
from app.modules.menu.hierarchy import MenuHierarchyDep
from app.modules.role.api.labels import RoleLabels, load_role_labels
from app.modules.role.dependencies import RoleServiceDep, get_role_service
from app.modules.role.repository import RoleRepository
from app.modules.role.service import RoleAdminService
from app.modules.user.dependencies import UserServiceDep

__all__ = [
    "RoleAdminServiceDep",
    "RoleLabelsDep",
    "RoleServiceDep",
    "get_role_admin_service",
    "get_role_labels",
    "get_role_service",
]


def get_role_admin_service(
    session: SessionDep, users: UserServiceDep, menus: MenuHierarchyDep, redis: RedisDep
) -> RoleAdminService:
    # service 和仓储共用这一个会话对象，事务边界因此落在用例上
    # redis 只用来清角色自定义部门的缓存：改完数据权限不清，改动最长 30 天不生效
    return RoleAdminService(session, RoleRepository(session), users, menus, redis)


RoleAdminServiceDep = Annotated[RoleAdminService, Depends(get_role_admin_service)]


async def get_role_labels(dicts: DictDataServiceDep) -> RoleLabels:
    return await load_role_labels(dicts)


RoleLabelsDep = Annotated[RoleLabels, Depends(get_role_labels)]
