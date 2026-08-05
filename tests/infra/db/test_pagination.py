"""SQLAlchemy 通用分页器。"""

from collections.abc import AsyncIterator

import pytest
from sqlalchemy import String, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.pool import StaticPool

from app.core.pagination import PageWindow
from app.core.tenant import tenant_scope
from app.infra.db.pagination import paginate_scalars
from app.infra.db.scoping import install_tenant_scoping, uninstall_orm_scoping
from app.infra.db.tenant import TenantScoped


class Base(DeclarativeBase):
    pass


class Item(Base):
    __tablename__ = "pagination_item"

    id: Mapped[int] = mapped_column(primary_key=True)
    group: Mapped[str] = mapped_column(String(16))


class TenantItem(TenantScoped, Base):
    __tablename__ = "pagination_tenant_item"

    id: Mapped[int] = mapped_column(primary_key=True)


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSession(engine, expire_on_commit=False) as opened:
        opened.add_all(
            [
                Item(id=1, group="a"),
                Item(id=2, group="a"),
                Item(id=3, group="a"),
                Item(id=4, group="b"),
                TenantItem(id=1, tenant_id="000001"),
                TenantItem(id=2, tenant_id="000002"),
            ]
        )
        await opened.commit()
        yield opened

    await engine.dispose()


async def test_it_counts_the_filtered_query_and_applies_the_window(
    session: AsyncSession,
) -> None:
    statement = select(Item).where(Item.group == "a").order_by(Item.id)

    page = await paginate_scalars(session, statement, PageWindow(current=2, size=2))

    assert page.total == 3
    assert [item.id for item in page.records] == [3]


async def test_an_out_of_range_page_keeps_the_total(session: AsyncSession) -> None:
    page = await paginate_scalars(
        session,
        select(Item).order_by(Item.id),
        PageWindow(current=9, size=2),
    )

    assert page.total == 4
    assert page.records == []


async def test_an_empty_query_does_not_run_a_data_page(session: AsyncSession) -> None:
    page = await paginate_scalars(
        session,
        select(Item).where(Item.group == "missing"),
        PageWindow(current=1, size=10),
    )

    assert page.total == 0
    assert page.records == []


async def test_count_and_records_both_respect_tenant_scoping(session: AsyncSession) -> None:
    install_tenant_scoping()
    try:
        with tenant_scope("000001"):
            page = await paginate_scalars(
                session,
                select(TenantItem).order_by(TenantItem.id),
                PageWindow(current=1, size=10),
            )
    finally:
        uninstall_orm_scoping()

    assert page.total == 1
    assert [item.id for item in page.records] == [1]
