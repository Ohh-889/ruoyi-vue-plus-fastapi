"""用户管理的写用例，连内存 sqlite。

每条写路径都断言数据真的落库了：会话依赖不替谁提交，用例忘了 commit 的话数据会被静默丢掉，
只看返回值发现不了。
"""

from __future__ import annotations

import pytest
from sqlalchemy import event, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.excel import RowError
from app.core.security import verify_password
from app.modules.config.constants import INIT_PASSWORD_KEY
from app.modules.dept.exceptions import DeptNotFound
from app.modules.dept.models import Dept
from app.modules.dept.repository import DeptRepository
from app.modules.dept.service import DeptService
from app.modules.role.exceptions import SuperAdminRoleNotAssignable
from app.modules.tenant.exceptions import TenantAccountLimitReached
from app.modules.tenant.models import Tenant
from app.modules.tenant.repository import TenantPackageRepository, TenantRepository
from app.modules.tenant.service import TenantService
from app.modules.user.constants import SUPER_ADMIN_ID, Sex
from app.modules.user.directory import UserDirectory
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
from app.modules.user.repository import UserRepository
from app.modules.user.service import (
    ImportTally,
    UserAdminService,
    UserDraft,
    UserImport,
    UserService,
)
from app.shared.enums import Status
from tests.modules.config.conftest import FakeConfigService

from .conftest import (
    IMPORT_PASSWORD,
    UNUSED_FALLBACK_PASSWORD,
    StubPostCatalog,
    StubRoleCatalog,
    StubTenantQuota,
    make_admin_service,
    make_user,
)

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


async def test_the_post_catalog_gets_the_final_say_on_the_bindings(
    admin_service: UserAdminService, posts: StubPostCatalog, async_engine: AsyncEngine
) -> None:
    """岗位存在不等于挂得上：数据范围够不着的岗位由岗位模块拒掉。"""
    posts.refusal = RuntimeError("够不着")

    with pytest.raises(RuntimeError):
        await admin_service.create("000000", a_draft(post_ids=(4,)))

    assert await rows_in(async_engine) == []


# --- 导入 ---------------------------------------------------------------------


def _import(number: int, username: str, **overrides: object) -> UserImport:
    fields: dict[str, object] = {"username": username, "nickname": username}
    fields.update(overrides)
    return UserImport(number=number, draft=UserDraft(**fields))  # type: ignore[arg-type]


async def test_importing_creates_the_accounts(
    admin_service: UserAdminService, async_session: AsyncSession
) -> None:
    rows = [_import(2, "bob"), _import(3, "carol")]

    tally = await admin_service.import_users("000000", rows, update_support=False)

    assert (tally.created, tally.updated, tally.failures) == (2, 0, ())
    assert await _usernames(async_session) == ["admin", "bob", "carol"]


async def test_imported_accounts_get_the_configured_initial_password(
    admin_service: UserAdminService, async_session: AsyncSession
) -> None:
    await admin_service.import_users("000000", [_import(2, "bob")], update_support=False)

    stored = await async_session.scalar(select(User).where(User.username == "bob"))
    assert stored is not None
    assert verify_password(IMPORT_PASSWORD, stored.password)


async def test_the_initial_password_falls_back_to_the_environment_when_the_table_has_no_row(
    async_session: AsyncSession,
    repository: UserRepository,
    roles: StubRoleCatalog,
    posts: StubPostCatalog,
    tenants: StubTenantQuota,
) -> None:
    """接管一个已有的库、或者 alembic stamp head 跳过了初始数据时走的就是这条。"""
    service = make_admin_service(
        async_session, repository, roles, posts, tenants, configured_password=None
    )

    await service.import_users("000000", [_import(2, "bob")], update_support=False)

    stored = await async_session.scalar(select(User).where(User.username == "bob"))
    assert stored is not None
    assert verify_password(UNUSED_FALLBACK_PASSWORD, stored.password)


