"""登录日志的查询、批量删和清空。写入那一路跟着 auth 的登录测试跑。"""

from collections.abc import AsyncIterator, Iterator
from datetime import datetime

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.pagination import PageWindow, SortDirection, SortItem
from app.core.tenant import tenant_scope
from app.infra.db import Base
from app.infra.db.scoping import install_tenant_scoping, uninstall_orm_scoping
from app.modules.logininfor.constants import LoginStatus
from app.modules.logininfor.exceptions import LoginInfoNotFound
from app.modules.logininfor.listing import LoginInfoCriteria
from app.modules.logininfor.models import LoginInfo
from app.modules.logininfor.repository import LoginInfoRepository
from app.modules.logininfor.service import LoginInfoService
from tests.modules.logininfor.conftest import LOGIN_TIME, a_login, store

FIRST_PAGE = PageWindow(current=1, size=10)

OTHER_TENANT = "000001"


async def test_the_list_filters_on_every_condition(
    service: LoginInfoService, session: AsyncSession
) -> None:
    await store(
        session,
        a_login(1, user_name="admin", ipaddr="10.0.0.9"),
        a_login(2, user_name="alice", ipaddr="192.168.1.7"),
        a_login(3, user_name="bob", ipaddr="10.0.0.8", status=LoginStatus.FAIL),
    )

    everything = await service.list_logins(LoginInfoCriteria(), FIRST_PAGE)
    assert [entry.id for entry in everything.records] == [3, 2, 1]
    by_name = await service.list_logins(LoginInfoCriteria(user_name="ali"), FIRST_PAGE)
    assert [entry.id for entry in by_name.records] == [2]
    by_ip = await service.list_logins(LoginInfoCriteria(ipaddr="10.0.0."), FIRST_PAGE)
    assert [entry.id for entry in by_ip.records] == [3, 1]
    failures = await service.list_logins(LoginInfoCriteria(status=LoginStatus.FAIL), FIRST_PAGE)
    assert [entry.id for entry in failures.records] == [3]


async def test_the_account_filter_is_a_prefix_search_not_an_exact_match(
    service: LoginInfoService, session: AsyncSession
) -> None:
    """查"所有以 admin 开头的尝试"正是排查爆破时要做的事。"""
    await store(session, a_login(1, user_name="admin"), a_login(2, user_name="admin2"))

    page = await service.list_logins(LoginInfoCriteria(user_name="admin"), FIRST_PAGE)

    assert [entry.id for entry in page.records] == [2, 1]


async def test_the_list_filters_on_the_login_time_range(
    service: LoginInfoService, session: AsyncSession
) -> None:
    """区间是闭的，两端都算在内。"""
    await store(
        session,
        a_login(1, login_time=datetime(2026, 8, 4, 23, 59, 59)),
        a_login(2, login_time=datetime(2026, 8, 5, 0, 0, 0)),
        a_login(3, login_time=datetime(2026, 8, 5, 23, 59, 59)),
    )

    criteria = LoginInfoCriteria(
        logged_from=datetime(2026, 8, 5, 0, 0, 0), logged_to=datetime(2026, 8, 5, 23, 59, 59)
    )
    page = await service.list_logins(criteria, FIRST_PAGE)

    assert [entry.id for entry in page.records] == [3, 2]


async def test_only_one_end_of_the_time_range_filters_nothing(
    service: LoginInfoService, session: AsyncSession
) -> None:
    """和 RuoYi 一致：开始、结束时间要同时给才拼 between。"""
    await store(session, a_login(1, login_time=datetime(2026, 1, 1, 0, 0, 0)))

    page = await service.list_logins(
        LoginInfoCriteria(logged_from=datetime(2026, 8, 1, 0, 0, 0)), FIRST_PAGE
    )

    assert [entry.id for entry in page.records] == [1]


async def test_the_list_sorts_on_the_column_the_front_end_asks_for(
    service: LoginInfoService, session: AsyncSession
) -> None:
    await store(session, a_login(1, user_name="zoe"), a_login(2, user_name="alice"))

    criteria = LoginInfoCriteria(sort=(SortItem(field="userName", direction=SortDirection.ASC),))
    page = await service.list_logins(criteria, FIRST_PAGE)

    # 默认按主键倒序（2 在前），指定排序之后按账号名升序
    assert [entry.id for entry in page.records] == [2, 1]


