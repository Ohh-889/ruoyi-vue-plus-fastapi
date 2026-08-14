"""角色管理的增删改和用户授权：哪些规则拦得住，拦住之后库里剩下什么。"""

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.menu.constants import MenuType
from app.modules.role.constants import DataScope
from app.modules.role.exceptions import (
    BuiltinRoleKeyReserved,
    RoleAssignedToUser,
    RoleDisableRejected,
    RoleKeyDuplicated,
    RoleMenuAncestorsMissing,
    RoleNameDuplicated,
    RoleNotFound,
    SelfRoleChangeRejected,
    SuperAdminRoleProtected,
)
from app.modules.role.models import Role, RoleDept, RoleMenu
from app.modules.role.service import DataScopeDraft, RoleAdminService, RoleDraft
from app.modules.user.models import UserRole
from app.shared.enums import Status
from tests.modules.role.conftest import a_menu, a_role, assign_roles

OPERATOR_ID = 1


def a_draft(**overrides: object) -> RoleDraft:
    fields: dict[str, object] = {
        "role_name": "运维",
        "role_key": "ops",
        "role_sort": 3,
        "menu_ids": (100, 101),
    }
    fields.update(overrides)
    return RoleDraft(**fields)  # type: ignore[arg-type]


async def roles_in(session: AsyncSession) -> list[Role]:
    return list((await session.scalars(select(Role))).all())


async def menu_ids_of(session: AsyncSession, role_id: int) -> list[int]:
    stmt = select(RoleMenu.menu_id).where(RoleMenu.role_id == role_id).order_by(RoleMenu.menu_id)
    return list((await session.scalars(stmt)).all())


async def dept_ids_of(session: AsyncSession, role_id: int) -> list[int]:
    stmt = select(RoleDept.dept_id).where(RoleDept.role_id == role_id).order_by(RoleDept.dept_id)
    return list((await session.scalars(stmt)).all())


async def test_menu_grants_without_their_parent_directory_are_rejected(
    admin: RoleAdminService, session: AsyncSession
) -> None:
    """漏了上级目录的授权存进去之后，这个角色的路由表是空的，而保存那一刻什么都不报。"""
    await a_menu(session, 1, menu_type=MenuType.DIRECTORY)
    await a_menu(session, 100, parent_id=1)

    with pytest.raises(RoleMenuAncestorsMissing) as caught:
        await admin.create(a_draft(menu_ids=(100,)))

    assert caught.value.menu_ids == (1,)
    assert await roles_in(session) == []


async def test_the_whole_chain_of_parents_has_to_be_there(
    admin: RoleAdminService, session: AsyncSession
) -> None:
    """一级一级往上找齐，只报直接父级的话操作者补完再存一次还是不通过。"""
    await a_menu(session, 1, menu_type=MenuType.DIRECTORY)
    await a_menu(session, 108, parent_id=1, menu_type=MenuType.DIRECTORY)
    await a_menu(session, 500, parent_id=108)

    with pytest.raises(RoleMenuAncestorsMissing) as caught:
        await admin.create(a_draft(menu_ids=(500,)))

    assert caught.value.menu_ids == (1, 108)


async def test_menu_grants_that_carry_their_parents_pass(
    admin: RoleAdminService, session: AsyncSession
) -> None:
    await a_menu(session, 1, menu_type=MenuType.DIRECTORY)
    await a_menu(session, 100, parent_id=1)

    view = await admin.create(a_draft(menu_ids=(1, 100)))

    assert await menu_ids_of(session, view.id) == [1, 100]


async def test_updating_a_role_is_checked_the_same_way(
    admin: RoleAdminService, session: AsyncSession
) -> None:
    """修改走的是另一条分支，只在新增那边校验的话改一次就又能存进缺父级的授权。"""
    await a_menu(session, 1, menu_type=MenuType.DIRECTORY)
    await a_menu(session, 100, parent_id=1)
    await a_role(session, 5, key="ops", menu_ids=[1, 100])

    with pytest.raises(RoleMenuAncestorsMissing):
        await admin.update(5, a_draft(menu_ids=(100,)))

    assert await menu_ids_of(session, 5) == [1, 100]