async def test_importing_with_default_settings_does_not_assign_a_shared_password(
    admin_service_without_initial_password: UserAdminService, async_session: AsyncSession
) -> None:
    """默认留空时也不能用空密码登录。"""
    await admin_service_without_initial_password.import_users(
        "000000", [_import(2, "bob")], update_support=False
    )

    stored = await async_session.scalar(select(User).where(User.username == "bob"))
    assert stored is not None
    assert stored.password == ""
    assert not verify_password("", stored.password)


async def test_overwriting_an_account_keeps_its_password(
    admin_service: UserAdminService, async_session: AsyncSession
) -> None:
    """覆盖已有账号不该把人家的密码打回初始值，那等于一次导入把所有老账号的密码换掉。"""
    item = await admin_service.create("000000", a_draft(username="bob", password="his-own"))

    await admin_service.import_users(
        "000000", [_import(2, "bob", nickname="新的")], update_support=True
    )

    stored = await async_session.get(User, item.id)
    assert stored is not None
    assert verify_password("his-own", stored.password)


async def test_an_existing_account_is_refused_when_updates_are_off(
    admin_service: UserAdminService, async_session: AsyncSession
) -> None:
    async_session.add(make_user(username="bob", nickname="旧的"))
    await async_session.commit()

    tally = await admin_service.import_users("000000", [_import(2, "bob")], update_support=False)

    assert tally.created == 0
    assert [(failure.number, failure.message) for failure in tally.failures] == [
        (2, "账号名不可用，请换一个")
    ]


async def test_an_existing_account_is_overwritten_when_updates_are_on(
    admin_service: UserAdminService, async_session: AsyncSession
) -> None:
    async_session.add(make_user(username="bob", nickname="旧的"))
    await async_session.commit()

    tally = await admin_service.import_users(
        "000000", [_import(2, "bob", nickname="新的")], update_support=True
    )

    assert (tally.created, tally.updated) == (0, 1)
    stored = await async_session.scalar(select(User).where(User.username == "bob"))
    assert stored is not None and stored.nickname == "新的"


async def test_one_bad_row_does_not_stop_the_others(
    admin_service: UserAdminService, async_session: AsyncSession
) -> None:
    async_session.add(make_user(username="bob"))
    await async_session.commit()
    rows = [_import(2, "bob"), _import(3, "carol"), _import(4, "dave")]

    tally = await admin_service.import_users("000000", rows, update_support=False)

    assert (tally.created, len(tally.failures)) == (2, 1)
    assert await _usernames(async_session) == ["admin", "bob", "carol", "dave"]


async def test_the_failure_message_is_the_public_one_not_the_raw_exception(
    admin_service: UserAdminService, async_session: AsyncSession
) -> None:
    async_session.add(make_user(username="bob"))
    await async_session.commit()

    tally = await admin_service.import_users("000000", [_import(2, "bob")], update_support=False)

    assert "bob" not in tally.failures[0].message


async def test_the_tally_counts_every_row_it_saw(admin_service: UserAdminService) -> None:
    tally = await admin_service.import_users(
        "000000", [_import(2, "bob"), _import(3, "carol")], update_support=False
    )
    merged = tally.merge(ImportTally.of_parse_errors([RowError(4, "用户性别：不是有效取值")]))

    assert merged.total == 3
    assert merged.failures[-1].number == 4


async def _usernames(session: AsyncSession) -> list[str]:
    rows = await session.scalars(select(User.username).order_by(User.username))
    return list(rows)


async def test_the_whole_batch_costs_a_handful_of_queries(
    admin_service: UserAdminService, async_engine: AsyncEngine
) -> None:
    """逐行走 create() 时每行 7 条 SQL，一万行就是七万条。这条钉住别人把它改回去。

    INSERT 仍然是一行一条：ORM 要把自增主键取回来，MySQL 又没有 RETURNING。真要合并得走
    Core insert，那会绕开填审计列的 before_flush 监听器。
    """
    seen: list[str] = []

    @event.listens_for(async_engine.sync_engine, "before_cursor_execute")
    def _record(conn, cursor, statement, parameters, context, executemany):  # noqa: ANN001
        seen.append(statement.split()[0].upper())

    rows = [_import(index + 2, f"u{index}") for index in range(20)]

    await admin_service.import_users("000000", rows, update_support=False)

    assert seen.count("SELECT") <= 5
    assert seen.count("INSERT") == 20