async def test_rows_sharing_a_sort_value_keep_a_stable_order(
    service: LoginInfoService, session: AsyncSession
) -> None:
    """一批脚本请求的 login_time 常常落在同一秒，没有兜底列的话翻页时会重复或者漏。"""
    await store(session, *(a_login(index, login_time=LOGIN_TIME) for index in range(1, 4)))

    criteria = LoginInfoCriteria(sort=(SortItem(field="loginTime", direction=SortDirection.DESC),))
    page = await service.list_logins(criteria, FIRST_PAGE)

    assert [entry.id for entry in page.records] == [3, 2, 1]


async def test_the_list_counts_every_match_but_returns_one_page(
    service: LoginInfoService, session: AsyncSession
) -> None:
    await store(session, *(a_login(index) for index in range(1, 6)))

    page = await service.list_logins(LoginInfoCriteria(), PageWindow(current=2, size=2))

    assert page.total == 5
    assert [entry.id for entry in page.records] == [3, 2]


async def test_the_view_carries_what_the_row_stored(
    service: LoginInfoService, session: AsyncSession
) -> None:
    await store(session, a_login(1, user_name="alice", status=LoginStatus.FAIL, msg="密码错误"))

    entry = (await service.list_logins(LoginInfoCriteria(), FIRST_PAGE)).records[0]

    assert (entry.user_name, entry.status, entry.msg) == ("alice", LoginStatus.FAIL, "密码错误")
    assert (entry.ipaddr, entry.login_location, entry.login_time) == (
        "10.0.0.9",
        "内网IP",
        LOGIN_TIME,
    )
    assert (entry.browser, entry.os, entry.client_key) == ("Chrome", "macOS", "pc")


async def test_a_batch_delete_removes_them_all(
    service: LoginInfoService, session: AsyncSession
) -> None:
    await store(session, a_login(1), a_login(2), a_login(3))

    await service.delete([1, 3])

    assert list((await session.scalars(select(LoginInfo.id))).all()) == [2]


async def test_one_missing_id_stops_the_whole_batch(
    service: LoginInfoService, session: AsyncSession
) -> None:
    """勾中的记录已经不在库里，说明这一页的数据过期了。"""
    await store(session, a_login(1), a_login(2))

    with pytest.raises(LoginInfoNotFound):
        await service.delete([1, 404])

    assert list((await session.scalars(select(LoginInfo.id))).all()) == [1, 2]


async def test_cleaning_empties_the_table(service: LoginInfoService, session: AsyncSession) -> None:
    await store(session, a_login(1), a_login(2))

    await service.clean()

    assert list((await session.scalars(select(LoginInfo.id))).all()) == []


# --- 清空只清自己那一份 ---------------------------------------------------------


@pytest.fixture
async def two_tenants_session() -> AsyncIterator[AsyncSession]:
    """两个租户各一条记录。种子在没有租户上下文时写入，那时一个条件都不补。"""
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSession(engine, expire_on_commit=False) as opened:
        await store(opened, a_login(1), a_login(2, tenant_id=OTHER_TENANT))
        yield opened

    await engine.dispose()


@pytest.fixture
def scoping() -> Iterator[None]:
    install_tenant_scoping()

    yield

    # 监听器挂在 Session 类上是全进程生效的，不卸干净别的用例也开始被补条件
    uninstall_orm_scoping()


async def test_cleaning_leaves_the_other_tenants_records_alone(
    two_tenants_session: AsyncSession, scoping: None
) -> None:
    """清空是一条不带 where 的 DELETE，租户条件全靠监听器补上——漏了就是清光全平台的记录。"""
    service = LoginInfoService(two_tenants_session, LoginInfoRepository(two_tenants_session))

    with tenant_scope(OTHER_TENANT):
        await service.clean()

    remaining = (
        await two_tenants_session.execute(
            select(LoginInfo.id).execution_options(skip_tenant_filter=True)
        )
    ).scalars()
    assert list(remaining.all()) == [1]
