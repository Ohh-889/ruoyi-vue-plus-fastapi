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

    assert await raw.get(f"{PREFIX}:sms:code:{PHONE}") == "123456"


async def test_the_code_expires(repository: SmsCodeRepository, raw: FakeAsyncRedis) -> None:
    await repository.save(PHONE, "123456")

    ttl = await raw.ttl(f"{PREFIX}:sms:code:{PHONE}")

    assert 0 < ttl <= TTL.total_seconds()


async def test_taking_a_code_removes_it(repository: SmsCodeRepository) -> None:
    await repository.save(PHONE, "123456")

    assert await repository.take(PHONE) == "123456"
    assert await repository.take(PHONE) is None


async def test_taking_a_code_that_was_never_saved_gives_none(
    repository: SmsCodeRepository,
) -> None:
    assert await repository.take(PHONE) is None


async def test_the_cooldown_is_taken_once(repository: SmsCodeRepository) -> None:
    assert await repository.start_cooldown(PHONE) is True
    assert await repository.start_cooldown(PHONE) is False


async def test_the_cooldown_expires(repository: SmsCodeRepository, raw: FakeAsyncRedis) -> None:
    await repository.start_cooldown(PHONE)

    ttl = await raw.ttl(f"{PREFIX}:sms:cooldown:{PHONE}")

    assert 0 < ttl <= RESEND_INTERVAL.total_seconds()


async def test_the_cooldown_key_is_not_the_code_key(
    repository: SmsCodeRepository, raw: FakeAsyncRedis
) -> None:
    """两个分开存：码被 take 走之后冷却还要继续拦重发，共用一个 key 就拦不住了。"""
    await repository.start_cooldown(PHONE)
    await repository.save(PHONE, "123456")

    await repository.take(PHONE)

    assert await repository.start_cooldown(PHONE) is False


async def test_the_sms_namespace_does_not_collide_with_the_email_one(
    repository: SmsCodeRepository, raw: FakeAsyncRedis
) -> None:
    """两个模块各占一个前缀。撞了的话，同一个人的邮箱码和短信码会互相覆盖。"""
    await repository.save(PHONE, "123456")

    assert await raw.keys(f"{PREFIX}:email:*") == []
