"""用例的测试，连内存 sqlite。

建用户必须断言数据真的落库了：会话依赖不替谁提交，用例忘了 commit 的话数据会被静默丢掉，
只看返回值发现不了。
"""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.pagination import PageWindow
from app.core.security import verify_password
from app.modules.dept.models import Dept
from app.modules.user.constants import SUPER_ADMIN_ID
from app.modules.user.exceptions import (
    BadCredentials,
    EmailNotRegistered,
    PhoneNotRegistered,
    SessionUserGone,
    UserDisabled,
    UsernameTaken,
)
from app.modules.user.listing import UserListFilter
from app.modules.user.models import User, UserRole
from app.modules.user.repository import UserRepository
from app.modules.user.service import UserService
from app.shared.enums import Status

from .conftest import make_user


async def rows_in(engine: AsyncEngine) -> list[User]:
    """另开一个会话去读，验的是数据真的提交了，而不是躺在当前会话的缓存里。"""
    async with AsyncSession(engine) as check:
        return list((await check.scalars(select(User))).all())


async def rows_in_session(session: AsyncSession) -> list[User]:
    """在当前会话里读，用来改完状态接着提交。"""
    return list((await session.scalars(select(User))).all())


async def test_creating_a_user_commits_the_row(
    service: UserService, async_engine: AsyncEngine
) -> None:
    user_id = await service.register(tenant_id="000000", username="alice", password="s3cret")

    saved = await rows_in(async_engine)
    assert [(row.id, row.tenant_id, row.username) for row in saved] == [
        (user_id, "000000", "alice")
    ]


async def test_the_password_is_stored_as_a_hash(
    service: UserService, async_engine: AsyncEngine
) -> None:
    await service.register(tenant_id="000000", username="alice", password="s3cret")

    stored = (await rows_in(async_engine))[0].password
    assert stored != "s3cret"
    assert verify_password("s3cret", stored)


async def test_the_nickname_starts_out_as_the_account_name(
    service: UserService, async_engine: AsyncEngine
) -> None:
    await service.register(tenant_id="000000", username="alice", password="s3cret")

    assert (await rows_in(async_engine))[0].nickname == "alice"


async def test_a_taken_account_name_is_refused(
    service: UserService, async_session: AsyncSession
) -> None:
    async_session.add(make_user(username="alice"))
    await async_session.commit()

    with pytest.raises(UsernameTaken):
        await service.register(tenant_id="000000", username="alice", password="s3cret")


async def test_a_refused_registration_writes_nothing(
    service: UserService, async_session: AsyncSession, async_engine: AsyncEngine
) -> None:
    async_session.add(make_user(username="alice"))
    await async_session.commit()

    with pytest.raises(UsernameTaken):
        await service.register(tenant_id="000000", username="alice", password="s3cret")

    assert len(await rows_in(async_engine)) == 1


async def test_another_tenant_may_use_the_same_account_name(
    service: UserService, async_session: AsyncSession
) -> None:
    async_session.add(make_user(tenant_id="000001", username="alice"))
    await async_session.commit()

    await service.register(tenant_id="000000", username="alice", password="s3cret")


async def test_a_name_freed_by_a_soft_delete_can_be_taken_again(
    service: UserService, async_session: AsyncSession
) -> None:
    """删除时账号名归档成 `原名#<id>`，不然唯一索引会拦下这次注册。"""
    user = make_user(username="alice")
    async_session.add(user)
    await async_session.commit()
    user.mark_deleted()
    await async_session.commit()

    await service.register(tenant_id="000000", username="alice", password="s3cret")


