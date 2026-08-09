"""装配：本模块路由要的身份依赖。

菜单要知道"这次是谁在问"才能算出他的路由表，那两个身份依赖在这里包一层，端点只声明
`MenuCallerDep`，不自己去解令牌。

`MenuService` 的装配不在这里，在模块根的 `dependencies.py`，理由写在那个文件上。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends

from app.modules.auth.dependencies import CurrentUserDep
from app.modules.user.dependencies import UserServiceDep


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
