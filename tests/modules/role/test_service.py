"""角色查询：给菜单模块的那几样，加上角色列表、下拉框和数据权限回显。"""

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import PageWindow, SortDirection, SortItem
from app.modules.role.constants import SUPER_ADMIN_ROLE_ID
from app.modules.role.exceptions import RoleNotFound, SuperAdminRoleNotAssignable
from app.modules.role.listing import RoleCriteria
from app.modules.role.models import RoleMenu
from app.modules.role.service import RoleService
from app.modules.user.constants import SUPER_ADMIN_ID
from app.shared.enums import Status
from tests.modules.role.conftest import a_dept, a_role, assign_roles

PAGE = PageWindow(current=1, size=10)


async def test_a_users_menus_come_from_all_of_his_roles(
    service: RoleService, session: AsyncSession
) -> None:
    await a_role(session, 1, menu_ids=[100, 101])
    await a_role(session, 2, menu_ids=[101, 102])
    await assign_roles(session, 7, [1, 2])

    assert sorted(await service.menu_ids_of_user(7)) == [100, 101, 102]


async def test_a_user_without_roles_has_no_menus(service: RoleService) -> None:
    assert await service.menu_ids_of_user(7) == []


async def test_a_deleted_role_grants_nothing(service: RoleService, session: AsyncSession) -> None:
    await a_role(session, 1, menu_ids=[100], deleted=True)
    await assign_roles(session, 7, [1])

    assert await service.menu_ids_of_user(7) == []


async def test_a_roles_selection_carries_its_check_strictly_flag(
    service: RoleService, session: AsyncSession
) -> None:
    await a_role(session, 1, menu_ids=[100, 101], check_strictly=False)

    selection = await service.menu_selection(1)

    assert sorted(selection.menu_ids) == [100, 101]
    assert selection.check_strictly is False


async def test_an_unknown_role_has_no_selection(service: RoleService) -> None:
    with pytest.raises(RoleNotFound):
        await service.menu_selection(404)


async def test_a_bound_menu_is_reported_as_in_use(
    service: RoleService, session: AsyncSession
) -> None:
    await a_role(session, 1, menu_ids=[100])

    assert await service.menu_in_use(100) is True
    assert await service.menu_in_use(101) is False


async def test_unbinding_leaves_the_other_menus_alone(
    service: RoleService, session: AsyncSession
) -> None:
    await a_role(session, 1, menu_ids=[100, 101])

    await service.unbind_menus([100])
    await session.commit()

    assert (await session.scalars(select(RoleMenu.menu_id))).all() == [101]


async def test_the_list_filters_by_name_and_key_loosely(
    service: RoleService, session: AsyncSession
) -> None:
    await a_role(session, 1, name="管理员", key="admin-ops")
    await a_role(session, 2, name="访客", key="guest")

    result = await service.list_roles(RoleCriteria(role_name="管理"), PAGE)

    assert [view.role_key for view in result.records] == ["admin-ops"]
    assert result.total == 1


async def test_the_list_leaves_out_deleted_roles(
    service: RoleService, session: AsyncSession
) -> None:
    await a_role(session, 1)
    await a_role(session, 2, deleted=True)

    result = await service.list_roles(RoleCriteria(), PAGE)

    assert [view.id for view in result.records] == [1]


async def test_the_list_sorts_by_display_order_by_default(
    service: RoleService, session: AsyncSession
) -> None:
    await a_role(session, 3)
    await a_role(session, 1)

    result = await service.list_roles(RoleCriteria(), PAGE)

    # role_sort 跟着 id 给的，所以顺序是 1、3 而不是插入顺序
    assert [view.id for view in result.records] == [1, 3]


async def test_the_list_takes_an_explicit_sort(service: RoleService, session: AsyncSession) -> None:
    await a_role(session, 1)
    await a_role(session, 3)

    result = await service.list_roles(
        RoleCriteria(sort=(SortItem(field="roleSort", direction=SortDirection.DESC),)), PAGE
    )

    assert [view.id for view in result.records] == [3, 1]


