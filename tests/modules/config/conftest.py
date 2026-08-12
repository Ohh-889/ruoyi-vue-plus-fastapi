"""参数配置模块测试用的 fixture 和构造函数。

缓存接的是 fakeredis 而不是替身：命中、失效、以及"没配过的键名也缓存"这几条都是靠真的进出
redis 才成立的，换成 dict 顶替等于把要测的东西测掉了。
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from fakeredis import FakeAsyncRedis, FakeServer
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.tenant import DEFAULT_TENANT_ID, get_current_tenant_id
from app.infra.db import Base
from app.modules.config.cache import ConfigCache
from app.modules.config.constants import ConfigType
from app.modules.config.models import Config
from app.modules.config.repository import ConfigRepository
from app.modules.config.service import ConfigService
from tests.infra.redis.conftest import PREFIX, FakePrefixedRedis


class FakeConfigService(ConfigService):
    """参数配置的替身，给读参数的那些模块（auth、user）用：值放内存，不要会话也不要 redis。

    继承是为了让 `flag_of` 那半仍然走真的实现——"什么值算开"只有一份，替身跟着改不动。父类
    的 `__init__` 不调，会话、仓储和缓存一个都用不上。
    """

    def __init__(self, values: dict[str, str] | None = None) -> None:
        self.values = dict(values or {})
        # 每次读发生在哪个租户上下文里。登录之前的路径要自己 tenant_scope，漏了这里记到 None
        self.read_tenants: list[str | None] = []

    async def value_of(self, config_key: str, *, default: str = "") -> str:
        self.read_tenants.append(get_current_tenant_id())
        return self.values.get(config_key) or default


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
def cache(redis: FakePrefixedRedis) -> ConfigCache:
    return ConfigCache(redis)


@pytest.fixture
def service(session: AsyncSession, cache: ConfigCache) -> ConfigService:
    return ConfigService(session, ConfigRepository(session), cache)


def a_config(
    config_id: int,
    *,
    config_name: str = "账号初始密码",
    config_key: str = "sys.user.initPassword",
    config_value: str = "123456",
    config_type: ConfigType = ConfigType.CUSTOM,
    remark: str | None = None,
) -> Config:
    return Config(
        id=config_id,
        tenant_id=DEFAULT_TENANT_ID,
        config_name=config_name,
        config_key=config_key,
        config_value=config_value,
        config_type=config_type,
        remark=remark,
    )


async def store(session: AsyncSession, *rows: object) -> None:
    session.add_all(rows)
    await session.commit()
