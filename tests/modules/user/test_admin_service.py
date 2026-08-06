"""用户管理的写用例，连内存 sqlite。

每条写路径都断言数据真的落库了：会话依赖不替谁提交，用例忘了 commit 的话数据会被静默丢掉，
只看返回值发现不了。
"""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.security import verify_password
from app.modules.dept.exceptions import DeptNotFound
from app.modules.dept.models import Dept
from app.modules.role.exceptions import SuperAdminRoleNotAssignable
from app.modules.tenant.exceptions import TenantAccountLimitReached
from app.modules.user.constants import SUPER_ADMIN_ID, Sex
from app.modules.user.exceptions import (
    EmailTaken,
    PhoneTaken,
    SelfDeletionRejected,
    SuperAdminUserProtected,
    UnknownPostAssigned,
    UsernameTaken,
    UserNotFound,
)
from app.modules.user.models import User, UserPost, UserRole
from app.modules.user.service import UserAdminService, UserDraft, UserService
from app.shared.enums import Status

from .conftest import StubPostCatalog, StubRoleCatalog, StubTenantQuota, make_user

OPERATOR_ID = 9


@pytest.fixture(autouse=True)
async def super_admin_row(async_session: AsyncSession) -> User:
    """先把 1 号账号占上。

    不占的话 sqlite 会把第一个建出来的用户分到 id=1，于是每条"改自己建的这个人"的用例都撞上
    超管保护，测的就不是它想测的东西了。真实部署里 1 号本来也是超管。
    """
    admin = make_user(username="admin", id=SUPER_ADMIN_ID)
    async_session.add(admin)
    await async_session.commit()
    return admin


def a_draft(**overrides: object) -> UserDraft:
    fields: dict[str, object] = {"username": "bob", "nickname": "鲍勃", "password": "s3cret"}
    fields.update(overrides)
    return UserDraft(**fields)  # type: ignore[arg-type]


async def rows_in(engine: AsyncEngine) -> list[User]:
    """另开一个会话去读用例建出来的那些人，验的是数据真的提交了，而不是躺在当前会话的缓存里。

    1 号那行是 fixture 占位用的超管，不算在内。
    """
    async with AsyncSession(engine) as check:
        stmt = select(User).where(User.id != SUPER_ADMIN_ID).order_by(User.id)
        return list((await check.scalars(stmt)).all())


async def seed_dept(session: AsyncSession, dept_id: int = 108) -> int:
    dept = Dept(id=dept_id, dept_name="研发部", parent_id=0, ancestors="0", order_num=1)
    session.add(dept)
    await session.commit()
    return dept_id


async def seed_user(session: AsyncSession, **overrides: object) -> User:
    user = make_user(**overrides)
    session.add(user)
    await session.commit()
    return user


async def test_creating_a_user_commits_the_row(
    admin_service: UserAdminService, async_engine: AsyncEngine
) -> None:
    item = await admin_service.create("000000", a_draft())

    saved = await rows_in(async_engine)
    assert [user.username for user in saved] == ["bob"]
    assert item.username == "bob"


async def test_the_initial_password_is_stored_as_a_hash(
    admin_service: UserAdminService, async_engine: AsyncEngine
) -> None:
    await admin_service.create("000000", a_draft(password="s3cret"))

    stored = (await rows_in(async_engine))[0].password
    assert stored != "s3cret"
    assert verify_password("s3cret", stored)


async def test_a_user_created_without_a_password_cannot_log_in(
    admin_service: UserAdminService, async_engine: AsyncEngine
) -> None:
    """密码留空是允许的（管理员先建号、后发初始密码），但那个账号必须登不进来。"""
    await admin_service.create("000000", a_draft(password=None))

    stored = (await rows_in(async_engine))[0].password
    assert not verify_password("", stored)


async def test_a_taken_account_name_is_refused(
    admin_service: UserAdminService, async_session: AsyncSession
) -> None:
    await seed_user(async_session, username="bob")

    with pytest.raises(UsernameTaken):
        await admin_service.create("000000", a_draft(username="bob"))


async def test_a_taken_phone_number_is_refused(
    admin_service: UserAdminService, async_session: AsyncSession
) -> None:
    await seed_user(async_session, username="alice", phonenumber="13800000000")

    with pytest.raises(PhoneTaken):
        await admin_service.create("000000", a_draft(phone="13800000000"))


