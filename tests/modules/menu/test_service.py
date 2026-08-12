"""菜单的查询、增删改，以及它和角色、租户套餐之间那几步。"""

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.menu.constants import ALL_PERMISSIONS, FrameMode, MenuType, MenuVisibility
from app.modules.menu.exceptions import (
    ExternalMenuNeedsUrl,
    MenuAssignedToRole,
    MenuHasChildren,
    MenuNameDuplicated,
    MenuNotFound,
    MenuParentIsSelf,
    MenuRouteDuplicated,
)
from app.modules.menu.listing import MenuCriteria
from app.modules.menu.models import Menu
from app.modules.menu.service import MenuDraft, MenuService
from app.modules.role.exceptions import RoleNotFound
from app.modules.role.models import RoleMenu
from app.modules.tenant.exceptions import TenantPackageNotFound
from app.shared.enums import Status
from tests.modules.menu.conftest import a_menu, a_package, a_role, assign_role, store


def a_draft(**overrides: object) -> MenuDraft:
    fields: dict[str, object] = {
        "menu_name": "用户管理",
        "menu_type": MenuType.MENU,
        "order_num": 1,
        "parent_id": 0,
        "path": "user",
    }
    fields.update(overrides)
    return MenuDraft(**fields)  # type: ignore[arg-type]


async def test_the_list_filters_on_every_condition(
    service: MenuService, session: AsyncSession
) -> None:
    await store(
        session,
        a_menu(1, name="系统管理", menu_type=MenuType.DIRECTORY, path="system"),
        a_menu(100, parent_id=1, name="用户管理", path="user"),
        a_menu(101, parent_id=1, name="角色管理", path="role", status=Status.DISABLED),
    )

    menus = await service.list_menus(
        MenuCriteria(menu_name="管理", parent_id=1), user_id=1, unrestricted=True
    )

    assert [menu.id for menu in menus] == [100, 101]
    assert [
        menu.id
        for menu in await service.list_menus(
            MenuCriteria(status=Status.DISABLED), user_id=1, unrestricted=True
        )
    ] == [101]
    assert [
        menu.id
        for menu in await service.list_menus(
            MenuCriteria(menu_type=MenuType.DIRECTORY), user_id=1, unrestricted=True
        )
    ] == [1]


async def test_the_list_only_shows_the_menus_the_caller_is_granted(
    service: MenuService, session: AsyncSession
) -> None:
    """租户管理员也进得来这条，不裁的话他看得见全平台的菜单配置。"""
    await store(
        session,
        a_menu(1, name="系统管理", menu_type=MenuType.DIRECTORY, path="system"),
        a_menu(100, parent_id=1, name="用户管理", path="user"),
        a_menu(101, parent_id=1, name="角色管理", path="role"),
    )
    await a_role(session, 2, menu_ids=[1, 100])
    await assign_role(session, user_id=7, role_id=2)

    menus = await service.list_menus(MenuCriteria(), user_id=7, unrestricted=False)

    assert [menu.id for menu in menus] == [1, 100]


async def test_a_caller_without_any_grant_gets_an_empty_list(
    service: MenuService, session: AsyncSession
) -> None:
    """一条都没授权是空集合，不是"不限制"——两者在仓储那一层只差一个 `is not None`。"""
    await store(session, a_menu(1, menu_type=MenuType.DIRECTORY, path="system"))

    assert await service.list_menus(MenuCriteria(), user_id=7, unrestricted=False) == []


async def test_the_dropdown_tree_only_shows_the_menus_the_caller_is_granted(
    service: MenuService, session: AsyncSession
) -> None:
    await store(
        session,
        a_menu(1, name="系统管理", menu_type=MenuType.DIRECTORY, path="system"),
        a_menu(100, parent_id=1, name="用户管理", path="user"),
        a_menu(101, parent_id=1, name="角色管理", path="role"),
    )
    await a_role(session, 2, menu_ids=[1, 100])
    await assign_role(session, user_id=7, role_id=2)

    nodes = await service.tree_select(MenuCriteria(), user_id=7, unrestricted=False)

    assert [child.id for child in nodes[0].children] == [100]


async def test_an_unknown_menu_cannot_be_read(service: MenuService) -> None:
    with pytest.raises(MenuNotFound):
        await service.get(404)


async def test_a_super_admin_gets_every_routable_menu(
    service: MenuService, session: AsyncSession
) -> None:
    await store(
        session,
        a_menu(1, name="系统管理", menu_type=MenuType.DIRECTORY, path="system"),
        a_menu(100, parent_id=1, name="用户管理", path="user", component="system/user/index"),
        a_menu(1000, parent_id=100, name="用户新增", menu_type=MenuType.BUTTON),
        a_menu(2, name="停用的", menu_type=MenuType.DIRECTORY, path="off", status=Status.DISABLED),
    )

    routers = await service.routers_of(1, unrestricted=True)

    assert [router.name for router in routers] == ["System1"]
    assert [child.name for child in routers[0].children] == ["User100"]