async def test_a_created_role_stores_its_menu_grants(
    admin: RoleAdminService, session: AsyncSession
) -> None:
    view = await admin.create(a_draft())

    assert view.role_key == "ops"
    assert await menu_ids_of(session, view.id) == [100, 101]


async def test_a_created_role_comes_back_with_the_timestamp_the_database_set(
    admin: RoleAdminService,
) -> None:
    view = await admin.create(a_draft())

    assert view.created_at is not None


async def test_two_roles_cannot_share_a_name(
    admin: RoleAdminService, session: AsyncSession
) -> None:
    await a_role(session, 2, name="运维")

    with pytest.raises(RoleNameDuplicated):
        await admin.create(a_draft())


async def test_two_roles_cannot_share_a_key(admin: RoleAdminService, session: AsyncSession) -> None:
    await a_role(session, 2, key="ops")

    with pytest.raises(RoleKeyDuplicated):
        await admin.create(a_draft())


async def test_a_deleted_role_frees_its_name_again(
    admin: RoleAdminService, session: AsyncSession
) -> None:
    await a_role(session, 2, name="运维", key="ops", deleted=True)

    view = await admin.create(a_draft())

    assert view.id != 2


@pytest.mark.parametrize("role_key", ["superadmin", "admin"])
async def test_a_new_role_cannot_take_a_builtin_key(admin: RoleAdminService, role_key: str) -> None:
    with pytest.raises(BuiltinRoleKeyReserved):
        await admin.create(a_draft(role_key=role_key))


async def test_an_updated_role_replaces_its_menu_grants(
    admin: RoleAdminService, session: AsyncSession
) -> None:
    await a_role(session, 2, menu_ids=[100, 101])

    await admin.update(2, a_draft(menu_ids=(101, 102)))

    assert await menu_ids_of(session, 2) == [101, 102]


async def test_an_update_keeps_the_data_scope_it_already_had(
    admin: RoleAdminService, session: AsyncSession
) -> None:
    """保存角色不该把已经配好的数据权限重置回默认值。"""
    await a_role(session, 2, data_scope=DataScope.SELF, dept_check_strictly=False)

    view = await admin.update(2, a_draft())

    assert view.data_scope == DataScope.SELF
    assert view.dept_check_strictly is False


async def test_a_role_can_keep_its_own_name_while_being_edited(
    admin: RoleAdminService, session: AsyncSession
) -> None:
    await a_role(session, 2, name="运维", key="ops")

    view = await admin.update(2, a_draft())

    assert view.role_name == "运维"


async def test_a_builtin_role_key_cannot_be_edited_away(
    admin: RoleAdminService, session: AsyncSession
) -> None:
    await a_role(session, 2, key="admin")

    with pytest.raises(BuiltinRoleKeyReserved):
        await admin.update(2, a_draft(role_key="ops"))


async def test_a_role_cannot_be_edited_into_a_builtin_key(
    admin: RoleAdminService, session: AsyncSession
) -> None:
    await a_role(session, 2, key="ops")

    with pytest.raises(BuiltinRoleKeyReserved):
        await admin.update(2, a_draft(role_key="admin"))


async def test_the_super_admin_role_is_untouchable(
    admin: RoleAdminService, session: AsyncSession
) -> None:
    await a_role(session, 1)

    with pytest.raises(SuperAdminRoleProtected):
        await admin.update(1, a_draft())
    with pytest.raises(SuperAdminRoleProtected):
        await admin.change_status(1, Status.DISABLED)
    with pytest.raises(SuperAdminRoleProtected):
        await admin.delete([1])


async def test_an_unknown_role_cannot_be_updated(admin: RoleAdminService) -> None:
    with pytest.raises(RoleNotFound):
        await admin.update(404, a_draft())


async def test_a_role_someone_holds_cannot_be_disabled(
    admin: RoleAdminService, session: AsyncSession
) -> None:
    await a_role(session, 2)
    await assign_roles(session, 7, [2])

    with pytest.raises(RoleDisableRejected):
        await admin.change_status(2, Status.DISABLED)
    with pytest.raises(RoleDisableRejected):
        await admin.update(2, a_draft(status=Status.DISABLED))


