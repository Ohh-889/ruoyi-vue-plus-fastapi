"""自动拼接的行为：查询补租户条件，写入填租户和审计列。

模型建在这个文件里而不是借用业务模块的：这里要验的是"继承了 TenantScoped / AuditMixin 就
自动生效"，用真实模型会把业务表的索引和约束一起拖进来。
"""

from collections.abc import AsyncIterator, Iterator

import pytest
from sqlalchemy import String, func, select, text, update
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.core.tenant import cross_tenant, tenant_scope
from app.infra.db.dml import affected_rows
from app.infra.db.identity import Operator, operator_scope
from app.infra.db.mixins import AuditMixin
from app.infra.db.scoping import (
    install_audit_filling,
    install_tenant_scoping,
    uninstall_orm_scoping,
)
from app.infra.db.tenant import CrossTenantWrite, TenantScoped

TENANT = "000001"
OTHER = "000002"


class Base(DeclarativeBase):
    pass


class Thing(TenantScoped, AuditMixin, Base):
    __tablename__ = "scoping_thing"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(32))


@pytest.fixture
async def sessions() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine: AsyncEngine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(engine, expire_on_commit=False)
    # 种子数据在没有租户上下文时写入，两个租户各一行：有上下文时跨租户的写入会被拦下。
    async with factory() as session:
        session.add_all(
            [
                Thing(id=1, name="mine", tenant_id=TENANT),
                Thing(id=2, name="theirs", tenant_id=OTHER),
            ]
        )
        await session.commit()

    yield factory

    await engine.dispose()


@pytest.fixture
def scoping() -> Iterator[None]:
    install_tenant_scoping()
    install_audit_filling()

    yield

    uninstall_orm_scoping()


async def test_a_query_only_sees_the_current_tenant(
    sessions: async_sessionmaker[AsyncSession], scoping: None
) -> None:
    async with sessions() as session:
        with tenant_scope(TENANT):
            rows = (await session.execute(select(Thing))).scalars().all()

    assert [thing.name for thing in rows] == ["mine"]


async def test_counting_is_filtered_too(
    sessions: async_sessionmaker[AsyncSession], scoping: None
) -> None:
    """聚合查询里没有实体要加载，最容易以为漏过了过滤——它没有漏。"""
    async with sessions() as session:
        with tenant_scope(TENANT):
            total = await session.scalar(select(func.count()).select_from(Thing))

    assert total == 1


async def test_fetching_another_tenants_row_by_primary_key_finds_nothing(
    sessions: async_sessionmaker[AsyncSession], scoping: None
) -> None:
    async with sessions() as session:
        with tenant_scope(TENANT):
            found = await session.get(Thing, 2)

    assert found is None


async def test_an_update_cannot_reach_across_tenants(
    sessions: async_sessionmaker[AsyncSession], scoping: None
) -> None:
    async with sessions() as session:
        with tenant_scope(TENANT):
            result = await session.execute(update(Thing).values(name="touched"))
            await session.commit()

    assert affected_rows(result) == 1


async def test_a_query_without_a_tenant_context_sees_everything(
    sessions: async_sessionmaker[AsyncSession], scoping: None
) -> None:
    """没有租户上下文就不补条件，和 RuoYi 在租户 id 为空时忽略整张表一致。

    代价是漏挂认证依赖的端点看得见所有租户——挡住它的是接口上的 CurrentUserDep，不是这里。
    """
    async with sessions() as session:
        rows = (await session.execute(select(Thing))).scalars().all()

    assert len(rows) == 2


async def test_an_exempt_statement_crosses_tenants(
    sessions: async_sessionmaker[AsyncSession], scoping: None
) -> None:
    """平台级管理和对账走这个口子，不要去掉监听器。"""
    async with sessions() as session:
        with tenant_scope(TENANT):
            stmt = select(Thing).execution_options(skip_tenant_filter=True)
            rows = (await session.execute(stmt)).scalars().all()

    assert len(rows) == 2


async def test_a_cross_tenant_block_exempts_every_statement_in_it(
    sessions: async_sessionmaker[AsyncSession], scoping: None
) -> None:
    """一个用例里连着好几条跨租户查询时用它，省得逐条挂 execution_options 漏掉一条。"""
    async with sessions() as session:
        with tenant_scope(TENANT), cross_tenant():
            rows = (await session.execute(select(Thing))).scalars().all()
            total = await session.scalar(select(func.count()).select_from(Thing))

    assert len(rows) == 2
    assert total == 2


async def test_filtering_resumes_after_the_cross_tenant_block(
    sessions: async_sessionmaker[AsyncSession], scoping: None
) -> None:
    """块结束了还放行的话，同一个请求里后面每一条查询都在越权，而且不报错。"""
    async with sessions() as session:
        with tenant_scope(TENANT):
            with cross_tenant():
                await session.execute(select(Thing))

            rows = (await session.execute(select(Thing))).scalars().all()

    assert [thing.name for thing in rows] == ["mine"]


