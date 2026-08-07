"""操作日志的查询、批量删和清空。"""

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
from app.modules.operlog.exceptions import OperLogNotFound
from app.modules.operlog.listing import OperLogCriteria
from app.modules.operlog.models import OperLog
from app.modules.operlog.repository import OperLogRepository
from app.modules.operlog.service import OperLogService
from tests.modules.operlog.conftest import OPER_TIME, a_log, store

FIRST_PAGE = PageWindow(current=1, size=10)

OTHER_TENANT = "000001"


async def test_the_list_filters_on_every_condition(
    service: OperLogService, session: AsyncSession
) -> None:
    await store(
        session,
        a_log(1, title="用户管理", oper_name="admin", oper_ip="10.0.0.9", business_type=1),
        a_log(2, title="角色管理", oper_name="alice", oper_ip="192.168.1.7", business_type=3),
        a_log(3, title="用户管理", oper_name="bob", oper_ip="10.0.0.8", status=1),
    )

    everything = await service.list_oper_logs(OperLogCriteria(), FIRST_PAGE)
    assert [entry.id for entry in everything.records] == [3, 2, 1]
    by_title = await service.list_oper_logs(OperLogCriteria(title="用户"), FIRST_PAGE)
    assert [entry.id for entry in by_title.records] == [3, 1]
    by_name = await service.list_oper_logs(OperLogCriteria(oper_name="ali"), FIRST_PAGE)
    assert [entry.id for entry in by_name.records] == [2]
    by_ip = await service.list_oper_logs(OperLogCriteria(oper_ip="10.0.0."), FIRST_PAGE)
    assert [entry.id for entry in by_ip.records] == [3, 1]
    by_type = await service.list_oper_logs(OperLogCriteria(business_type=3), FIRST_PAGE)
    assert [entry.id for entry in by_type.records] == [2]
    failures = await service.list_oper_logs(OperLogCriteria(status=1), FIRST_PAGE)
    assert [entry.id for entry in failures.records] == [3]


async def test_the_other_business_type_is_a_real_filter(
    service: OperLogService, session: AsyncSession
) -> None:
    """RuoYi 那边 `businessType > 0` 才拼条件，选"其它"筛出来的是全部日志。"""
    await store(session, a_log(1, business_type=0), a_log(2, business_type=1))

    page = await service.list_oper_logs(OperLogCriteria(business_type=0), FIRST_PAGE)

    assert [entry.id for entry in page.records] == [1]


async def test_the_list_can_be_filtered_by_several_business_types(
    service: OperLogService, session: AsyncSession
) -> None:
    await store(
        session, a_log(1, business_type=1), a_log(2, business_type=2), a_log(3, business_type=3)
    )

    page = await service.list_oper_logs(OperLogCriteria(business_types=(1, 3)), FIRST_PAGE)

    assert [entry.id for entry in page.records] == [3, 1]


async def test_the_list_filters_on_the_operation_time_range(
    service: OperLogService, session: AsyncSession
) -> None:
    """区间是闭的，两端都算在内。"""
    await store(
        session,
        a_log(1, oper_time=datetime(2026, 8, 4, 23, 59, 59)),
        a_log(2, oper_time=datetime(2026, 8, 5, 0, 0, 0)),
        a_log(3, oper_time=datetime(2026, 8, 5, 23, 59, 59)),
    )

    criteria = OperLogCriteria(
        oper_from=datetime(2026, 8, 5, 0, 0, 0), oper_to=datetime(2026, 8, 5, 23, 59, 59)
    )
    page = await service.list_oper_logs(criteria, FIRST_PAGE)

    assert [entry.id for entry in page.records] == [3, 2]


async def test_only_one_end_of_the_time_range_filters_nothing(
    service: OperLogService, session: AsyncSession
) -> None:
    """和 RuoYi 一致：开始、结束时间要同时给才拼 between。"""
    await store(session, a_log(1, oper_time=datetime(2026, 1, 1, 0, 0, 0)))

    page = await service.list_oper_logs(
        OperLogCriteria(oper_from=datetime(2026, 8, 1, 0, 0, 0)), FIRST_PAGE
    )

    assert [entry.id for entry in page.records] == [1]


async def test_the_list_sorts_on_the_column_the_front_end_asks_for(
    service: OperLogService, session: AsyncSession
) -> None:
    await store(session, a_log(1, cost_time=90), a_log(2, cost_time=10))

    criteria = OperLogCriteria(sort=(SortItem(field="costTime", direction=SortDirection.ASC),))
    page = await service.list_oper_logs(criteria, FIRST_PAGE)

    # 默认按主键倒序（2 在前），指定排序之后按耗时升序
    assert [entry.id for entry in page.records] == [2, 1]


