"""算一个账号手里有哪些授权。

数据来自三个模块的用例入口：账号是不是超管（user）、角色标识（role）、权限标识（menu，
标识那一列长在 sys_menu 上）。本模块只做汇总，不自己查表。

调用方只有一处：签发令牌的时候。算完的结果写进会话，请求路径上不再查库。
"""

from __future__ import annotations

from dataclasses import dataclass

from app.modules.menu.service import MenuService
from app.modules.role.service import RoleDataScope, RoleService
from app.modules.user.service import UserService


@dataclass(frozen=True, slots=True)
class Authority:
    """一个账号在签发令牌那一刻拥有的授权。"""

    # 权限标识，形如 system:user:edit。超管拿到的是一条通配符。
    permissions: list[str]
    # 角色标识，形如 admin。判角色的接口用它。
    roles: list[str]
    # 每个角色配的数据范围。请求路径上按它算这个人看得见哪些数据，见
    # `modules/permission/data_scope.py`。
    data_scopes: list[RoleDataScope]


class PermissionService:
    """授权汇总。别的模块拿到的就是这个类。"""

    def __init__(self, users: UserService, roles: RoleService, menus: MenuService) -> None:
        self._users = users
        self._roles = roles
        self._menus = menus

    async def authority_of(self, user_id: int) -> Authority:
        """这个账号手里的全部授权。

        超管走 `unrestricted`：他不挂角色也该有全部权限，按角色算的话装完系统第一个人
        进去满屏按钮都是灰的。
        """
        is_super_admin = await self._users.is_super_admin(user_id)
        return Authority(
            permissions=await self._menus.perms_of(user_id, unrestricted=is_super_admin),
            roles=await self._roles.keys_of_user(user_id),
            data_scopes=await self._roles.data_scopes_of(user_id),
        )