async def test_the_tenant_row_is_read_once_for_the_whole_batch(
    async_session: AsyncSession,
    async_engine: AsyncEngine,
    repository: UserRepository,
    roles: StubRoleCatalog,
    posts: StubPostCatalog,
) -> None:
    """上面那条用的是替身，量不到租户那一路。这条接真的 `TenantService`。

    名额判定曾经放在每行的循环里，而它按 `tenant_id` 列查、不是主键点查，identity map 拦不住,
    一行就是一条 SQL。
    """
    async_session.add(Tenant(tenant_id="000000", contact_user_name="张三", company_name="示例"))
    await async_session.commit()
    service = UserAdminService(
        async_session,
        repository,
        DeptService(DeptRepository(async_session), UserDirectory(UserRepository(async_session))),
        TenantService(
            TenantRepository(async_session), TenantPackageRepository(async_session), enabled=True
        ),
        roles,
        posts,
        FakeConfigService({INIT_PASSWORD_KEY: IMPORT_PASSWORD}),
        import_password_default="",
    )
    tenant_reads = 0

    @event.listens_for(async_engine.sync_engine, "before_cursor_execute")
    def _record(conn, cursor, statement, parameters, context, executemany):  # noqa: ANN001
        nonlocal tenant_reads
        if statement.startswith("SELECT") and "sys_tenant" in statement:
            tenant_reads += 1

    rows = [_import(index + 2, f"u{index}") for index in range(20)]

    await service.import_users("000000", rows, update_support=False)

    assert tenant_reads == 1


async def test_a_duplicate_inside_the_file_is_caught_before_it_reaches_the_database(
    admin_service: UserAdminService, async_session: AsyncSession
) -> None:
    """同一个文件里两行填了同一个邮箱。整批插入要等 flush 才炸，那时分不清是哪一行。"""
    rows = [
        _import(2, "bob", email="same@example.com"),
        _import(3, "carol", email="same@example.com"),
    ]

    tally = await admin_service.import_users("000000", rows, update_support=False)

    assert (tally.created, [failure.number for failure in tally.failures]) == (1, [3])
    assert await _usernames(async_session) == ["admin", "bob"]


async def test_a_duplicate_username_inside_the_file_is_caught_too(
    admin_service: UserAdminService,
) -> None:
    rows = [_import(2, "bob"), _import(3, "bob")]

    tally = await admin_service.import_users("000000", rows, update_support=False)

    assert (tally.created, [failure.number for failure in tally.failures]) == (1, [3])


async def test_overwriting_an_account_does_not_collide_with_its_own_email(
    admin_service: UserAdminService, async_session: AsyncSession
) -> None:
    """覆盖已有账号时，邮箱本来就是他自己的，不该被当成"已被占用"。"""
    await seed_user(async_session, username="bob", email="bob@example.com")
    rows = [_import(2, "bob", nickname="新的", email="bob@example.com")]

    tally = await admin_service.import_users("000000", rows, update_support=True)

    assert (tally.updated, tally.failures) == (1, ())


async def test_a_rejected_row_does_not_reserve_the_email_it_typed(
    admin_service: UserAdminService,
) -> None:
    """第一行因为账号名重复被拒，它填的邮箱不该把后面那行也连累掉。"""
    rows = [
        _import(2, "admin", email="free@example.com"),
        _import(3, "carol", email="free@example.com"),
    ]

    tally = await admin_service.import_users("000000", rows, update_support=False)

    assert (tally.created, [failure.number for failure in tally.failures]) == (1, [2])