async def test_logs_sharing_a_sort_value_keep_a_stable_order(
    service: OperLogService, session: AsyncSession
) -> None:
    """同一秒里的几十条日志 oper_time 一样，没有兜底列的话翻页时会重复或者漏。"""
    await store(session, *(a_log(index, oper_time=OPER_TIME) for index in range(1, 4)))

    criteria = OperLogCriteria(sort=(SortItem(field="operTime", direction=SortDirection.DESC),))
    page = await service.list_oper_logs(criteria, FIRST_PAGE)

    assert [entry.id for entry in page.records] == [3, 2, 1]


async def test_the_list_counts_every_match_but_returns_one_page(
    service: OperLogService, session: AsyncSession
) -> None:
    await store(session, *(a_log(index) for index in range(1, 6)))

    page = await service.list_oper_logs(OperLogCriteria(), PageWindow(current=2, size=2))

    assert page.total == 5
    assert [entry.id for entry in page.records] == [3, 2]


async def test_the_view_carries_what_the_row_stored(
    service: OperLogService, session: AsyncSession
) -> None:
    await store(session, a_log(1, title="用户管理", business_type=3, status=1))

    entry = (await service.list_oper_logs(OperLogCriteria(), FIRST_PAGE)).records[0]

    assert (entry.title, entry.business_type, entry.status) == ("用户管理", 3, 1)
    assert (entry.oper_name, entry.oper_ip, entry.oper_time) == ("admin", "10.0.0.9", OPER_TIME)


async def test_a_batch_delete_removes_them_all(
    service: OperLogService, session: AsyncSession
) -> None:
    await store(session, a_log(1), a_log(2), a_log(3))

    await service.delete([1, 3])

    assert list((await session.scalars(select(OperLog.id))).all()) == [2]


async def test_one_missing_id_stops_the_whole_batch(
    service: OperLogService, session: AsyncSession
) -> None:
    """勾中的日志已经不在库里，说明这一页的数据过期了。"""
    await store(session, a_log(1), a_log(2))

    with pytest.raises(OperLogNotFound):
        await service.delete([1, 404])

    assert list((await session.scalars(select(OperLog.id))).all()) == [1, 2]


async def test_cleaning_empties_the_table(service: OperLogService, session: AsyncSession) -> None:
    await store(session, a_log(1), a_log(2))

    await service.clean()

    assert list((await session.scalars(select(OperLog.id))).all()) == []


# --- 清空只清自己那一份 ---------------------------------------------------------


@pytest.fixture
async def two_tenants_session() -> AsyncIterator[AsyncSession]:
    """两个租户各一条日志。种子在没有租户上下文时写入，那时一个条件都不补。"""
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSession(engine, expire_on_commit=False) as opened:
        await store(opened, a_log(1), a_log(2, tenant_id=OTHER_TENANT))
        yield opened

    await engine.dispose()


@pytest.fixture
def scoping() -> Iterator[None]:
    install_tenant_scoping()

    yield

    # 监听器挂在 Session 类上是全进程生效的，不卸干净别的用例也开始被补条件
    uninstall_orm_scoping()


async def test_cleaning_leaves_the_other_tenants_logs_alone(
    two_tenants_session: AsyncSession, scoping: None
) -> None:
    """清空是一条不带 where 的 DELETE，租户条件全靠监听器补上——漏了就是清光全平台的日志。"""
    service = OperLogService(two_tenants_session, OperLogRepository(two_tenants_session))

    with tenant_scope(OTHER_TENANT):
        await service.clean()

    remaining = (
        await two_tenants_session.execute(
            select(OperLog.id).execution_options(skip_tenant_filter=True)
        )
    ).scalars()
    assert list(remaining.all()) == [1]


# --- 导出分页 -----------------------------------------------------------------


async def test_export_hands_over_every_page(service: OperLogService, session: AsyncSession) -> None:
    await store(session, *(a_log(index) for index in range(1, 6)))

    pages = [page async for page in service.iter_export_pages(OperLogCriteria(), size=2)]

    assert [len(page) for page in pages] == [2, 2, 1]
    assert [entry.id for page in pages for entry in page] == [5, 4, 3, 2, 1]


async def test_exporting_an_empty_result_yields_nothing(service: OperLogService) -> None:
    pages = [page async for page in service.iter_export_pages(OperLogCriteria(), size=2)]

    assert pages == []


async def test_export_carries_the_filters_through(
    service: OperLogService, session: AsyncSession
) -> None:
    await store(session, a_log(1, title="用户管理"), a_log(2, title="角色管理"))

    pages = [
        page async for page in service.iter_export_pages(OperLogCriteria(title="角色"), size=2)
    ]

    assert [entry.title for page in pages for entry in page] == ["角色管理"]