async def test_a_free_role_can_be_disabled(admin: RoleAdminService, session: AsyncSession) -> None:
    await a_role(session, 2)

    view = await admin.change_status(2, Status.DISABLED)

    assert view.status == Status.DISABLED


async def test_assigning_the_data_scope_replaces_the_department_grants(
    admin: RoleAdminService, session: AsyncSession
) -> None:
    await a_role(session, 2, dept_ids=[100])

    view = await admin.set_data_scope(
        2, DataScopeDraft(data_scope=DataScope.CUSTOM, dept_ids=(101, 102))
    )

    assert view.data_scope == DataScope.CUSTOM
    assert await dept_ids_of(session, 2) == [101, 102]


async def test_a_deleted_role_takes_its_grants_with_it(
    admin: RoleAdminService, session: AsyncSession
) -> None:
    await a_role(session, 2, menu_ids=[100], dept_ids=[200])

    await admin.delete([2])

    assert [role.del_flag for role in await roles_in(session)] == ["1"]
    assert await menu_ids_of(session, 2) == []
    assert await dept_ids_of(session, 2) == []


async def test_a_role_someone_holds_cannot_be_deleted(
    admin: RoleAdminService, session: AsyncSession
) -> None:
    await a_role(session, 2)
    await a_role(session, 3)
    await assign_roles(session, 7, [3])

    with pytest.raises(RoleAssignedToUser):
        await admin.delete([2, 3])

    # 一条过不了整批都不删
    assert [role.del_flag for role in await roles_in(session)] == ["0", "0"]


async def test_a_batch_with_an_unknown_id_deletes_nothing(
    admin: RoleAdminService, session: AsyncSession
) -> None:
    await a_role(session, 2)

    with pytest.raises(RoleNotFound):
        await admin.delete([2, 404])

    assert [role.del_flag for role in await roles_in(session)] == ["0"]


async def test_assigning_users_binds_them_to_the_role(
    admin: RoleAdminService, session: AsyncSession
) -> None:
    await a_role(session, 2)

    await admin.assign_users(2, [7, 8], operator_id=OPERATOR_ID)

    stmt = select(UserRole.user_id).where(UserRole.role_id == 2).order_by(UserRole.user_id)
    assert list((await session.scalars(stmt)).all()) == [7, 8]


async def test_assigning_someone_who_already_has_the_role_is_not_an_error(
    admin: RoleAdminService, session: AsyncSession
) -> None:
    await a_role(session, 2)
    await assign_roles(session, 7, [2])

    await admin.assign_users(2, [7, 8], operator_id=OPERATOR_ID)

    stmt = select(UserRole.user_id).where(UserRole.role_id == 2).order_by(UserRole.user_id)
    assert list((await session.scalars(stmt)).all()) == [7, 8]


async def test_unassigning_leaves_the_other_roles_alone(
    admin: RoleAdminService, session: AsyncSession
) -> None:
    await a_role(session, 2)
    await a_role(session, 3)
    await assign_roles(session, 7, [2, 3])

    await admin.unassign_users(2, [7], operator_id=OPERATOR_ID)

    stmt = select(UserRole.role_id).where(UserRole.user_id == 7)
    assert list((await session.scalars(stmt)).all()) == [3]


async def test_nobody_may_change_their_own_roles(
    admin: RoleAdminService, session: AsyncSession
) -> None:
    await a_role(session, 2)

    with pytest.raises(SelfRoleChangeRejected):
        await admin.assign_users(2, [7, OPERATOR_ID], operator_id=OPERATOR_ID)
    with pytest.raises(SelfRoleChangeRejected):
        await admin.unassign_users(2, [OPERATOR_ID], operator_id=OPERATOR_ID)


async def test_users_cannot_be_assigned_to_an_unknown_role(admin: RoleAdminService) -> None:
    with pytest.raises(RoleNotFound):
        await admin.assign_users(404, [7], operator_id=OPERATOR_ID)