async def test_a_normal_user_only_gets_the_menus_his_roles_grant(
    service: MenuService, session: AsyncSession
) -> None:
    await store(
        session,
        a_menu(1, name="系统管理", menu_type=MenuType.DIRECTORY, path="system"),
        a_menu(100, parent_id=1, name="用户管理", path="user", component="system/user/index"),
        a_menu(101, parent_id=1, name="角色管理", path="role", component="system/role/index"),
    )
    await a_role(session, 2, menu_ids=[1, 100])
    await assign_role(session, user_id=7, role_id=2)

    routers = await service.routers_of(7, unrestricted=False)

    assert [child.name for child in routers[0].children] == ["User100"]


async def test_a_disabled_role_grants_nothing(service: MenuService, session: AsyncSession) -> None:
    """停用角色的绑定还留在表里，漏掉状态条件的话它照样开出菜单。"""
    await store(session, a_menu(1, menu_type=MenuType.DIRECTORY, path="system"))
    await a_role(session, 2, menu_ids=[1], status=Status.DISABLED)
    await assign_role(session, user_id=7, role_id=2)

    assert await service.routers_of(7, unrestricted=False) == []


async def test_the_role_tree_only_checks_the_leaves_when_the_role_links_them(
    service: MenuService, session: AsyncSession
) -> None:
    """父节点也回过去的话，前端会把它下面没授权的兄弟节点一起勾上。"""
    await store(
        session,
        a_menu(1, menu_type=MenuType.DIRECTORY, path="system"),
        a_menu(100, parent_id=1, path="user"),
        a_menu(101, parent_id=1, path="role"),
    )
    await a_role(session, 2, menu_ids=[1, 100], check_strictly=True)

    selection = await service.role_menu_tree(2, user_id=1, unrestricted=True)

    assert selection.checked_keys == [100]
    assert [node.id for node in selection.menus] == [1]


async def test_the_role_tree_checks_everything_when_the_role_does_not_link_them(
    service: MenuService, session: AsyncSession
) -> None:
    await store(
        session,
        a_menu(1, menu_type=MenuType.DIRECTORY, path="system"),
        a_menu(100, parent_id=1, path="user"),
    )
    await a_role(session, 2, menu_ids=[1, 100], check_strictly=False)

    selection = await service.role_menu_tree(2, user_id=1, unrestricted=True)

    assert selection.checked_keys == [1, 100]


async def test_the_role_tree_keeps_the_checked_nodes_the_caller_cannot_see(
    service: MenuService, session: AsyncSession
) -> None:
    """勾中的节点不跟着树一起裁：那是这个角色现在的授权事实，少回一个会被下一次保存撤掉。"""
    await store(
        session,
        a_menu(1, menu_type=MenuType.DIRECTORY, path="system"),
        a_menu(100, parent_id=1, path="user"),
        a_menu(101, parent_id=1, path="role"),
    )
    await a_role(session, 2, menu_ids=[1, 100, 101])
    await a_role(session, 3, menu_ids=[1, 100])
    await assign_role(session, user_id=7, role_id=3)

    selection = await service.role_menu_tree(2, user_id=7, unrestricted=False)

    assert selection.checked_keys == [100, 101]
    assert [child.id for child in selection.menus[0].children] == [100]


async def test_the_package_tree_is_not_trimmed_to_the_caller(
    service: MenuService, session: AsyncSession
) -> None:
    """套餐圈的是"这家租户能用什么"，跟配置的人自己被授权了什么无关。"""
    await store(
        session,
        a_menu(1, menu_type=MenuType.DIRECTORY, path="system"),
        a_menu(100, parent_id=1, path="user"),
        a_menu(101, parent_id=1, path="role"),
    )

    selection = await service.package_menu_tree(0)

    assert [child.id for child in selection.menus[0].children] == [100, 101]


async def test_an_unknown_role_has_no_menu_tree(service: MenuService) -> None:
    with pytest.raises(RoleNotFound):
        await service.role_menu_tree(404, user_id=1, unrestricted=True)


