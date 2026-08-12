"""用户这一路的数据权限：列表被过滤，改和删被 `checkUserDataScope` 那一道拦住。

对应 RuoYi `SysUserMapper` 上的 `@DataPermission` 和 `SysUserController` 里那几处
`checkUserDataScope`。个人中心那几条不受影响，最后一个用例守着这件事。
"""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.data_scope import RoleScope, data_scope
from app.core.pagination import PageWindow
from app.modules.user.exceptions import UserDataScopeDenied, UserNotFound
from app.modules.user.listing import UserListFilter
from app.modules.user.models import User
from app.modules.user.service import ProfileDraft, UserAdminService, UserProfileService, UserService
from app.shared.enums import Status
from tests.modules.user.conftest import make_user

MINE_ID = 11
THEIRS_ID = 12
MY_DEPT_ID = 101
THEIR_DEPT_ID = 102


@pytest.fixture(autouse=True)
async def people(async_session: AsyncSession) -> None:
    async_session.add_all(
        [
            make_user(username="mine", id=MINE_ID, dept_id=MY_DEPT_ID, password="x"),
            make_user(username="theirs", id=THEIRS_ID, dept_id=THEIR_DEPT_ID, password="x"),
        ]
    )
    await async_session.commit()


async def test_the_list_only_shows_the_people_in_scope(service: UserService) -> None:
    with data_scope((RoleScope(dept_ids=(MY_DEPT_ID,)),)):
        page = await service.list_users(UserListFilter(), PageWindow(current=1, size=10))

    assert [item.id for item in page.records] == [MINE_ID]
    # 总数和记录数出自同一条语句，漏掉条件的话这里会是 2 而列表只有一条
    assert page.total == 1


async def test_the_detail_of_someone_out_of_scope_is_rejected(service: UserService) -> None:
    with data_scope((RoleScope(dept_ids=(MY_DEPT_ID,)),)), pytest.raises(UserDataScopeDenied):
        await service.get_detail(THEIRS_ID)


async def test_an_unknown_user_is_still_a_404(service: UserService) -> None:
    with data_scope((RoleScope(dept_ids=(MY_DEPT_ID,)),)), pytest.raises(UserNotFound):
        await service.get_detail(999)


async def test_changing_the_status_of_someone_out_of_scope_is_rejected(
    admin_service: UserAdminService,
) -> None:
    with data_scope((RoleScope(dept_ids=(MY_DEPT_ID,)),)), pytest.raises(UserDataScopeDenied):
        await admin_service.change_status(THEIRS_ID, Status.DISABLED)


async def test_resetting_the_password_of_someone_out_of_scope_is_rejected(
    admin_service: UserAdminService,
) -> None:
    with data_scope((RoleScope(dept_ids=(MY_DEPT_ID,)),)), pytest.raises(UserDataScopeDenied):
        await admin_service.reset_password(THEIRS_ID, "whatever")


async def test_deleting_someone_out_of_scope_is_rejected(
    admin_service: UserAdminService,
) -> None:
    with data_scope((RoleScope(dept_ids=(MY_DEPT_ID,)),)), pytest.raises(UserDataScopeDenied):
        await admin_service.delete([THEIRS_ID], operator_id=MINE_ID)


async def test_a_self_scope_matches_on_who_created_the_row(
    admin_service: UserAdminService, async_session: AsyncSession
) -> None:
    """认的是 create_by 而不是这一行是谁。

    和 RuoYi 的 `@DataColumn(key = "userName", value = "create_by")` 一致：自己建的账号自己
    管得了。
    """
    theirs = await async_session.get(User, THEIRS_ID)
    assert theirs is not None
    theirs.create_by = MINE_ID
    await async_session.commit()

    with data_scope((RoleScope(user_id=MINE_ID),)):
        await admin_service.change_status(THEIRS_ID, Status.DISABLED)


async def test_the_profile_route_is_not_affected(
    profile_service: UserProfileService,
) -> None:
    """个人中心改的是自己那一行，按主键读写，不过数据权限。

    RuoYi 在同一个位置靠 `DataPermissionHelper.ignore(...)` 达到同样的效果。这条守着的是
    "别把管理端的用例入口搬到个人中心去用"。
    """
    with data_scope((RoleScope(dept_ids=(THEIR_DEPT_ID,)),)):
        item = await profile_service.update(MINE_ID, ProfileDraft(nickname="改过的"))

    assert item.nickname == "改过的"
