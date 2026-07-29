"""key 的拼法、有效期、并发下的行为。断言真实落在 redis 上的东西。"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from fakeredis import FakeAsyncRedis, FakeServer

from app.modules.emailcode.repository import EmailCodeRepository
from tests.infra.redis.conftest import PREFIX

from .conftest import EMAIL, RESEND_INTERVAL, TTL


@pytest.fixture
async def raw(server: FakeServer) -> AsyncIterator[FakeAsyncRedis]:
    """连同一个 fakeredis 的裸客户端，用来断言真实的 key 和 TTL。"""
    client = FakeAsyncRedis(server=server, decode_responses=True)
    yield client
    await client.aclose()


async def test_the_code_lands_under_the_prefixed_namespace(
    repository: EmailCodeRepository, raw: FakeAsyncRedis
) -> None:
    await repository.save(EMAIL, "123456")

    assert await raw.get(f"{PREFIX}:email:code:{EMAIL}") == "123456"


async def test_the_code_expires(repository: EmailCodeRepository, raw: FakeAsyncRedis) -> None:
    await repository.save(EMAIL, "123456")

    ttl = await raw.ttl(f"{PREFIX}:email:code:{EMAIL}")

    assert 0 < ttl <= TTL.total_seconds()


async def test_taking_a_code_removes_it(repository: EmailCodeRepository) -> None:
    await repository.save(EMAIL, "123456")

    assert await repository.take(EMAIL) == "123456"
    assert await repository.take(EMAIL) is None


async def test_taking_a_code_that_was_never_saved_gives_none(
    repository: EmailCodeRepository,
) -> None:
    assert await repository.take(EMAIL) is None


async def test_the_cooldown_is_taken_once(repository: EmailCodeRepository) -> None:
    assert await repository.start_cooldown(EMAIL) is True
    assert await repository.start_cooldown(EMAIL) is False


async def test_the_cooldown_expires(repository: EmailCodeRepository, raw: FakeAsyncRedis) -> None:
    await repository.start_cooldown(EMAIL)

    ttl = await raw.ttl(f"{PREFIX}:email:cooldown:{EMAIL}")

    assert 0 < ttl <= RESEND_INTERVAL.total_seconds()


async def test_the_cooldown_key_is_not_the_code_key(
    repository: EmailCodeRepository, raw: FakeAsyncRedis
) -> None:
    """两个分开存：码被 take 走之后冷却还要继续拦重发，共用一个 key 就拦不住了。"""
    await repository.start_cooldown(EMAIL)
    await repository.save(EMAIL, "123456")

    await repository.take(EMAIL)

    assert await repository.start_cooldown(EMAIL) is False
