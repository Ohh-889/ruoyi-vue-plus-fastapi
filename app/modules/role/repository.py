"""角色表和它两张关联表的持久化。

软删除条件没有全局过滤器，每条查询都要自己带上，所以语句只收敛在这个文件里。

`sys_role_menu` 和 `sys_role_dept` 自己不带租户列，条件全靠 join 上来的 `sys_role`：菜单是
全平台共享的，一条绑定属于哪个租户由角色决定。

列表默认按 role_sort 升序，和 RuoYi 一致。role_sort 允许重复，所以再按主键兜一层，否则同一个
排序值的几条记录翻页时会重复出现或者整条漏掉。
"""

from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import Select, delete, exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageResult, PageWindow, SortDirection, SortItem
from app.infra.db.mixins import DelFlag
from app.infra.db.pagination import paginate_scalars
from app.modules.role.listing import RoleCriteria
from app.modules.role.models import Role, RoleDept, RoleMenu
from app.shared.enums import Status

_SORT_COLUMNS = {
    "roleId": Role.id,
    "roleName": Role.role_name,
    "roleKey": Role.role_key,
    "roleSort": Role.role_sort,
    "dataScope": Role.data_scope,
    "status": Role.status,
    "createTime": Role.created_at,
}


def _filtered(criteria: RoleCriteria) -> Select[tuple[Role]]:
    """把筛选条件拼成 where。

    名称和标识是模糊匹配，空串当成没填（和 RuoYi 的 `isNotBlank` 一致）；id 和状态是等值匹配。
    """
    stmt = select(Role).where(Role.del_flag == DelFlag.EXISTS)
    if criteria.role_id is not None:
        stmt = stmt.where(Role.id == criteria.role_id)
    if criteria.role_name:
        stmt = stmt.where(Role.role_name.contains(criteria.role_name, autoescape=True))
    if criteria.role_key:
        stmt = stmt.where(Role.role_key.contains(criteria.role_key, autoescape=True))
    if criteria.status is not None:
        stmt = stmt.where(Role.status == criteria.status)
    # RuoYi 只有开始、结束时间同时存在时才拼 between。
    if criteria.created_from is not None and criteria.created_to is not None:
        stmt = stmt.where(Role.created_at.between(criteria.created_from, criteria.created_to))
    return stmt


def _ordered(stmt: Select[tuple[Role]], sort: tuple[SortItem, ...]) -> Select[tuple[Role]]:
    """按前端要求排序，没要求就按显示顺序。字段名不在白名单里的在接口层已经被拦下了。"""
    if not sort:
        return stmt.order_by(Role.role_sort, Role.created_at, Role.id)

    for item in sort:
        column = _SORT_COLUMNS[item.field]
        stmt = stmt.order_by(column.asc() if item.direction is SortDirection.ASC else column.desc())
    if all(item.field != "roleId" for item in sort):
        stmt = stmt.order_by(Role.id)
    return stmt


class RoleRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_by_id(self, role_id: int) -> Role | None:
        """按主键取整行，找不到或已软删除返回 None。"""
        stmt = select(Role).where(Role.id == role_id, Role.del_flag == DelFlag.EXISTS)
        return await self._session.scalar(stmt)

    async def find_by_ids(self, role_ids: Collection[int]) -> list[Role]:
        """按一串 id 取整行。停用的也取，删除用例要靠它算出哪些 id 根本不存在。"""
        if not role_ids:
            return []
        stmt = (
            select(Role)
            .where(Role.id.in_(role_ids), Role.del_flag == DelFlag.EXISTS)
            .order_by(Role.role_sort, Role.id)
        )
        return list((await self._session.scalars(stmt)).all())

    async def find_selectable(self, role_ids: Collection[int] | None) -> list[Role]:
        """下拉框要的角色：只回正常的，停用的不该再出现在可选项里。

        `role_ids` 给 None 表示不限定 id，和 RuoYi 的 `selectRoleByIds(null)` 一致。
        """
        stmt = select(Role).where(Role.del_flag == DelFlag.EXISTS, Role.status == Status.NORMAL)
        if role_ids is not None:
            stmt = stmt.where(Role.id.in_(role_ids))
        return list((await self._session.scalars(stmt.order_by(Role.role_sort, Role.id))).all())

    async def page(self, criteria: RoleCriteria, window: PageWindow) -> PageResult[Role]:
        """按条件分页查角色。"""
        stmt = _ordered(_filtered(criteria), criteria.sort)
        return await paginate_scalars(self._session, stmt, window)

    async def exists_name(self, *, role_name: str, exclude_id: int | None) -> bool:
        """租户内有没有重名的角色。改自己的时候要把自己排除掉。"""
        conditions = [Role.role_name == role_name, Role.del_flag == DelFlag.EXISTS]
        if exclude_id is not None:
            conditions.append(Role.id != exclude_id)
        return bool(await self._session.scalar(select(exists().where(*conditions))))

    async def exists_key(self, *, role_key: str, exclude_id: int | None) -> bool:
        """角色标识有没有被占。改自己的时候要把自己排除掉。"""
        conditions = [Role.role_key == role_key, Role.del_flag == DelFlag.EXISTS]
        if exclude_id is not None:
            conditions.append(Role.id != exclude_id)
        return bool(await self._session.scalar(select(exists().where(*conditions))))

    async def find_assignable(self, *, only_enabled: bool) -> list[Role]:
        """能挂到用户身上的角色。

        `only_enabled` 为真时停用的不给：那是建号表单的下拉框，停用的角色不该再被选中。
        授权回显那条路要连停用的一起回，否则某个人身上挂着的停用角色在界面上凭空消失，
        保存一次就被摘掉了。
        """
        stmt = select(Role).where(Role.del_flag == DelFlag.EXISTS)
        if only_enabled:
            stmt = stmt.where(Role.status == Status.NORMAL)
        return list((await self._session.scalars(stmt.order_by(Role.role_sort, Role.id))).all())

    async def find_existing_ids(self, role_ids: Collection[int]) -> set[int]:
        """这批 id 里哪些是还在的角色。给用户授权前用它挡掉不存在的 id。"""
        if not role_ids:
            return set()
        stmt = select(Role.id).where(Role.id.in_(role_ids), Role.del_flag == DelFlag.EXISTS)
        return set((await self._session.scalars(stmt)).all())

    async def find_keys(self, role_ids: Collection[int]) -> list[str]:
        """这些角色的权限字符串。停用和已删除的角色不算数。

        状态条件和 `find_menu_ids` 是同一条理由：绑定行还留在表里，漏掉它的话，一个被停用的
        角色仍然能让人通过 `hasRole` 这类判断。
        """
        if not role_ids:
            return []
        stmt = (
            select(Role.role_key)
            .where(
                Role.id.in_(role_ids),
                Role.status == Status.NORMAL,
                Role.del_flag == DelFlag.EXISTS,
            )
            .distinct()
        )
        return list((await self._session.scalars(stmt)).all())

    async def add(self, role: Role) -> None:
        """写进当前事务，不提交。flush 是为了把自增 id 取回来，菜单绑定要用它。"""
        self._session.add(role)
        await self._session.flush()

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

    async def find_dept_ids(self, role_id: int) -> list[int]:
        """这个角色的自定义数据权限勾了哪些部门。停用和已删除的角色不算数。

        和菜单同一条理由：绑定行还留在表里，漏掉状态条件的话，停用的角色照样放开数据范围。
        """
        stmt = (
            select(RoleDept.dept_id)
            .join(Role, Role.id == RoleDept.role_id)
            .where(
                RoleDept.role_id == role_id,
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

    async def replace_menu_bindings(self, role_id: int, menu_ids: Collection[int]) -> None:
        """把这个角色的菜单授权整体换成给定的这批，不提交。

        先删后插而不是算差集：授权提交的是一整棵树的勾选状态，差集算错会留下几条没人发现的
        多余权限。
        """
        await self._session.execute(delete(RoleMenu).where(RoleMenu.role_id == role_id))
        self._session.add_all(
            RoleMenu(role_id=role_id, menu_id=menu_id) for menu_id in sorted(set(menu_ids))
        )
        await self._session.flush()

    async def replace_dept_bindings(self, role_id: int, dept_ids: Collection[int]) -> None:
        """把这个角色的自定义数据权限部门整体换成给定的这批，不提交。"""
        await self._session.execute(delete(RoleDept).where(RoleDept.role_id == role_id))
        self._session.add_all(
            RoleDept(role_id=role_id, dept_id=dept_id) for dept_id in sorted(set(dept_ids))
        )
        await self._session.flush()

    async def delete_bindings_of(self, role_ids: Collection[int]) -> None:
        """删角色时一并清掉它的菜单和部门绑定，不提交。

        角色行是软删除，绑定行是物理删：留着绑定的话，下次建出同 id 的角色会凭空带上一批授权。
        """
        if not role_ids:
            return
        await self._session.execute(delete(RoleMenu).where(RoleMenu.role_id.in_(role_ids)))
        await self._session.execute(delete(RoleDept).where(RoleDept.role_id.in_(role_ids)))
