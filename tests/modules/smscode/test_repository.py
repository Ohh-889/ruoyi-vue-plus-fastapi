"""key 的拼法、有效期、并发下的行为。断言真实落在 redis 上的东西。"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from fakeredis import FakeAsyncRedis, FakeServer

from app.modules.smscode.repository import SmsCodeRepository
from tests.infra.redis.conftest import PREFIX

from .conftest import PHONE, RESEND_INTERVAL, TTL


@pytest.fixture
async def raw(server: FakeServer) -> AsyncIterator[FakeAsyncRedis]:
    """连同一个 fakeredis 的裸客户端，用来断言真实的 key 和 TTL。"""
    client = FakeAsyncRedis(server=server, decode_responses=True)
    yield client
    await client.aclose()


async def test_the_code_lands_under_the_prefixed_namespace(
    repository: SmsCodeRepository, raw: FakeAsyncRedis
) -> None:
    await repository.save(PHONE, "123456")

    assert await raw.get(f"{PREFIX}:global:sms:code:{PHONE}") == "123456"


async def test_the_code_expires(repository: SmsCodeRepository, raw: FakeAsyncRedis) -> None:
    await repository.save(PHONE, "123456")

    ttl = await raw.ttl(f"{PREFIX}:global:sms:code:{PHONE}")

    assert 0 < ttl <= TTL.total_seconds()


async def test_peeking_leaves_the_code_in_place(repository: SmsCodeRepository) -> None:
    """读不作废，答错的人才能接着重输同一个码。"""
    await repository.save(PHONE, "123456")

    assert await repository.peek(PHONE) == "123456"
    assert await repository.peek(PHONE) == "123456"


async def test_peeking_a_code_that_was_never_saved_gives_none(
    repository: SmsCodeRepository,
) -> None:
    assert await repository.peek(PHONE) is None


async def test_consuming_removes_the_code(repository: SmsCodeRepository) -> None:
    await repository.save(PHONE, "123456")

    assert await repository.consume(PHONE) is True
    assert await repository.peek(PHONE) is None


async def test_only_the_first_consumer_gets_it(repository: SmsCodeRepository) -> None:
    """一次性就靠这个返回值：两个并发请求会双双 peek 到同一个答案，谁删到谁才算数。"""
    await repository.save(PHONE, "123456")

    assert await repository.consume(PHONE) is True
    assert await repository.consume(PHONE) is False


async def test_the_cooldown_is_taken_once(repository: SmsCodeRepository) -> None:
    assert await repository.start_cooldown(PHONE) is True
    assert await repository.start_cooldown(PHONE) is False


async def test_the_cooldown_expires(repository: SmsCodeRepository, raw: FakeAsyncRedis) -> None:
    await repository.start_cooldown(PHONE)

    ttl = await raw.ttl(f"{PREFIX}:global:sms:cooldown:{PHONE}")

    assert 0 < ttl <= RESEND_INTERVAL.total_seconds()


async def test_the_cooldown_key_is_not_the_code_key(
    repository: SmsCodeRepository, raw: FakeAsyncRedis
) -> None:
    """两个分开存：码被用掉之后冷却还要继续拦重发，共用一个 key 就拦不住了。"""
    await repository.start_cooldown(PHONE)
    await repository.save(PHONE, "123456")

    await repository.consume(PHONE)

    assert await repository.start_cooldown(PHONE) is False


async def test_the_sms_namespace_does_not_collide_with_the_email_one(
    repository: SmsCodeRepository, raw: FakeAsyncRedis
) -> None:
    """两个模块各占一个前缀。撞了的话，同一个人的邮箱码和短信码会互相覆盖。"""
    await repository.save(PHONE, "123456")

    assert await raw.keys(f"{PREFIX}:global:email:*") == []
