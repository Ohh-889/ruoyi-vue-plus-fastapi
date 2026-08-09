"""装配：把 PermissionService 需要的三个用例入口接上。全模块唯一一处。

放在模块根而不是 `api/deps.py`：本模块一个 HTTP 接口都没有，只被 auth 在签发令牌时调用。

**这个文件不许 import auth。** auth 要用它算权限，反过来 import 会成环。校验那一侧
（`require_perm` / `require_role`）因此不在这里，在 `auth/dependencies.py` —— 那里本来就是
auth 给外部模块的入口，`CurrentUserDep` 和被它替掉的 `SuperAdminDep` 都在那儿。

这条约束现在由 CI 卡住，不再只是这行注释。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.modules.menu.dependencies import MenuServiceDep
from app.modules.permission.service import PermissionService
from app.modules.role.dependencies import RoleServiceDep
from app.modules.user.dependencies import UserServiceDep


def get_permission_service(
    users: UserServiceDep, roles: RoleServiceDep, menus: MenuServiceDep
) -> PermissionService:
    return PermissionService(users, roles, menus)


PermissionServiceDep = Annotated[PermissionService, Depends(get_permission_service)]
