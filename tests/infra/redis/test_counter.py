from datetime import timedelta

import pytest
from fakeredis import FakeAsyncRedis

from app.infra.redis.counter import incr_with_ttl

from .conftest import PREFIX, FakePrefixedRedis

A_MINUTE = timedelta(minutes=1)


async def test_counter_starts_at_one(redis: FakePrefixedRedis) -> None:
    first = await incr_with_ttl("quota:user:1", ttl=A_MINUTE, client=redis)
    second = await incr_with_ttl("quota:user:1", ttl=A_MINUTE, client=redis)

    assert (first, second) == (1, 2)


async def test_counters_with_different_keys_are_independent(redis: FakePrefixedRedis) -> None:
    await incr_with_ttl("quota:user:1", ttl=A_MINUTE, client=redis)

    assert await incr_with_ttl("quota:user:2", ttl=A_MINUTE, client=redis) == 1


async def test_counter_lives_under_the_global_prefix(
    redis: FakePrefixedRedis, raw: FakeAsyncRedis
) -> None:
    await incr_with_ttl("quota:user:1", ttl=A_MINUTE, client=redis)

    assert await raw.get(f"{PREFIX}:quota:user:1") == "1"


async def test_ttl_is_set_together_with_the_very_first_increment(
    redis: FakePrefixedRedis, raw: FakeAsyncRedis
) -> None:
    """回归：自增和过期是一条命令。分两条发，中间挂掉就留下永不过期的计数器。"""
    await incr_with_ttl("quota:user:1", ttl=A_MINUTE, client=redis)

    assert await raw.ttl(f"{PREFIX}:quota:user:1") > 0


async def test_ttl_is_not_refreshed_by_default(
    redis: FakePrefixedRedis, raw: FakeAsyncRedis
) -> None:
    key = f"{PREFIX}:quota:user:1"
    await incr_with_ttl("quota:user:1", ttl=A_MINUTE, client=redis)
    await raw.pexpire(key, 5_000)

    await incr_with_ttl("quota:user:1", ttl=A_MINUTE, client=redis)

    assert await raw.pttl(key) <= 5_000


async def test_renew_pushes_the_ttl_back_on_every_increment(
    redis: FakePrefixedRedis, raw: FakeAsyncRedis
) -> None:
    """锁定要从最后一次动作起算，否则卡着窗口边缘就能一直试下去。"""
    key = f"{PREFIX}:lockout:alice"
    await incr_with_ttl("lockout:alice", ttl=A_MINUTE, renew=True, client=redis)
    await raw.pexpire(key, 5_000)

    await incr_with_ttl("lockout:alice", ttl=A_MINUTE, renew=True, client=redis)

    assert await raw.pttl(key) > 5_000


async def test_a_counter_left_without_ttl_gets_one_assigned(
    redis: FakePrefixedRedis, raw: FakeAsyncRedis
) -> None:
    """回归：手工建出来的同名 key 没有 TTL，不补上就会永远漏在 redis 里。"""
    key = f"{PREFIX}:quota:user:1"
    await raw.set(key, "7")

    value = await incr_with_ttl("quota:user:1", ttl=A_MINUTE, client=redis)

    assert value == 8
    assert await raw.ttl(key) > 0


async def test_no_ttl_means_the_counter_never_expires(
    redis: FakePrefixedRedis, raw: FakeAsyncRedis
) -> None:
    await incr_with_ttl("forever", ttl=None, client=redis)

    assert await raw.ttl(f"{PREFIX}:forever") == -1


async def test_empty_key_is_rejected(redis: FakePrefixedRedis) -> None:
    with pytest.raises(ValueError, match="key 不能为空"):
        await incr_with_ttl("", ttl=A_MINUTE, client=redis)
