"""角色这一路的数据权限：列表被过滤，改和删被 `checkRoleDataScope` 那一道拦住。

角色行按 `create_dept` / `create_by` 判归属（RuoYi `SysRoleMapper` 上就是这两列）：角色本身
不属于哪个部门，判的是建它的人属于哪个部门。

改数据权限之后那份缓存要作废，最后一个用例守着这件事。
"""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.data_scope import RoleScope, data_scope
from app.core.pagination import PageWindow
from app.modules.role.cache import cached_custom_dept_ids
from app.modules.role.constants import DataScope
from app.modules.role.exceptions import RoleDataScopeDenied, RoleNotFound
from app.modules.role.listing import RoleCriteria
from app.modules.role.service import DataScopeDraft, RoleAdminService, RoleService
from app.shared.enums import Status
from tests.infra.redis.conftest import FakePrefixedRedis
from tests.modules.role.conftest import a_role

MINE_ID = 11
THEIRS_ID = 12
MY_DEPT_ID = 101
THEIR_DEPT_ID = 102


@pytest.fixture(autouse=True)
async def roles(session: AsyncSession) -> None:
    mine = await a_role(session, MINE_ID, name="我建的")
    theirs = await a_role(session, THEIRS_ID, name="别人建的")
    mine.create_dept = MY_DEPT_ID
    theirs.create_dept = THEIR_DEPT_ID
    await session.commit()


async def test_the_list_only_shows_the_roles_in_scope(service: RoleService) -> None:
    with data_scope((RoleScope(dept_ids=(MY_DEPT_ID,)),)):
        page = await service.list_roles(RoleCriteria(), PageWindow(current=1, size=10))

    assert [view.id for view in page.records] == [MINE_ID]
    assert page.total == 1


async def test_the_detail_of_a_role_out_of_scope_is_rejected(service: RoleService) -> None:
    with data_scope((RoleScope(dept_ids=(MY_DEPT_ID,)),)), pytest.raises(RoleDataScopeDenied):
        await service.get(THEIRS_ID)


async def test_an_unknown_role_is_still_a_404(service: RoleService) -> None:
    with data_scope((RoleScope(dept_ids=(MY_DEPT_ID,)),)), pytest.raises(RoleNotFound):
        await service.get(999)


async def test_changing_the_status_of_a_role_out_of_scope_is_rejected(
    admin: RoleAdminService,
) -> None:
    with data_scope((RoleScope(dept_ids=(MY_DEPT_ID,)),)), pytest.raises(RoleDataScopeDenied):
        await admin.change_status(THEIRS_ID, Status.DISABLED)


async def test_granting_a_data_scope_to_a_role_out_of_scope_is_rejected(
    admin: RoleAdminService,
) -> None:
    """越权给别人的角色配数据范围，等于自己给自己开一条更宽的路。"""
    with data_scope((RoleScope(dept_ids=(MY_DEPT_ID,)),)), pytest.raises(RoleDataScopeDenied):
        await admin.set_data_scope(THEIRS_ID, DataScopeDraft(data_scope=DataScope.ALL))


async def test_deleting_a_role_out_of_scope_is_rejected(admin: RoleAdminService) -> None:
    with data_scope((RoleScope(dept_ids=(MY_DEPT_ID,)),)), pytest.raises(RoleDataScopeDenied):
        await admin.delete([THEIRS_ID])


async def test_a_role_out_of_scope_cannot_be_assigned_to_a_user(service: RoleService) -> None:
    """user 模块授权前问这条，对应 RuoYi `insertUserRole` 里的 selectRoleCount 校验。"""
    with data_scope((RoleScope(dept_ids=(MY_DEPT_ID,)),)), pytest.raises(RoleDataScopeDenied):
        await service.ensure_assignable_to([THEIRS_ID], user_id=None)


async def test_a_role_in_scope_can_be_assigned_to_a_user(service: RoleService) -> None:
    with data_scope((RoleScope(dept_ids=(MY_DEPT_ID,)),)):
        await service.ensure_assignable_to([MINE_ID], user_id=None)


async def test_an_unknown_role_is_refused_as_missing_not_as_denied(service: RoleService) -> None:
    """数据权限那道排在存在性之后，否则打错一个 id 会报成没权限。"""
    with data_scope((RoleScope(dept_ids=(MY_DEPT_ID,)),)), pytest.raises(RoleNotFound):
        await service.ensure_assignable_to([999], user_id=None)


async def test_granting_a_data_scope_drops_the_cached_departments(
    admin: RoleAdminService, service: RoleService, redis: FakePrefixedRedis
) -> None:
    """不清的话改完数据权限最长 30 天不生效。"""
    assert await cached_custom_dept_ids(redis, service, MINE_ID) == []

    await admin.set_data_scope(
        MINE_ID, DataScopeDraft(data_scope=DataScope.CUSTOM, dept_ids=(MY_DEPT_ID,))
    )

    assert await cached_custom_dept_ids(redis, service, MINE_ID) == [MY_DEPT_ID]