async def test_the_tenant_quota_counts_the_rows_added_so_far_in_this_batch(
    admin_service: UserAdminService, tenants: StubTenantQuota, async_engine: AsyncEngine
) -> None:
    """名额只查一次全表 count，批内的增量靠往前推。不往前推的话超额的行会全部放进去。

    满了整个导入就中断，和单条建号撞上限时的行为一致。这批一行都没提交。
    """
    tenants.limit = 2  # 超管那一行已经占掉一个
    rows = [_import(index + 2, f"u{index}") for index in range(4)]

    with pytest.raises(TenantAccountLimitReached):
        await admin_service.import_users("000000", rows, update_support=False)

    assert await rows_in(async_engine) == []


async def test_a_unique_index_clash_falls_back_to_row_by_row(
    admin_service: UserAdminService, async_session: AsyncSession, monkeypatch
) -> None:
    """查重和插入之间有别的请求插了同名账号。整批插入报不出是哪一行，得逐行重放一遍。

    真并发在测试里造不出来，所以让第一次整批插入直接抛 IntegrityError。
    """
    original = admin_service._repository.add_all
    calls = {"count": 0}

    async def failing_add_all(users):
        calls["count"] += 1
        if calls["count"] == 1:
            raise IntegrityError("模拟唯一索引冲突", None, Exception())
        await original(users)

    monkeypatch.setattr(admin_service._repository, "add_all", failing_add_all)
    rows = [_import(2, "bob"), _import(3, "carol")]

    tally = await admin_service.import_users("000000", rows, update_support=False)

    assert tally.created == 2
    assert await _usernames(async_session) == ["admin", "bob", "carol"]


async def test_rows_carrying_role_bindings_go_the_row_by_row_way(
    admin_service: UserAdminService, service: UserService
) -> None:
    """整批那条路不写角色岗位关联，带了绑定的行必须走逐行，否则绑定会被静默丢掉。"""
    rows = [UserImport(2, UserDraft(username="bob", nickname="鲍勃", role_ids=(2,), post_ids=(4,)))]

    tally = await admin_service.import_users("000000", rows, update_support=False)

    assert tally.created == 1
    user_id = await service.id_of_username("bob")
    assert user_id is not None
    detail = await service.get_detail(user_id)
    assert (detail.role_ids, detail.post_ids) == ([2], [4])


async def test_the_initial_password_is_hashed_once_for_the_whole_import(
    admin_service: UserAdminService, async_engine: AsyncEngine
) -> None:
    """bcrypt 一次 176ms，一行算一次的话 500 行就是 88 秒的事件循环停摆。

    这批账号的明文密码本来就是同一个，所以共用一个哈希；断言哈希只有一种就是在钉这件事。
    """
    rows = [_import(index + 2, f"u{index}") for index in range(3)]

    await admin_service.import_users("000000", rows, update_support=False)

    hashes = {user.password for user in await rows_in(async_engine)}
    assert len(hashes) == 1
    assert verify_password(IMPORT_PASSWORD, hashes.pop())


async def test_the_hash_survives_across_the_batches_of_one_import(
    admin_service: UserAdminService, async_engine: AsyncEngine
) -> None:
    """一次导入按 500 行分批调进来，缓存挂在实例上，二十批也只算一遍。"""
    await admin_service.import_users("000000", [_import(2, "bob")], update_support=False)
    await admin_service.import_users("000000", [_import(3, "carol")], update_support=False)

    assert len({user.password for user in await rows_in(async_engine)}) == 1


async def test_the_row_by_row_fallback_reuses_the_same_hash(
    admin_service: UserAdminService, async_engine: AsyncEngine, monkeypatch
) -> None:
    """回退路径也不能一行一次 bcrypt，否则撞一次冲突就是几十秒的停摆。"""
    original = admin_service._repository.add_all

    async def failing_add_all(users):
        monkeypatch.setattr(admin_service._repository, "add_all", original)
        raise IntegrityError("模拟唯一索引冲突", None, Exception())

    monkeypatch.setattr(admin_service._repository, "add_all", failing_add_all)
    rows = [_import(2, "bob"), _import(3, "carol")]

    await admin_service.import_users("000000", rows, update_support=False)

    hashes = {user.password for user in await rows_in(async_engine)}
    assert len(hashes) == 1
    assert verify_password(IMPORT_PASSWORD, hashes.pop())
