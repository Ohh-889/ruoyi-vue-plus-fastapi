from collections.abc import AsyncIterator

import pytest
from fakeredis import FakeAsyncRedis, FakeServer

from app.infra.redis import PrefixedRedis

PREFIX = "skroc"


class FakePrefixedRedis(PrefixedRedis, FakeAsyncRedis):
    """把前缀逻辑挂到 fakeredis 上，测试不依赖真实 redis 进程。"""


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
    """连同一个 fakeredis server 的裸客户端，用来断言真实落库的 key。"""
    client = FakeAsyncRedis(server=server, decode_responses=True)
    yield client
    await client.aclose()
