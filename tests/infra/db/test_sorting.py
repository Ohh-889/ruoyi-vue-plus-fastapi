"""SQLAlchemy 通用排序拼装。

用例都跑真实的 sqlite，断言的是取出来的行序而不是 SQL 文本：这里要守的是"翻页不重不漏"，
SQL 长什么样不重要。数据里故意让 `group` 有并列值，兜底列失效时用例才会红。
"""

from collections.abc import AsyncIterator

import pytest
from sqlalchemy import Select, String, select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.pool import StaticPool

from app.core.pagination import SortDirection, SortItem
from app.infra.db.sorting import apply_sort


class Base(DeclarativeBase):
    pass


class Item(Base):
    __tablename__ = "sorting_item"

    id: Mapped[int] = mapped_column(primary_key=True)
    group: Mapped[str] = mapped_column(String(16))


_COLUMNS = {"itemId": Item.id, "group": Item.group}


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSession(engine, expire_on_commit=False) as opened:
        opened.add_all(
            [
                Item(id=1, group="b"),
                Item(id=2, group="a"),
                Item(id=3, group="b"),
                Item(id=4, group="a"),
            ]
        )
        await opened.commit()
        yield opened

    await engine.dispose()


async def _ids(session: AsyncSession, stmt: Select[tuple[Item]]) -> list[int]:
    return [item.id for item in (await session.scalars(stmt)).all()]


async def test_no_sort_request_falls_back_to_the_default_then_the_key(
    session: AsyncSession,
) -> None:
    stmt = apply_sort(
        select(Item), (), columns=_COLUMNS, tiebreak_field="itemId", default=(Item.group,)
    )

    assert await _ids(session, stmt) == [2, 4, 1, 3]


async def test_no_sort_request_and_no_default_orders_by_the_key(session: AsyncSession) -> None:
    stmt = apply_sort(select(Item), (), columns=_COLUMNS, tiebreak_field="itemId")

    assert await _ids(session, stmt) == [1, 2, 3, 4]


async def test_tied_rows_keep_a_stable_order_through_the_key(session: AsyncSession) -> None:
    sort = (SortItem(field="group", direction=SortDirection.DESC),)

    stmt = apply_sort(select(Item), sort, columns=_COLUMNS, tiebreak_field="itemId")

    assert await _ids(session, stmt) == [1, 3, 2, 4]


async def test_the_key_is_not_appended_twice_when_the_frontend_already_sorts_by_it(
    session: AsyncSession,
) -> None:
    sort = (SortItem(field="itemId", direction=SortDirection.DESC),)

    stmt = apply_sort(select(Item), sort, columns=_COLUMNS, tiebreak_field="itemId")

    assert await _ids(session, stmt) == [4, 3, 2, 1]


async def test_the_fallback_key_can_run_descending(session: AsyncSession) -> None:
    sort = (SortItem(field="group", direction=SortDirection.ASC),)

    stmt = apply_sort(
        select(Item),
        sort,
        columns=_COLUMNS,
        tiebreak_field="itemId",
        tiebreak_direction=SortDirection.DESC,
    )

    assert await _ids(session, stmt) == [4, 2, 3, 1]


def test_a_field_outside_the_whitelist_fails_loudly() -> None:
    sort = (SortItem(field="password", direction=SortDirection.ASC),)

    with pytest.raises(KeyError):
        apply_sort(select(Item), sort, columns=_COLUMNS, tiebreak_field="itemId")
