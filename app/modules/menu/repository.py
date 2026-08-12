"""菜单表的持久化。

`sys_menu` 没有软删除也没有租户列：菜单是全平台共享的资源，删了就是删了，谁能看到哪些菜单
由角色和租户套餐决定。所以这里的语句一个隐含条件都没有，看到什么就是什么。

排序统一是 parent_id、order_num，和 RuoYi 一致：组树的代码不依赖顺序，但前端拿到的同级
菜单要按配置的顺序排。
"""

from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import delete, exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.menu.constants import MenuType
from app.modules.menu.listing import MenuCriteria
from app.modules.menu.models import Menu
from app.shared.enums import Status


class MenuRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_by_id(self, menu_id: int) -> Menu | None:
        """按主键取整行，找不到返回 None。"""
        return await self._session.get(Menu, menu_id)

    async def find_all(
        self, criteria: MenuCriteria, *, menu_ids: Collection[int] | None = None
    ) -> list[Menu]:
        """按管理端条件查菜单，平铺返回。

        菜单名是模糊匹配，空串当成没填（和 RuoYi 的 `isNotBlank` 一致）；其余几项是等值
        匹配，空串是合法取值，所以判的是 None。

        `menu_ids` 为 None 表示不限制，那是超管；给了空集合就是一条都没有。和
        `find_routable` 同一套约定。
        """
        if menu_ids is not None and not menu_ids:
            return []

        stmt = select(Menu)
        if menu_ids is not None:
            stmt = stmt.where(Menu.id.in_(menu_ids))
        if criteria.menu_name:
            stmt = stmt.where(Menu.menu_name.contains(criteria.menu_name, autoescape=True))
        if criteria.visible is not None:
            stmt = stmt.where(Menu.visible == criteria.visible)
        if criteria.status is not None:
            stmt = stmt.where(Menu.status == criteria.status)
        if criteria.menu_type is not None:
            stmt = stmt.where(Menu.menu_type == criteria.menu_type)
        if criteria.parent_id is not None:
            stmt = stmt.where(Menu.parent_id == criteria.parent_id)

        stmt = stmt.order_by(Menu.parent_id, Menu.order_num, Menu.id)
        return list((await self._session.scalars(stmt)).all())

    async def find_routable(self, *, menu_ids: Collection[int] | None = None) -> list[Menu]:
        """能进前端路由表的菜单：目录和菜单，且没被停用。

        按钮（F）不进路由，它只是个权限标识；停用的菜单连路由都不注册，登录后直接访问那个
        地址会落到 404，而不是打开一个"没权限"的空页面。

        `menu_ids` 为 None 表示不限制，那是超管；给了空集合就是一条都没有。
        """
        if menu_ids is not None and not menu_ids:
            return []

        stmt = select(Menu).where(
            Menu.menu_type.in_((MenuType.DIRECTORY, MenuType.MENU)),
            Menu.status == Status.NORMAL,
        )
        if menu_ids is not None:
            stmt = stmt.where(Menu.id.in_(menu_ids))

        stmt = stmt.order_by(Menu.parent_id, Menu.order_num, Menu.id)
        return list((await self._session.scalars(stmt)).all())

    async def find_perms(self, menu_ids: Collection[int]) -> list[str]:
        """这些菜单上挂的权限标识，去重后返回。

        目录和部分菜单没有权限标识，那一列是 NULL 或空串，两种都要滤掉：前端把这个集合当成
        "有哪些权限"来判断，混进一个空串等于凭空多出一条谁都匹配不上的权限。
        """
        if not menu_ids:
            return []

        stmt = (
            select(Menu.perms)
            .where(
                Menu.id.in_(menu_ids),
                Menu.status == Status.NORMAL,
                Menu.perms.is_not(None),
                Menu.perms != "",
            )
            .distinct()
            .order_by(Menu.perms)
        )
        # WHERE 里已经滤掉 NULL 和空串，这里的 if 只是把类型收成 list[str]
        return [perms for perms in (await self._session.scalars(stmt)).all() if perms]

    async def find_checked_ids(self, menu_ids: Collection[int], *, leaf_only: bool) -> list[int]:
        """把授权到的菜单 id 收成前端树上该勾中的那些。

        顺带滤掉已经不存在的菜单：授权数据里可能留着早就被删掉的 id，原样回给前端会让树
        勾不上任何东西，也看不出是哪一条的问题。

        `leaf_only` 对应角色和套餐上的"菜单树选择项关联显示"。开着的时候只回末级节点，父节点
        由前端按子节点自己算出来；父节点也回过去的话，前端会把它下面没授权的兄弟节点一起
        勾上。
        """
        if not menu_ids:
            return []

        stmt = select(Menu.id).where(Menu.id.in_(menu_ids))
        if leaf_only:
            parents = select(Menu.parent_id).where(Menu.id.in_(menu_ids))
            stmt = stmt.where(Menu.id.not_in(parents))

        stmt = stmt.order_by(Menu.parent_id, Menu.order_num, Menu.id)
        return list((await self._session.scalars(stmt)).all())

    async def exists_name(self, *, parent_id: int, menu_name: str, exclude_id: int | None) -> bool:
        """同一个父菜单下有没有重名的。改自己的时候要把自己排除掉。"""
        conditions = [Menu.parent_id == parent_id, Menu.menu_name == menu_name]
        if exclude_id is not None:
            conditions.append(Menu.id != exclude_id)
        return bool(await self._session.scalar(select(exists().where(*conditions))))

    async def find_route_candidates(self, *, path: str, route_name: str) -> list[Menu]:
        """可能和这条路由撞车的菜单：目录和菜单里，path 等于它的 path 或路由名的那些。

        取整行不取 id：判定要用到对方的 parent_id、menu_type 和算出来的路由名，规则本身在
        service 里。
        """
        stmt = select(Menu).where(
            Menu.menu_type.in_((MenuType.DIRECTORY, MenuType.MENU)),
            Menu.path.in_({path, route_name}),
        )
        return list((await self._session.scalars(stmt)).all())

    async def find_blocked_parent(self, menu_ids: Collection[int]) -> int | None:
        """这些菜单里哪一条下面还挂着子菜单，都没有就是 None。

        跟着一起删的那些不算子菜单：批量删一整支时，父子都在名单里，那不是孤儿。
        """
        if not menu_ids:
            return None
        stmt = (
            select(Menu.parent_id)
            .where(Menu.parent_id.in_(menu_ids), Menu.id.not_in(menu_ids))
            .limit(1)
        )
        return await self._session.scalar(stmt)

    async def add(self, menu: Menu) -> None:
        """写进当前事务，不提交。flush 是为了把自增 id 取回来返回给调用方。"""
        self._session.add(menu)
        await self._session.flush()

    async def delete_by_ids(self, menu_ids: Collection[int]) -> None:
        """物理删除，不提交。菜单没有软删除列，和 RuoYi 一致。"""
        if not menu_ids:
            return
        await self._session.execute(delete(Menu).where(Menu.id.in_(menu_ids)))
