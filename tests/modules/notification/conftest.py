from collections.abc import AsyncIterator

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import StaticPool

from app.infra.db import Base
from app.modules.notification import models  # noqa: F401  建表要先注册进 metadata
from app.modules.notification.snowflake import SnowflakeGenerator, set_generator


@pytest.fixture
async def engine():
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    # 关掉 RETURNING，让 sqlite 的写入行为和 MySQL 一致：服务端默认值在 INSERT 之后不会
    # 跟着回来，用例得自己回读。开着的话这一整类问题在测试里全绿，一上 MySQL 就是
    # MissingGreenlet。理由同 tests/modules/role/conftest.py。
    engine.dialect.insert_returning = False
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest.fixture
async def session(engine) -> AsyncIterator[AsyncSession]:
    async with AsyncSession(engine, expire_on_commit=False) as opened:
        yield opened


@pytest.fixture(autouse=True)
def snowflake() -> None:
    """所有用例共用一个固定机器号的发号器，不碰 Redis。"""
    set_generator(SnowflakeGenerator(worker_id=1))
    yield
    set_generator(None)