async def test_a_unique_index_clash_reads_as_a_taken_name(
    service: UserService,
    repository: UserRepository,
    async_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """查重和插入之间有窗口，并发的两个请求会一起通过查重，唯一索引才是真正的裁判。

    让查重睁眼说瞎话，就凑出了后一个请求撞索引的那一刻。撞出来必须是 UsernameTaken，
    不能是 500。
    """
    async_session.add(make_user(username="alice"))
    await async_session.commit()

    async def blind(tenant_id: str, username: str) -> bool:
        return False

    monkeypatch.setattr(repository, "exists_by_username", blind)

    with pytest.raises(UsernameTaken):
        await service.register(tenant_id="000000", username="alice", password="s3cret")


async def test_counting_delegates_to_the_repository(
    service: UserService, async_session: AsyncSession
) -> None:
    async_session.add_all([make_user(username="alice"), make_user(username="bob")])
    await async_session.commit()

    assert await service.count_in_tenant("000000") == 2


async def test_user_list_filters_by_department_subtree_and_batches_names(
    service: UserService, async_session: AsyncSession
) -> None:
    async_session.add_all(
        [
            Dept(id=100, tenant_id="000000", ancestors="0", dept_name="总部"),
            Dept(id=101, tenant_id="000000", ancestors="0,100", dept_name="研发"),
            Dept(id=200, tenant_id="000000", ancestors="0", dept_name="销售"),
            make_user(username="alice", dept_id=100),
            make_user(username="bob", dept_id=101),
            make_user(username="carol", dept_id=200),
        ]
    )
    await async_session.commit()

    page = await service.list_users(
        UserListFilter(page=PageWindow(current=1, size=10), dept_id=100)
    )

    assert page.total == 2
    assert [(user.username, user.dept_name) for user in page.records] == [
        ("alice", "总部"),
        ("bob", "研发"),
    ]


async def test_an_unknown_department_returns_an_empty_user_page(service: UserService) -> None:
    page = await service.list_users(
        UserListFilter(page=PageWindow(current=1, size=10), dept_id=999)
    )

    assert page.total == 0
    assert page.records == []


# --- 登录 -------------------------------------------------------------------


async def registered(service: UserService, **overrides: str) -> int:
    """走 create 建一个人，密码就是真哈希，verify_credentials 才算真的验过。"""
    params = {"tenant_id": "000000", "username": "alice", "password": "s3cret"}
    return await service.register(**{**params, **overrides})  # type: ignore[arg-type]


async def test_the_right_password_returns_the_user_id(service: UserService) -> None:
    user_id = await registered(service)

    verified = await service.verify_credentials(
        tenant_id="000000", username="alice", password="s3cret"
    )

    assert verified == user_id


async def test_a_wrong_password_is_refused(service: UserService) -> None:
    await registered(service)

    with pytest.raises(BadCredentials):
        await service.verify_credentials(tenant_id="000000", username="alice", password="nope")


async def test_an_unknown_account_is_refused_the_same_way(service: UserService) -> None:
    """和密码错抛同一个异常。分开的话，比对文案就能把库里的账号名枚举出来。"""
    with pytest.raises(BadCredentials):
        await service.verify_credentials(tenant_id="000000", username="nobody", password="s3cret")


async def test_an_account_from_another_tenant_cannot_log_in_here(service: UserService) -> None:
    await registered(service, tenant_id="000001")

    with pytest.raises(BadCredentials):
        await service.verify_credentials(tenant_id="000000", username="alice", password="s3cret")


async def test_the_account_status_is_not_checked_along_with_the_password(
    service: UserService, async_session: AsyncSession
) -> None:
    """停用不在这一步拦。调用方把这一步圈进连错锁定里，判在这里就成了一次"输错密码"。"""
    user_id = await registered(service)
    user = (await rows_in_session(async_session))[0]
    user.status = Status.DISABLED
    await async_session.commit()

    verified = await service.verify_credentials(
        tenant_id="000000", username="alice", password="s3cret"
    )

    assert verified == user_id
    with pytest.raises(UserDisabled):
        await service.get_active(user_id)


async def test_a_soft_deleted_account_cannot_log_in(
    service: UserService, async_session: AsyncSession
) -> None:
    await registered(service)
    user = (await rows_in_session(async_session))[0]
    user.mark_deleted()
    await async_session.commit()

    with pytest.raises(BadCredentials):
        await service.verify_credentials(tenant_id="000000", username="alice", password="s3cret")


async def test_an_account_with_no_password_yet_cannot_log_in(
    service: UserService, async_session: AsyncSession
) -> None:
    """password 列默认是空串，没设过密码的账号该拿到"密码错误"，不是 500。"""
    async_session.add(make_user(username="bob"))
    await async_session.commit()

    with pytest.raises(BadCredentials):
        await service.verify_credentials(tenant_id="000000", username="bob", password="")


# --- 续签时重新取用户 ---------------------------------------------------------


async def test_get_active_returns_the_identity(service: UserService) -> None:
    user_id = await registered(service)

    assert (await service.get_active(user_id)).username == "alice"


async def test_get_active_refuses_a_deleted_account(
    service: UserService, async_session: AsyncSession
) -> None:
    user_id = await registered(service)
    user = (await rows_in_session(async_session))[0]
    user.mark_deleted()
    await async_session.commit()

    with pytest.raises(SessionUserGone):
        await service.get_active(user_id)


async def test_get_active_refuses_a_disabled_account(
    service: UserService, async_session: AsyncSession
) -> None:
    """封号是靠这一步生效的：会话躺在 redis 里，续签时重新查库才拦得住。"""
    user_id = await registered(service)
    user = (await rows_in_session(async_session))[0]
    user.status = Status.DISABLED
    await async_session.commit()

    with pytest.raises(UserDisabled):
        await service.get_active(user_id)


# --- 最后登录信息 -------------------------------------------------------------


async def test_recording_a_login_commits_the_row(
    service: UserService, async_engine: AsyncEngine
) -> None:
    user_id = await registered(service)

    await service.record_login(user_id, "10.0.0.9")

    saved = (await rows_in(async_engine))[0]
    assert saved.login_ip == "10.0.0.9"
    assert saved.login_date is not None


# --- 邮箱登录 -----------------------------------------------------------------


async def with_email(
    session: AsyncSession, email: str = "alice@example.com", **overrides: object
) -> User:
    """建一个带邮箱的账号。注册接口不收邮箱，这一列目前只能由管理员或导入脚本填。"""
    user = make_user(email=email, **overrides)
    session.add(user)
    await session.commit()
    return user


async def test_an_address_finds_its_account(
    service: UserService, async_session: AsyncSession
) -> None:
    await with_email(async_session)

    assert (await service.get_active_by_email("000000", "alice@example.com")).username == "alice"


async def test_an_unregistered_address_is_refused(service: UserService) -> None:
    with pytest.raises(EmailNotRegistered):
        await service.get_active_by_email("000000", "nobody@example.com")


async def test_an_address_does_not_cross_tenants(
    service: UserService, async_session: AsyncSession
) -> None:
    await with_email(async_session)

    with pytest.raises(EmailNotRegistered):
        await service.get_active_by_email("000001", "alice@example.com")


async def test_a_disabled_account_cannot_log_in_by_email(
    service: UserService, async_session: AsyncSession
) -> None:
    """状态那道和密码登录共用，走哪条路进来都拦得住。"""
    await with_email(async_session, status=Status.DISABLED)

    with pytest.raises(UserDisabled):
        await service.get_active_by_email("000000", "alice@example.com")


async def test_a_soft_deleted_account_cannot_log_in_by_email(
    service: UserService, async_session: AsyncSession
) -> None:
    user = await with_email(async_session)
    user.mark_deleted()
    await async_session.commit()

    with pytest.raises(EmailNotRegistered):
        await service.get_active_by_email("000000", "alice@example.com")


async def test_a_registered_address_exists(
    service: UserService, async_session: AsyncSession
) -> None:
    await with_email(async_session)

    assert await service.email_exists("000000", "alice@example.com") is True


async def test_an_unregistered_address_does_not_exist(service: UserService) -> None:
    assert await service.email_exists("000000", "nobody@example.com") is False


async def test_a_disabled_account_still_counts_as_existing(
    service: UserService, async_session: AsyncSession
) -> None:
    """让他收到码、走到登录再被告知"账号已停用"，比发码这一步沉默地什么都不发好排查。"""
    await with_email(async_session, status=Status.DISABLED)

    assert await service.email_exists("000000", "alice@example.com") is True


# --- 手机验证码登录 -----------------------------------------------------------

PHONE = "13800138000"


async def with_phone(session: AsyncSession, phone: str = PHONE, **overrides: object) -> User:
    """建一个带手机号的账号。注册接口不收手机号，这一列目前只能由管理员或导入脚本填。"""
    user = make_user(phonenumber=phone, **overrides)
    session.add(user)
    await session.commit()
    return user


async def test_a_number_finds_its_account(
    service: UserService, async_session: AsyncSession
) -> None:
    await with_phone(async_session)

    assert (await service.get_active_by_phone("000000", PHONE)).username == "alice"


async def test_an_unregistered_number_is_refused(service: UserService) -> None:
    with pytest.raises(PhoneNotRegistered):
        await service.get_active_by_phone("000000", "13900139000")


async def test_a_number_does_not_cross_tenants(
    service: UserService, async_session: AsyncSession
) -> None:
    await with_phone(async_session)

    with pytest.raises(PhoneNotRegistered):
        await service.get_active_by_phone("000001", PHONE)


async def test_a_disabled_account_cannot_log_in_by_sms(
    service: UserService, async_session: AsyncSession
) -> None:
    """状态那道和密码登录共用，走哪条路进来都拦得住。"""
    await with_phone(async_session, status=Status.DISABLED)

    with pytest.raises(UserDisabled):
        await service.get_active_by_phone("000000", PHONE)


async def test_a_soft_deleted_account_cannot_log_in_by_sms(
    service: UserService, async_session: AsyncSession
) -> None:
    user = await with_phone(async_session)
    user.mark_deleted()
    await async_session.commit()

    with pytest.raises(PhoneNotRegistered):
        await service.get_active_by_phone("000000", PHONE)


async def test_a_registered_number_exists(
    service: UserService, async_session: AsyncSession
) -> None:
    await with_phone(async_session)

    assert await service.phone_exists("000000", PHONE) is True


async def test_an_unregistered_number_does_not_exist(service: UserService) -> None:
    assert await service.phone_exists("000000", "13900139000") is False


async def test_a_disabled_account_still_counts_as_having_a_number(
    service: UserService, async_session: AsyncSession
) -> None:
    """让他收到码、走到登录再被告知"账号已停用"，比发码这一步沉默地什么都不发好排查。"""
    await with_phone(async_session, status=Status.DISABLED)

    assert await service.phone_exists("000000", PHONE) is True


# --- 超管判定 -----------------------------------------------------------------


async def test_the_first_account_is_the_super_admin(
    service: UserService, async_session: AsyncSession
) -> None:
    async_session.add(make_user(username="admin", id=SUPER_ADMIN_ID))
    await async_session.commit()

    assert await service.is_super_admin(SUPER_ADMIN_ID) is True


async def test_any_other_account_is_not_the_super_admin(
    service: UserService, async_session: AsyncSession
) -> None:
    async_session.add(make_user(id=SUPER_ADMIN_ID + 1))
    await async_session.commit()

    assert await service.is_super_admin(SUPER_ADMIN_ID + 1) is False


async def test_a_vanished_account_is_not_the_super_admin(service: UserService) -> None:
    """会话还在但账号已经被删了。这里不抛：调用方问的是"要不要多给他看点东西"。"""
    assert await service.is_super_admin(SUPER_ADMIN_ID) is False


# --- 角色 ---------------------------------------------------------------------


async def test_an_account_reports_the_roles_it_wears(
    service: UserService, async_session: AsyncSession
) -> None:
    async_session.add(make_user(id=7))
    async_session.add_all([UserRole(user_id=7, role_id=1), UserRole(user_id=7, role_id=2)])
    await async_session.commit()

    assert sorted(await service.role_ids_of(7)) == [1, 2]


async def test_an_account_without_roles_reports_none(service: UserService) -> None:
    assert await service.role_ids_of(7) == []


# --- 导出分页 -----------------------------------------------------------------


async def test_export_hands_over_every_page(
    service: UserService, async_session: AsyncSession
) -> None:
    async_session.add_all([make_user(id=index, username=f"u{index}") for index in range(2, 7)])
    await async_session.commit()

    pages = [page async for page in service.iter_export_pages(_all_users(), size=2)]

    assert [len(page) for page in pages] == [2, 2, 1]


async def test_export_stops_instead_of_asking_for_a_page_past_the_end(
    service: UserService, async_session: AsyncSession
) -> None:
    async_session.add_all([make_user(id=index, username=f"u{index}") for index in range(2, 6)])
    await async_session.commit()

    pages = [page async for page in service.iter_export_pages(_all_users(), size=2)]

    assert [user.username for page in pages for user in page] == ["u2", "u3", "u4", "u5"]


async def test_exporting_an_empty_result_yields_nothing(service: UserService) -> None:
    pages = [page async for page in service.iter_export_pages(_all_users(), size=2)]

    assert pages == []


def _all_users() -> UserListFilter:
    return UserListFilter(page=PageWindow(current=1, size=10))
