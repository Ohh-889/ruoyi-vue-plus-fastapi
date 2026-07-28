from collections.abc import AsyncIterator

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.infra.db import (
    get_session_factory,
    reset_session_factory,
    session_scope,
    set_engine,
)

from .conftest import Base, User


@pytest.fixture
async def async_engine() -> AsyncIterator[AsyncEngine]:
    """内存 sqlite 上的异步引擎。会话的提交行为要真的走一遍 SQL 才算验证过。"""
    reset_session_factory()
    # 同一个内存库要被多个连接看到，只能用共享缓存的具名库；默认的 ":memory:" 每条连接
    # 各拿一个空库，建完表的那条连接一还回去表就没了。
    created = create_async_engine("sqlite+aiosqlite:///file:t?mode=memory&cache=shared&uri=true")
    async with created.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    set_engine(created)

    yield created

    set_engine(None)
    reset_session_factory()
    await created.dispose()


async def test_factory_is_reused(async_engine: AsyncEngine) -> None:
    assert get_session_factory() is get_session_factory()


async def test_factory_is_rebuilt_when_the_engine_is_swapped(async_engine: AsyncEngine) -> None:
    """换引擎不重建工厂的话，会话还连着已经 dispose 掉的那个池子。"""
    first = get_session_factory()
    replacement = create_async_engine("sqlite+aiosqlite://")
    set_engine(replacement)

    assert get_session_factory() is not first
    await replacement.dispose()


async def test_session_scope_does_not_commit(async_engine: AsyncEngine) -> None:
    """事务边界在用例里，依赖不替它提交。"""
    async for session in session_scope():
        session.add(User(username="alice"))
        await session.flush()

    async with get_session_factory()() as check:
        assert (await check.scalars(select(User))).all() == []


async def test_committed_rows_survive_the_scope(async_engine: AsyncEngine) -> None:
    async for session in session_scope():
        session.add(User(username="bob"))
        await session.commit()

    async with get_session_factory()() as check:
        assert [user.username for user in (await check.scalars(select(User))).all()] == ["bob"]


async def test_attributes_stay_readable_after_commit(async_engine: AsyncEngine) -> None:
    """expire_on_commit 若为默认的 True，这里读 username 会触发隐式 IO 抛 MissingGreenlet。"""
    async for session in session_scope():
        user = User(username="carol")
        session.add(user)
        await session.commit()

        assert user.username == "carol"
