"""redis 存储实现的测试：用 fakeredis，不依赖真实 redis 进程。"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import timedelta

import pytest
from fakeredis import FakeAsyncRedis, FakeServer

from app.modules.captcha.domain.value_objects import CaptchaCode
from app.modules.captcha.infrastructure.store import RedisCaptchaStore
from tests.infra.redis.conftest import PREFIX, FakePrefixedRedis

TTL = timedelta(minutes=2)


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
def store(redis: FakePrefixedRedis) -> RedisCaptchaStore:
    return RedisCaptchaStore(redis, ttl=TTL)


async def test_a_saved_answer_can_be_taken_back(store: RedisCaptchaStore) -> None:
    await store.save("abc", CaptchaCode("AB12"))

    code = await store.take("abc")

    assert code == CaptchaCode("AB12")


async def test_taking_an_answer_consumes_it(store: RedisCaptchaStore) -> None:
    # 回归测试：GETDEL 而不是 GET，同一张验证码不能被验第二次
    await store.save("abc", CaptchaCode("AB12"))

    assert await store.take("abc") is not None
    assert await store.take("abc") is None


async def test_taking_an_unknown_id_returns_none(store: RedisCaptchaStore) -> None:
    assert await store.take("never-saved") is None


async def test_the_answer_expires_on_its_own(
    store: RedisCaptchaStore, raw: FakeAsyncRedis
) -> None:
    # 过期由 redis 负责，不需要清理任务——所以必须确认 TTL 真的设上了
    await store.save("abc", CaptchaCode("AB12"))

    assert 0 < await raw.ttl(f"{PREFIX}:captcha:abc") <= TTL.total_seconds()


async def test_answers_live_under_their_own_namespace(
    store: RedisCaptchaStore, raw: FakeAsyncRedis
) -> None:
    # 全局前缀 + captcha 命名空间，运维才能单独看到/清掉这批 key
    await store.save("abc", CaptchaCode("AB12"))

    assert await raw.keys("*") == [f"{PREFIX}:captcha:abc"]
