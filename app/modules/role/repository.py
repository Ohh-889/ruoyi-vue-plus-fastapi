"""角色表和角色-菜单关联表的持久化。

软删除条件没有全局过滤器，每条查询都要自己带上，所以语句只收敛在这个文件里。

`sys_role_menu` 自己不带租户列，条件全靠 join 上来的 `sys_role`：菜单是全平台共享的，
一条绑定属于哪个租户由角色决定。
"""

from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import delete, exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.infra.db.mixins import DelFlag
from app.modules.role.models import Role, RoleMenu
from app.shared.enums import Status


class RoleRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_by_id(self, role_id: int) -> Role | None:
        """按主键取整行，找不到或已软删除返回 None。"""
        stmt = select(Role).where(Role.id == role_id, Role.del_flag == DelFlag.EXISTS)
        return await self._session.scalar(stmt)

    async def find_menu_ids(self, role_ids: Collection[int]) -> list[int]:
        """这些角色一共授予了哪些菜单。停用和已删除的角色不算数。

        停用的角色要在这里就滤掉：它的绑定还留在表里，漏掉这个条件的话，一个被停用的角色
        仍然能给人开出菜单和按钮权限。
        """
        if not role_ids:
            return []

        stmt = (
            select(RoleMenu.menu_id)
            .join(Role, Role.id == RoleMenu.role_id)
            .where(
                RoleMenu.role_id.in_(role_ids),
                Role.status == Status.NORMAL,
                Role.del_flag == DelFlag.EXISTS,
            )
            .distinct()
        )
        return list((await self._session.scalars(stmt)).all())

    async def exists_menu_binding(self, menu_id: int) -> bool:
        """有没有角色绑着这个菜单。删菜单之前问一次。

        不限租户：菜单是全平台共享的，别家租户的角色还用着它，一样不能删。
        """
        stmt = select(exists().where(RoleMenu.menu_id == menu_id))
        return bool(await self._session.scalar(stmt))

    async def delete_menu_bindings(self, menu_ids: Collection[int]) -> None:
        """解除这些菜单的全部角色绑定。不提交，事务由调用方那个用例划。"""
        if not menu_ids:
            return
        await self._session.execute(delete(RoleMenu).where(RoleMenu.menu_id.in_(menu_ids)))