async def test_a_taken_email_is_refused(
    admin_service: UserAdminService, async_session: AsyncSession
) -> None:
    await seed_user(async_session, username="alice", email="alice@example.com")

    with pytest.raises(EmailTaken):
        await admin_service.create("000000", a_draft(email="alice@example.com"))


async def test_two_users_may_both_leave_the_phone_and_email_empty(
    admin_service: UserAdminService, async_engine: AsyncEngine
) -> None:
    """没填的存 NULL，两行 NULL 在唯一性上不冲突。查重跳过空值就是为了这个。"""
    await admin_service.create("000000", a_draft(username="bob"))
    await admin_service.create("000000", a_draft(username="carol"))

    assert len(await rows_in(async_engine)) == 2


async def test_an_unknown_dept_is_refused(admin_service: UserAdminService) -> None:
    with pytest.raises(DeptNotFound):
        await admin_service.create("000000", a_draft(dept_id=404))


async def test_a_full_tenant_refuses_a_new_user(
    admin_service: UserAdminService, tenants: StubTenantQuota, async_engine: AsyncEngine
) -> None:
    tenants.limit = 0

    with pytest.raises(TenantAccountLimitReached):
        await admin_service.create("000000", a_draft())

    assert await rows_in(async_engine) == []


async def test_the_role_catalog_gets_the_final_say_on_the_bindings(
    admin_service: UserAdminService, roles: StubRoleCatalog
) -> None:
    roles.refusal = SuperAdminRoleNotAssignable(1)

    with pytest.raises(SuperAdminRoleNotAssignable):
        await admin_service.create("000000", a_draft(role_ids=(1,)))


async def test_an_unknown_post_is_refused(
    admin_service: UserAdminService, async_engine: AsyncEngine
) -> None:
    with pytest.raises(UnknownPostAssigned):
        await admin_service.create("000000", a_draft(post_ids=(404,)))

    assert await rows_in(async_engine) == []


async def test_creating_a_user_writes_the_role_and_post_bindings(
    admin_service: UserAdminService, service: UserService, async_session: AsyncSession
) -> None:
    await seed_dept(async_session)

    item = await admin_service.create("000000", a_draft(dept_id=108, role_ids=(2,), post_ids=(4,)))

    detail = await service.get_detail(item.id)
    assert (detail.role_ids, detail.post_ids) == ([2], [4])


async def test_updating_replaces_the_bindings_instead_of_adding_to_them(
    admin_service: UserAdminService, service: UserService, async_session: AsyncSession
) -> None:
    """表单提交的是勾选后的完整状态。按增量处理的话，取消勾选的那些永远摘不掉。"""
    item = await admin_service.create("000000", a_draft(role_ids=(2, 3), post_ids=(4, 5)))

    await admin_service.update(item.id, a_draft(role_ids=(3,), post_ids=(5,)))

    detail = await service.get_detail(item.id)
    assert (detail.role_ids, detail.post_ids) == ([3], [5])


async def test_updating_keeps_the_password_untouched(
    admin_service: UserAdminService, async_engine: AsyncEngine
) -> None:
    """改号这条路收下 password 只是为了兼容 RuoYi 的整包回传，它一个字节都不该落库。"""
    item = await admin_service.create("000000", a_draft(password="s3cret"))

    await admin_service.update(item.id, a_draft(password="hijacked"))

    stored = (await rows_in(async_engine))[0].password
    assert verify_password("s3cret", stored)


async def test_a_name_taken_by_someone_else_is_refused_on_update(
    admin_service: UserAdminService, async_session: AsyncSession
) -> None:
    await seed_user(async_session, username="alice")
    item = await admin_service.create("000000", a_draft(username="bob"))

    with pytest.raises(UsernameTaken):
        await admin_service.update(item.id, a_draft(username="alice"))


async def test_keeping_your_own_name_on_update_is_not_a_clash(
    admin_service: UserAdminService,
) -> None:
    """查重要把自己排除掉，否则改一次备注就撞上自己的账号名。"""
    item = await admin_service.create("000000", a_draft(username="bob"))

    updated = await admin_service.update(item.id, a_draft(username="bob", remark="改过"))

    assert updated.remark == "改过"


async def test_the_super_admin_account_cannot_be_edited(admin_service: UserAdminService) -> None:
    with pytest.raises(SuperAdminUserProtected):
        await admin_service.update(SUPER_ADMIN_ID, a_draft())