async def test_the_dropdown_leaves_out_disabled_roles(
    service: RoleService, session: AsyncSession
) -> None:
    await a_role(session, 1)
    await a_role(session, 2, status=Status.DISABLED)

    assert [view.id for view in await service.options(None)] == [1]


async def test_the_dropdown_narrows_to_the_given_ids(
    service: RoleService, session: AsyncSession
) -> None:
    await a_role(session, 1)
    await a_role(session, 2)

    assert [view.id for view in await service.options([2])] == [2]


async def test_a_role_carries_the_super_admin_flag(
    service: RoleService, session: AsyncSession
) -> None:
    await a_role(session, 1)
    await a_role(session, 2)

    assert (await service.get(1)).is_super_admin is True
    assert (await service.get(2)).is_super_admin is False


async def test_an_unknown_role_is_not_found(service: RoleService) -> None:
    with pytest.raises(RoleNotFound):
        await service.get(404)


async def test_the_department_tree_checks_only_the_leaves_when_strictly_linked(
    service: RoleService, session: AsyncSession
) -> None:
    await a_dept(session, 100, name="研发部")
    await a_dept(session, 101, parent_id=100, ancestors="0,100", name="后端组")
    await a_role(session, 2, dept_ids=[100, 101])

    tree = await service.dept_tree(2)

    # 100 是 101 的父节点，关联显示开着时它由前端自己算出来
    assert tree.checked_keys == [101]
    assert [node.id for node in tree.depts] == [100]
    assert [node.id for node in tree.depts[0].children] == [101]


async def test_the_department_tree_checks_the_parents_too_when_not_linked(
    service: RoleService, session: AsyncSession
) -> None:
    await a_dept(session, 100, name="研发部")
    await a_dept(session, 101, parent_id=100, ancestors="0,100", name="后端组")
    await a_role(session, 2, dept_ids=[100, 101], dept_check_strictly=False)

    tree = await service.dept_tree(2)

    assert tree.checked_keys == [100, 101]


async def test_the_department_tree_drops_departments_that_are_gone(
    service: RoleService, session: AsyncSession
) -> None:
    await a_dept(session, 100, name="研发部")
    await a_role(session, 2, dept_ids=[100, 999])

    tree = await service.dept_tree(2)

    assert tree.checked_keys == [100]


async def test_an_unknown_role_has_no_department_tree(service: RoleService) -> None:
    with pytest.raises(RoleNotFound):
        await service.dept_tree(404)


async def test_the_assignable_roles_hide_the_super_admin_role_from_ordinary_users(
    service: RoleService, session: AsyncSession
) -> None:
    """留在候选里的话，一次保存就能把它挂到普通账号上。"""
    await a_role(session, SUPER_ADMIN_ROLE_ID, name="超级管理员", key="superadmin")
    await a_role(session, 2, name="运维")
    await assign_roles(session, 7, [])

    assignable = await service.assignable_to(7, only_enabled=True)

    assert [item.role.id for item in assignable] == [2]


async def test_the_super_admin_still_sees_his_own_role(
    service: RoleService, session: AsyncSession
) -> None:
    await a_role(session, SUPER_ADMIN_ROLE_ID, name="超级管理员", key="superadmin")
    await a_role(session, 2, name="运维")
    await assign_roles(session, SUPER_ADMIN_ID, [SUPER_ADMIN_ROLE_ID])

    assignable = await service.assignable_to(SUPER_ADMIN_ID, only_enabled=True)

    assert [item.role.id for item in assignable] == [SUPER_ADMIN_ROLE_ID, 2]


async def test_the_assignable_roles_mark_the_ones_he_already_has(
    service: RoleService, session: AsyncSession
) -> None:
    await a_role(session, 2, name="运维")
    await a_role(session, 3, name="财务")
    await assign_roles(session, 7, [3])

    assignable = await service.assignable_to(7, only_enabled=True)

    assert [(item.role.id, item.assigned) for item in assignable] == [(2, False), (3, True)]


