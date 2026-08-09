"""装配：把 MenuService 需要的东西接上。全模块唯一一处。

放在模块根上而不是 `api/deps.py`，和 role 模块同一条理由：别的模块要拿 `MenuServiceDep`，
而跨模块 import 对方的 `api/` 是不允许的。

这条边还挡着一个环，**合并这两个文件会立刻炸**。`api/deps.py` 里的 `MenuCallerDep` 要
`CurrentUserDep`，所以那个文件 import auth；auth 签发令牌时要经过 permission 算权限标识，
permission 又要本文件的 `MenuServiceDep`。两样留在同一个文件里就是
`menu.dependencies → auth.dependencies → permission.dependencies → menu.dependencies`。

拆开之后 `menu.api.deps` 只被本模块的路由 import，这条边到此为止，环不成立。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.api.deps import SessionDep
from app.modules.menu.repository import MenuRepository
from app.modules.menu.service import MenuService
from app.modules.role.dependencies import RoleServiceDep
from app.modules.tenant.dependencies import TenantServiceDep


def get_menu_service(
    session: SessionDep, roles: RoleServiceDep, tenants: TenantServiceDep
) -> MenuService:
    # service 和仓储共用这一个会话对象，事务边界因此落在用例上
    return MenuService(session, MenuRepository(session), roles, tenants)


MenuServiceDep = Annotated[MenuService, Depends(get_menu_service)]