async def test_the_super_admin_account_cannot_be_disabled(admin_service: UserAdminService) -> None:
    with pytest.raises(SuperAdminUserProtected):
        await admin_service.change_status(SUPER_ADMIN_ID, Status.DISABLED)


async def test_changing_the_status_commits(
    admin_service: UserAdminService, async_engine: AsyncEngine
) -> None:
    item = await admin_service.create("000000", a_draft())

    await admin_service.change_status(item.id, Status.DISABLED)

    assert (await rows_in(async_engine))[0].status == Status.DISABLED


async def test_resetting_a_password_stores_a_hash_and_commits(
    admin_service: UserAdminService, async_engine: AsyncEngine
) -> None:
    item = await admin_service.create("000000", a_draft(password="s3cret"))

    await admin_service.reset_password(item.id, "n3wpass")

    stored = (await rows_in(async_engine))[0].password
    assert verify_password("n3wpass", stored)


async def test_deleting_archives_the_account_name_so_it_can_be_reused(
    admin_service: UserAdminService, async_engine: AsyncEngine
) -> None:
    item = await admin_service.create("000000", a_draft(username="bob"))

    await admin_service.delete([item.id], operator_id=OPERATOR_ID)

    assert (await rows_in(async_engine))[0].username == f"bob#{item.id}"


async def test_deleting_clears_the_role_and_post_bindings(
    admin_service: UserAdminService, async_session: AsyncSession
) -> None:
    """用户是软删除，这两张关联表是真删：留着的话角色和岗位会因为注销的账号而永远删不掉。"""
    item = await admin_service.create("000000", a_draft(role_ids=(2,), post_ids=(4,)))

    await admin_service.delete([item.id], operator_id=OPERATOR_ID)

    assert (await async_session.scalars(select(UserRole))).all() == []
    assert (await async_session.scalars(select(UserPost))).all() == []


async def test_deleting_yourself_is_refused(admin_service: UserAdminService) -> None:
    item = await admin_service.create("000000", a_draft())

    with pytest.raises(SelfDeletionRejected):
        await admin_service.delete([item.id], operator_id=item.id)


async def test_deleting_the_super_admin_is_refused(admin_service: UserAdminService) -> None:
    with pytest.raises(SuperAdminUserProtected):
        await admin_service.delete([SUPER_ADMIN_ID], operator_id=OPERATOR_ID)


async def test_one_bad_id_leaves_the_whole_batch_alone(
    admin_service: UserAdminService, async_engine: AsyncEngine
) -> None:
    """边查边改的话，第 2 条不合格时第 1 条已经被标成删除，autoflush 就把它写进去了。"""
    item = await admin_service.create("000000", a_draft())

    with pytest.raises(SuperAdminUserProtected):
        await admin_service.delete([item.id, SUPER_ADMIN_ID], operator_id=OPERATOR_ID)

    assert (await rows_in(async_engine))[0].username == "bob"


async def test_deleting_an_unknown_id_reports_it_instead_of_skipping_silently(
    admin_service: UserAdminService,
) -> None:
    with pytest.raises(UserNotFound):
        await admin_service.delete([404], operator_id=OPERATOR_ID)


async def test_granting_roles_replaces_the_whole_selection(
    admin_service: UserAdminService, service: UserService
) -> None:
    item = await admin_service.create("000000", a_draft(role_ids=(2, 3)))

    await admin_service.assign_roles(item.id, [3, 5])

    assert (await service.get_detail(item.id)).role_ids == [3, 5]


async def test_granting_no_role_strips_every_binding(
    admin_service: UserAdminService, service: UserService
) -> None:
    item = await admin_service.create("000000", a_draft(role_ids=(2,)))

    await admin_service.assign_roles(item.id, [])

    assert (await service.get_detail(item.id)).role_ids == []


async def test_the_sex_defaults_to_unknown_rather_than_male(
    admin_service: UserAdminService, async_engine: AsyncEngine
) -> None:
    """没填过就算成男性会一路错进统计报表。"""
    await admin_service.create("000000", a_draft())

    assert (await rows_in(async_engine))[0].sex == Sex.UNKNOWN


async def test_the_post_catalog_is_asked_before_anything_is_written(
    admin_service: UserAdminService, posts: StubPostCatalog, async_engine: AsyncEngine
) -> None:
    posts.known = set()

    with pytest.raises(UnknownPostAssigned):
        await admin_service.create("000000", a_draft(post_ids=(4,)))

    assert await rows_in(async_engine) == []
