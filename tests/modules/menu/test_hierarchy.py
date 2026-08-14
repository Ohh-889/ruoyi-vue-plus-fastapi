"""一批菜单 id 在树上闭不闭合。保存菜单授权的用例拿它兜住"漏了上级目录"那一类。"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.menu.constants import MenuType
from app.modules.menu.hierarchy import MenuHierarchy
from app.modules.menu.models import Menu


async def a_menu(
    session: AsyncSession, menu_id: int, *, parent_id: int = 0, menu_type: MenuType = MenuType.MENU
) -> None:
    session.add(
        Menu(
            id=menu_id,
            parent_id=parent_id,
            menu_name=f"菜单{menu_id}",
            menu_type=menu_type,
            path=f"m{menu_id}",
        )
    )
    await session.flush()


async def a_tree(session: AsyncSession) -> None:
    """系统管理 > 用户管理 / 日志管理 > 操作日志。三层够验证逐级往上找。"""
    await a_menu(session, 1, menu_type=MenuType.DIRECTORY)
    await a_menu(session, 100, parent_id=1)
    await a_menu(session, 108, parent_id=1, menu_type=MenuType.DIRECTORY)
    await a_menu(session, 500, parent_id=108)
    await a_menu(session, 1001, parent_id=100, menu_type=MenuType.BUTTON)


async def test_a_closed_set_has_nothing_missing(session: AsyncSession) -> None:
    await a_tree(session)

    assert await MenuHierarchy(session).find_missing_ancestors([1, 100, 1001]) == []


async def test_the_direct_parent_is_reported(session: AsyncSession) -> None:
    await a_tree(session)

    assert await MenuHierarchy(session).find_missing_ancestors([100]) == [1]


async def test_every_level_up_to_the_root_is_reported_at_once(session: AsyncSession) -> None:
    """只报一级的话，操作者补完再存一次还是不通过。"""
    await a_tree(session)

    assert await MenuHierarchy(session).find_missing_ancestors([500]) == [1, 108]


async def test_a_top_level_menu_is_always_reachable(session: AsyncSession) -> None:
    await a_tree(session)

    assert await MenuHierarchy(session).find_missing_ancestors([1]) == []


async def test_a_button_without_its_page_is_allowed(session: AsyncSession) -> None:
    """按钮不进路由表，父级在不在都不影响任何一条路由。

    而且"只要这个码、不要那个页面"是正当需求：角色管理页的分配菜单树卡 `system:menu:query`，
    那个码却长在只有超管进得去的菜单管理页下面。
    """
    await a_tree(session)

    assert await MenuHierarchy(session).find_missing_ancestors([1001]) == []


async def test_a_page_still_needs_its_directory_even_when_buttons_come_along(
    session: AsyncSession,
) -> None:
    await a_tree(session)

    assert await MenuHierarchy(session).find_missing_ancestors([100, 1001]) == [1]


async def test_ids_that_point_at_nothing_are_ignored(session: AsyncSession) -> None:
    """脏数据不该顶替真正的问题报出来：路由表本来就查不出这条 id。"""
    await a_tree(session)

    assert await MenuHierarchy(session).find_missing_ancestors([1, 100, 9999]) == []


async def test_an_empty_grant_is_fine(session: AsyncSession) -> None:
    """角色可以先建出来占个名字，菜单后面再配。"""
    await a_tree(session)

    assert await MenuHierarchy(session).find_missing_ancestors([]) == []