async def test_a_blank_form_marks_nothing_as_assigned(
    service: RoleService, session: AsyncSession
) -> None:
    await a_role(session, 2, name="运维")

    assignable = await service.assignable_to(None, only_enabled=True)

    assert [(item.role.id, item.assigned) for item in assignable] == [(2, False)]


async def test_the_authorization_view_keeps_disabled_roles(
    service: RoleService, session: AsyncSession
) -> None:
    """某个人身上挂着的停用角色在界面上凭空消失的话，保存一次就被摘掉了。"""
    await a_role(session, 2, name="运维", status=Status.DISABLED)
    await assign_roles(session, 7, [2])

    assert [item.role.id for item in await service.assignable_to(7, only_enabled=False)] == [2]
    assert await service.assignable_to(7, only_enabled=True) == []


async def test_a_deleted_role_is_never_assignable(
    service: RoleService, session: AsyncSession
) -> None:
    await a_role(session, 2, name="运维", deleted=True)

    assert await service.assignable_to(None, only_enabled=False) == []


async def test_assigning_the_super_admin_role_to_an_ordinary_user_is_refused(
    service: RoleService, session: AsyncSession
) -> None:
    await a_role(session, SUPER_ADMIN_ROLE_ID, name="超级管理员", key="superadmin")
    await assign_roles(session, 7, [])

    with pytest.raises(SuperAdminRoleNotAssignable):
        await service.ensure_assignable_to([SUPER_ADMIN_ROLE_ID], user_id=7)


async def test_assigning_an_unknown_role_is_refused(
    service: RoleService, session: AsyncSession
) -> None:
    await a_role(session, 2, name="运维")

    with pytest.raises(RoleNotFound):
        await service.ensure_assignable_to([2, 404], user_id=7)


async def test_assigning_nothing_is_allowed(service: RoleService) -> None:
    """清空穿梭框后提交就是这个样子，不该因为"一个角色都没查到"而报错。"""
    await service.ensure_assignable_to([], user_id=7)


async def test_the_role_keys_of_a_user_skip_his_disabled_roles(
    service: RoleService, session: AsyncSession
) -> None:
    """绑定行还留在表里，漏掉状态条件的话，停用的角色照样能让人通过 hasRole。"""
    await a_role(session, 2, key="ops")
    await a_role(session, 3, key="finance", status=Status.DISABLED)
    await assign_roles(session, 7, [2, 3])

    assert await service.keys_of_user(7) == ["ops"]


# --- 导出分页 -----------------------------------------------------------------


async def test_export_hands_over_every_page(service: RoleService, session: AsyncSession) -> None:
    for role_id in range(2, 7):
        await a_role(session, role_id)

    pages = [page async for page in service.iter_export_pages(RoleCriteria(), size=2)]

    assert [len(page) for page in pages] == [2, 2, 1]


async def test_export_stops_instead_of_asking_for_a_page_past_the_end(
    service: RoleService, session: AsyncSession
) -> None:
    for role_id in range(2, 6):
        await a_role(session, role_id)

    pages = [page async for page in service.iter_export_pages(RoleCriteria(), size=2)]

    assert [view.id for page in pages for view in page] == [2, 3, 4, 5]


async def test_exporting_an_empty_result_yields_nothing(service: RoleService) -> None:
    pages = [page async for page in service.iter_export_pages(RoleCriteria(), size=2)]

    assert pages == []


async def test_export_carries_the_filters_through(
    service: RoleService, session: AsyncSession
) -> None:
    await a_role(session, 2, name="运维")
    await a_role(session, 3, name="访客")

    pages = [
        page async for page in service.iter_export_pages(RoleCriteria(role_name="运维"), size=2)
    ]

    assert [view.role_name for page in pages for view in page] == ["运维"]