async def test_a_cross_tenant_block_still_refuses_to_write_for_another_tenant(
    sessions: async_sessionmaker[AsyncSession], scoping: None
) -> None:
    """只放开读。放开写等于给平台统计接口开了一条改别家数据的路。"""
    async with sessions() as session:
        with tenant_scope(TENANT), cross_tenant():
            session.add(Thing(id=3, name="smuggled", tenant_id=OTHER))

            with pytest.raises(CrossTenantWrite):
                await session.commit()


async def test_a_new_row_in_a_cross_tenant_block_belongs_to_the_current_tenant(
    sessions: async_sessionmaker[AsyncSession], scoping: None
) -> None:
    """块里查得到别家的数据，写出去的仍然是自己家的。"""
    async with sessions() as session:
        with tenant_scope(TENANT), cross_tenant():
            session.add(Thing(id=3, name="fresh"))
            await session.commit()
            created = await session.get(Thing, 3)

    assert created is not None
    assert created.tenant_id == TENANT


async def test_raw_sql_is_not_filtered(
    sessions: async_sessionmaker[AsyncSession], scoping: None
) -> None:
    """text() 绕开 ORM，条件补不上去。模块 docstring 声明了这条边界，这里钉住它。"""
    async with sessions() as session:
        with tenant_scope(TENANT):
            rows = (await session.execute(text("select id from scoping_thing"))).all()

    assert len(rows) == 2


async def test_a_new_row_takes_the_current_tenant(
    sessions: async_sessionmaker[AsyncSession], scoping: None
) -> None:
    async with sessions() as session:
        with tenant_scope(TENANT):
            session.add(Thing(id=3, name="fresh"))
            await session.commit()
            created = await session.get(Thing, 3)

    assert created is not None
    assert created.tenant_id == TENANT


async def test_creating_a_row_for_another_tenant_is_refused(
    sessions: async_sessionmaker[AsyncSession], scoping: None
) -> None:
    async with sessions() as session:
        with tenant_scope(TENANT):
            session.add(Thing(id=3, name="smuggled", tenant_id=OTHER))

            with pytest.raises(CrossTenantWrite):
                await session.commit()


async def test_moving_a_row_to_another_tenant_is_refused(
    sessions: async_sessionmaker[AsyncSession], scoping: None
) -> None:
    """改归属是数据搬家，不该混在业务用例里发生。"""
    async with sessions() as session:
        with tenant_scope(TENANT):
            thing = await session.get(Thing, 1)
            assert thing is not None
            thing.tenant_id = OTHER

            with pytest.raises(CrossTenantWrite):
                await session.commit()


async def test_a_new_row_records_who_created_it(
    sessions: async_sessionmaker[AsyncSession], scoping: None
) -> None:
    async with sessions() as session:
        with tenant_scope(TENANT), operator_scope(Operator(user_id=7, dept_id=3)):
            session.add(Thing(id=3, name="fresh"))
            await session.commit()
            created = await session.get(Thing, 3)

    assert created is not None
    assert (created.create_by, created.create_dept, created.update_by) == (7, 3, 7)


async def test_an_update_records_who_changed_it(
    sessions: async_sessionmaker[AsyncSession], scoping: None
) -> None:
    async with sessions() as session:
        with tenant_scope(TENANT), operator_scope(Operator(user_id=7)):
            thing = await session.get(Thing, 1)
            assert thing is not None
            thing.name = "renamed"
            await session.commit()

    assert thing.update_by == 7


async def test_an_explicit_creator_is_kept(
    sessions: async_sessionmaker[AsyncSession], scoping: None
) -> None:
    """数据导入要保留原始的创建人，覆盖掉就再也找不回来了。"""
    async with sessions() as session:
        with tenant_scope(TENANT), operator_scope(Operator(user_id=7)):
            session.add(Thing(id=3, name="imported", create_by=99))
            await session.commit()
            created = await session.get(Thing, 3)

    assert created is not None
    assert created.create_by == 99


async def test_without_an_operator_the_audit_columns_stay_empty(
    sessions: async_sessionmaker[AsyncSession], scoping: None
) -> None:
    """脚本和定时任务写进来的数据就是没有操作人，编一个假 id 会让审计记录说谎。"""
    async with sessions() as session:
        with tenant_scope(TENANT):
            session.add(Thing(id=3, name="by-a-script"))
            await session.commit()
            created = await session.get(Thing, 3)

    assert created is not None
    assert (created.create_by, created.update_by) == (None, None)


async def test_nothing_is_filtered_before_the_listeners_are_installed(
    sessions: async_sessionmaker[AsyncSession],
) -> None:
    """没装监听器就是老行为。import 这个模块本身不该有副作用。"""
    async with sessions() as session:
        with tenant_scope(TENANT):
            rows = (await session.execute(select(Thing))).scalars().all()

    assert len(rows) == 2