async def test_the_package_tree_drops_the_tenant_management_branch(
    service: MenuService, session: AsyncSession
) -> None:
    await store(
        session,
        a_menu(1, name="系统管理", menu_type=MenuType.DIRECTORY, path="system"),
        a_menu(6, name="租户管理", menu_type=MenuType.DIRECTORY, path="tenant"),
        a_menu(121, parent_id=6, name="租户管理", path="tenant"),
    )
    await a_package(session, 3, menu_ids="1,121")

    selection = await service.package_menu_tree(3)

    assert [node.id for node in selection.menus] == [1]
    assert selection.checked_keys == [1, 121]


async def test_a_brand_new_package_has_nothing_checked(
    service: MenuService, session: AsyncSession
) -> None:
    await store(session, a_menu(1, menu_type=MenuType.DIRECTORY, path="system"))

    selection = await service.package_menu_tree(0)

    assert selection.checked_keys == []
    assert [node.id for node in selection.menus] == [1]


async def test_an_unknown_package_has_no_menu_tree(service: MenuService) -> None:
    with pytest.raises(TenantPackageNotFound):
        await service.package_menu_tree(404)


async def test_a_created_menu_is_stored(service: MenuService, session: AsyncSession) -> None:
    view = await service.create(a_draft(perms="system:user:list"))

    stored = await session.get(Menu, view.id)
    assert stored is not None
    assert stored.menu_name == "用户管理"
    assert stored.perms == "system:user:list"


async def test_a_created_menu_comes_back_with_the_timestamp_the_database_set(
    service: MenuService,
) -> None:
    """created_at 是库里的 CURRENT_TIMESTAMP，MySQL 不支持 RETURNING，用例得自己回读。

    不回读的话，读这一列会触发惰性加载，异步下抛 MissingGreenlet，而那时行已经提交了：
    客户端收到 500，菜单却建成功了，再点一次变成"菜单已存在"。
    """
    view = await service.create(a_draft())

    assert view.created_at is not None


async def test_two_menus_under_the_same_parent_cannot_share_a_name(
    service: MenuService, session: AsyncSession
) -> None:
    await store(session, a_menu(1, name="用户管理", path="user"))

    with pytest.raises(MenuNameDuplicated):
        await service.create(a_draft(path="account"))


async def test_the_same_name_is_free_under_another_parent(
    service: MenuService, session: AsyncSession
) -> None:
    await store(
        session,
        a_menu(1, name="系统管理", menu_type=MenuType.DIRECTORY, path="system"),
        a_menu(100, parent_id=1, name="用户管理", path="user"),
    )

    view = await service.create(a_draft(parent_id=2, path="account"))

    assert view.menu_name == "用户管理"


async def test_an_external_menu_needs_an_http_address(service: MenuService) -> None:
    with pytest.raises(ExternalMenuNeedsUrl):
        await service.create(a_draft(is_frame=FrameMode.EXTERNAL, path="user"))


async def test_two_menus_under_the_same_parent_cannot_share_a_path(
    service: MenuService, session: AsyncSession
) -> None:
    await store(session, a_menu(1, name="账号管理", path="user"))

    with pytest.raises(MenuRouteDuplicated):
        await service.create(a_draft())


async def test_the_same_route_name_is_rejected_across_the_whole_tree(
    service: MenuService, session: AsyncSession
) -> None:
    """两条 name 相同的路由，注册在后的会把先注册的顶掉，点进去打开的是另一个页面。"""
    await store(
        session,
        a_menu(1, name="系统管理", menu_type=MenuType.DIRECTORY, path="system"),
        a_menu(100, parent_id=1, name="账号管理", path="user"),
    )

    with pytest.raises(MenuRouteDuplicated):
        await service.create(a_draft(parent_id=2))


async def test_a_button_does_not_take_a_route(service: MenuService, session: AsyncSession) -> None:
    await store(session, a_menu(1, name="账号管理", path="user"))

    view = await service.create(a_draft(menu_type=MenuType.BUTTON, path="user"))

    assert view.menu_type == MenuType.BUTTON


async def test_an_updated_menu_keeps_its_id_and_takes_the_new_values(
    service: MenuService, session: AsyncSession
) -> None:
    await store(session, a_menu(1, name="用户管理", path="user"))

    view = await service.update(1, a_draft(menu_name="账号管理", visible=MenuVisibility.HIDDEN))

    assert view.id == 1
    stored = await session.get(Menu, 1)
    assert stored is not None
    assert stored.menu_name == "账号管理"
    assert stored.visible == MenuVisibility.HIDDEN


async def test_updating_a_menu_does_not_collide_with_itself(
    service: MenuService, session: AsyncSession
) -> None:
    await store(session, a_menu(1, name="用户管理", path="user"))

    assert (await service.update(1, a_draft(order_num=9))).order_num == 9


