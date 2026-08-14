"""菜单树的闭合性：一批菜单 id 里，有没有谁的上级没跟着一起来。

给保存菜单授权的那几个用例用。授权落库之后，路由表是拿 `parent_id == 0` 的菜单当树根、
顺着 children 建出来的（见 `tree.py` 的 `build_forest`），父级不在授权集合里的节点整支
不出现。所以"授了十几个菜单但漏了它们的上级目录"的结果是**一个菜单都看不到**，而保存那一刻
没有任何异常，得等挂着这个角色的人登进去看见空白侧边栏才发现。

放在 menu 模块是因为只有它认识 `sys_menu` 的树形。调用方按自己声明的 Protocol 拿它。
"""

from __future__ import annotations

from collections.abc import Collection
from typing import Annotated

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import SessionDep
from app.modules.menu.constants import ROOT_MENU_ID, MenuType
from app.modules.menu.models import Menu


class MenuHierarchy:
    """菜单树的形状。只读，不改任何东西。"""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_missing_ancestors(self, menu_ids: Collection[int]) -> list[int]:
        """这批菜单的上级目录里，有哪些没跟着一起提交。全都在就返回空列表。

        **只管会进路由表的那些（目录和菜单），按钮不管。** 按钮只是个权限标识，
        `find_routable` 根本不查它，父级在不在都不影响任何一条路由。而"只要这个码、不要
        那个页面"是正当需求：角色管理页的分配菜单树卡的是 `system:menu:query`，那个码却长在
        菜单管理页下面，而菜单管理页只有超管进得去 —— 把按钮也一起卡的话，这种角色配不出来。

        逐级往上找齐，不是只看直接父级：授权里只有"操作日志"时，缺的是"日志管理"和
        "系统管理"两级，只报一级的话操作者补完再存一次还是不通过。

        一次把整张表读进来再算，不逐级查库：菜单表是几十到几百行的配置表，一条查询比 N 次
        往返便宜，也不用担心中途有人改树导致前后两次读到的不是同一棵。

        指向不存在的菜单的 id 直接忽略。那是脏数据，路由表本来就查不出它，在这里报出来会
        顶替掉真正的问题。
        """
        if not menu_ids:
            return []

        rows = (await self._session.execute(select(Menu.id, Menu.parent_id, Menu.menu_type))).all()
        parents = {menu_id: parent_id for menu_id, parent_id, _ in rows}
        routable = {menu_id for menu_id, _, menu_type in rows if menu_type != MenuType.BUTTON}

        granted = set(menu_ids)
        missing: set[int] = set()
        for menu_id in granted & routable:
            parent_id = parents.get(menu_id)
            while parent_id is not None and parent_id != ROOT_MENU_ID:
                if parent_id in granted:
                    break
                missing.add(parent_id)
                parent_id = parents.get(parent_id)
        return sorted(missing)


def get_menu_hierarchy(session: SessionDep) -> MenuHierarchy:
    return MenuHierarchy(session)


# 保存菜单授权的用例用它校验提交上来的 id 闭不闭合，见 `app/modules/role/ports.py`。
MenuHierarchyDep = Annotated[MenuHierarchy, Depends(get_menu_hierarchy)]
