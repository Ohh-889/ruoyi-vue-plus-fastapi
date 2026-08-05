"""角色模块的用例入口。外部模块只调这里的方法，不碰 models.py 和 repository.py。

这一层回答的都是"谁被授予了什么"：用户有哪些角色由 user 模块管，菜单长什么样由 menu
模块管，两者之间的绑定关系在这里。
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass

from app.modules.role.exceptions import RoleNotFound
from app.modules.role.repository import RoleRepository
from app.modules.user.service import UserService


@dataclass(frozen=True, slots=True)
class RoleMenuSelection:
    """一个角色被授予的菜单，以及前端菜单树该怎么勾。"""

    menu_ids: list[int]
    # 勾选父节点时是否连带子节点。为真时前端只认末级节点，父节点由它自己按子节点算出来。
    check_strictly: bool


class RoleService:
    def __init__(self, repository: RoleRepository, users: UserService) -> None:
        self._repository = repository
        self._users = users

    async def menu_ids_of_user(self, user_id: int) -> list[int]:
        """这个人通过角色拿到了哪些菜单。没有角色、角色全被停用都给空列表。

        分两步查（先角色后菜单）而不是一条子查询：`sys_user_role` 属于 user 上下文，这一层
        不直接查它。两次都是走索引的小查询。
        """
        role_ids = await self._users.role_ids_of(user_id)
        return await self._repository.find_menu_ids(role_ids)

    async def menu_selection(self, role_id: int) -> RoleMenuSelection:
        """角色被授予的菜单，给菜单树回显用。角色不存在时抛 `RoleNotFound`。"""
        role = await self._repository.find_by_id(role_id)
        if role is None:
            raise RoleNotFound(role_id)

        return RoleMenuSelection(
            menu_ids=await self._repository.find_menu_ids([role_id]),
            check_strictly=role.menu_check_strictly,
        )

    async def menu_in_use(self, menu_id: int) -> bool:
        """有没有角色还绑着这个菜单。删菜单之前问一次。"""
        return await self._repository.exists_menu_binding(menu_id)

    async def unbind_menus(self, menu_ids: Collection[int]) -> None:
        """菜单被删掉时解除它们的角色绑定。

        **不提交**：调用它的是别的模块的删除用例，两次写要落在同一个事务里，否则菜单没了
        而绑定还在，下次建出同 id 的菜单会凭空带上一批授权。共用的是同一个会话，由那个用例
        提交。
        """
        await self._repository.delete_menu_bindings(menu_ids)
