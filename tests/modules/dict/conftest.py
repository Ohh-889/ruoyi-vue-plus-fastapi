"""字典模块测试用的 fixture 和构造函数。

缓存接的是 fakeredis 而不是替身：命中、失效、以及"空列表也缓存"这几条都是靠真的进出 redis
才成立的，换成 dict 顶替等于把要测的东西测掉了。
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from fakeredis import FakeAsyncRedis, FakeServer
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.tenant import DEFAULT_TENANT_ID
from app.infra.db import Base
from app.modules.dict.cache import DictCache
from app.modules.dict.constants import YesNo
from app.modules.dict.models import DictData, DictType
from app.modules.dict.repository import DictDataRepository, DictTypeRepository
from app.modules.dict.service import DictDataService, DictTypeService
from tests.infra.redis.conftest import PREFIX, FakePrefixedRedis


@pytest.fixture
def server() -> FakeServer:
    return FakeServer()


@pytest.fixture
async def redis(server: FakeServer) -> AsyncIterator[FakePrefixedRedis]:
    client = FakePrefixedRedis(server=server, key_prefix=PREFIX, decode_responses=True)
    yield client
    await client.aclose()


@pytest.fixture
async def raw(server: FakeServer) -> AsyncIterator[FakeAsyncRedis]:
    """连同一个 fakeredis 的裸客户端，用来断言真实落库的 key。"""
    client = FakeAsyncRedis(server=server, decode_responses=True)
    yield client
    await client.aclose()


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    # 关掉 RETURNING，让 sqlite 的写入行为和 MySQL 一致：服务端默认值（created_at）在 INSERT
    # 之后不会跟着回来，用例得自己回读。开着的话这一整类问题在测试里全绿，一上 MySQL 就是
    # MissingGreenlet。
    engine.dialect.insert_returning = False
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSession(engine, expire_on_commit=False) as opened:
        yield opened

    await engine.dispose()


@pytest.fixture
def cache(redis: FakePrefixedRedis) -> DictCache:
    return DictCache(redis)


@pytest.fixture
def types(session: AsyncSession, cache: DictCache) -> DictTypeService:
    return DictTypeService(session, DictTypeRepository(session), DictDataRepository(session), cache)


@pytest.fixture
def data(session: AsyncSession, cache: DictCache) -> DictDataService:
    return DictDataService(session, DictDataRepository(session), DictTypeRepository(session), cache)


def a_type(
    dict_id: int,
    *,
    dict_name: str = "系统开关",
    dict_type: str = "sys_normal_disable",
    remark: str | None = None,
) -> DictType:
    return DictType(
        id=dict_id,
        tenant_id=DEFAULT_TENANT_ID,
        dict_name=dict_name,
        dict_type=dict_type,
        remark=remark,
    )


def a_data(
    dict_code: int,
    *,
    dict_type: str = "sys_normal_disable",
    dict_label: str = "正常",
    dict_value: str = "0",
    dict_sort: int = 1,
    css_class: str | None = None,
    list_class: str | None = "primary",
    is_default: YesNo = YesNo.NO,
    remark: str | None = None,
) -> DictData:
    return DictData(
        id=dict_code,
        tenant_id=DEFAULT_TENANT_ID,
        dict_type=dict_type,
        dict_label=dict_label,
        dict_value=dict_value,
        dict_sort=dict_sort,
        css_class=css_class,
        list_class=list_class,
        is_default=is_default,
        remark=remark,
    )


async def store(session: AsyncSession, *rows: object) -> None:
    session.add_all(rows)
    await session.commit()
