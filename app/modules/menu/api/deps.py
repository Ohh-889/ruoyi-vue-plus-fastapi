"""装配：把 service 需要的东西接上。全模块唯一一处。

菜单要知道"这次是谁在问"才能算出他的路由表，那两个身份依赖也在这里包一层，端点只声明
`MenuCallerDep`，不自己去解令牌。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends

from app.api.deps import SessionDep
from app.modules.auth.api.deps import CurrentUserDep
from app.modules.menu.repository import MenuRepository
from app.modules.menu.service import MenuService
from app.modules.role.dependencies import RoleServiceDep
from app.modules.tenant.dependencies import TenantServiceDep
from app.modules.user.dependencies import UserServiceDep


def get_menu_service(
    session: SessionDep, roles: RoleServiceDep, tenants: TenantServiceDep
) -> MenuService:
    # service 和仓储共用这一个会话对象，事务边界因此落在用例上
    return MenuService(session, MenuRepository(session), roles, tenants)


MenuServiceDep = Annotated[MenuService, Depends(get_menu_service)]


@dataclass(frozen=True, slots=True)
class MenuCaller:
    """取路由表的人是谁。超管不挂角色也看得到全部菜单。"""

    user_id: int
    is_super_admin: bool


async def get_menu_caller(session: CurrentUserDep, users: UserServiceDep) -> MenuCaller:
    """当前登录者，外加是不是超管。

    自己组一个而不是用 auth 的 `SuperAdminFlagDep`：那个依赖走的是"可匿名"的那条路，和
    `CurrentUserDep` 一起声明会把令牌解两遍。
    """
    return MenuCaller(
        user_id=session.user_id,
        is_super_admin=await users.is_super_admin(session.user_id),
    )


MenuCallerDep = Annotated[MenuCaller, Depends(get_menu_caller)]