async def test_a_menu_cannot_be_its_own_parent(service: MenuService, session: AsyncSession) -> None:
    await store(session, a_menu(1, name="用户管理", path="user"))

    with pytest.raises(MenuParentIsSelf):
        await service.update(1, a_draft(parent_id=1))


async def test_an_unknown_menu_cannot_be_updated(service: MenuService) -> None:
    with pytest.raises(MenuNotFound):
        await service.update(404, a_draft())


async def test_a_rejected_update_leaves_the_row_untouched(
    service: MenuService, session: AsyncSession
) -> None:
    """校验语句会触发 autoflush，改动不能在校验之前就落库。"""
    await store(
        session,
        a_menu(1, name="用户管理", path="user"),
        a_menu(2, name="角色管理", path="role"),
    )

    with pytest.raises(MenuNameDuplicated):
        await service.update(2, a_draft(menu_name="用户管理", path="role"))

    session.expire_all()
    stored = await session.get(Menu, 2)
    assert stored is not None
    assert stored.menu_name == "角色管理"


async def test_a_menu_with_children_cannot_be_deleted(
    service: MenuService, session: AsyncSession
) -> None:
    await store(
        session,
        a_menu(1, menu_type=MenuType.DIRECTORY, path="system"),
        a_menu(100, parent_id=1, path="user"),
    )

    with pytest.raises(MenuHasChildren):
        await service.delete(1)


async def test_a_menu_a_role_still_uses_cannot_be_deleted(
    service: MenuService, session: AsyncSession
) -> None:
    await store(session, a_menu(1, path="user"))
    await a_role(session, 2, menu_ids=[1])

    with pytest.raises(MenuAssignedToRole):
        await service.delete(1)


async def test_a_free_menu_is_deleted(service: MenuService, session: AsyncSession) -> None:
    await store(session, a_menu(1, path="user"))

    await service.delete(1)

    assert await session.get(Menu, 1) is None


async def test_deleting_a_batch_also_unbinds_it_from_every_role(
    service: MenuService, session: AsyncSession
) -> None:
    """菜单没了而绑定还在的话，下次建出同 id 的菜单会凭空带上一批授权。"""
    await store(
        session,
        a_menu(1, menu_type=MenuType.DIRECTORY, path="system"),
        a_menu(100, parent_id=1, path="user"),
    )
    await a_role(session, 2, menu_ids=[1, 100])

    await service.delete_cascade([1, 100])

    assert (await session.scalars(select(Menu.id))).all() == []
    assert (await session.scalars(select(RoleMenu.menu_id))).all() == []


async def test_a_batch_that_leaves_orphans_behind_is_rejected(
    service: MenuService, session: AsyncSession
) -> None:
    await store(
        session,
        a_menu(1, menu_type=MenuType.DIRECTORY, path="system"),
        a_menu(100, parent_id=1, path="user"),
    )

    with pytest.raises(MenuHasChildren):
        await service.delete_cascade([1])


async def test_the_permissions_of_a_user_come_from_his_granted_menus(
    service: MenuService, session: AsyncSession
) -> None:
    await store(
        session,
        a_menu(100, perms="system:user:list"),
        a_menu(101, perms="system:role:list"),
    )
    await a_role(session, 2, menu_ids=[100])
    await assign_role(session, user_id=7, role_id=2)

    assert await service.perms_of(7, unrestricted=False) == ["system:user:list"]


async def test_the_super_admin_gets_the_wildcard_permission(service: MenuService) -> None:
    """按角色算的话，装完系统第一个人进去满屏按钮都是灰的。"""
    assert await service.perms_of(1, unrestricted=True) == [ALL_PERMISSIONS]


async def test_menus_without_a_permission_string_contribute_nothing(
    service: MenuService, session: AsyncSession
) -> None:
    """目录那一列是 NULL，混进结果里等于凭空多出一条谁都匹配不上的权限。"""
    await store(
        session,
        a_menu(1, menu_type=MenuType.DIRECTORY, path="system", perms=None),
        a_menu(100, parent_id=1, perms=""),
    )
    await a_role(session, 2, menu_ids=[1, 100])
    await assign_role(session, user_id=7, role_id=2)

    assert await service.perms_of(7, unrestricted=False) == []


async def test_a_disabled_menu_grants_no_permission(
    service: MenuService, session: AsyncSession
) -> None:
    await store(session, a_menu(100, perms="system:user:list", status=Status.DISABLED))
    await a_role(session, 2, menu_ids=[100])
    await assign_role(session, user_id=7, role_id=2)

    assert await service.perms_of(7, unrestricted=False) == []


async def test_a_user_without_roles_has_no_permissions(service: MenuService) -> None:
    assert await service.perms_of(7, unrestricted=False) == []
