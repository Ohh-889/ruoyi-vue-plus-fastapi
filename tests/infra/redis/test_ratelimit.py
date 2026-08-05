from datetime import timedelta

import pytest
from fakeredis import FakeAsyncRedis

from app.infra.redis.ratelimit import check_rate_limit

from .conftest import PREFIX, FakePrefixedRedis

A_MINUTE = timedelta(minutes=1)
IP = "10.0.0.1"


async def test_requests_within_the_limit_are_allowed(redis: FakePrefixedRedis) -> None:
    for _ in range(3):
        decision = await check_rate_limit("login", IP, limit=3, window=A_MINUTE, client=redis)

        assert decision.allowed


async def test_the_request_after_the_limit_is_rejected(redis: FakePrefixedRedis) -> None:
    for _ in range(3):
        await check_rate_limit("login", IP, limit=3, window=A_MINUTE, client=redis)

    decision = await check_rate_limit("login", IP, limit=3, window=A_MINUTE, client=redis)

    assert not decision.allowed


async def test_remaining_counts_down_to_zero(redis: FakePrefixedRedis) -> None:
    first = await check_rate_limit("login", IP, limit=2, window=A_MINUTE, client=redis)
    second = await check_rate_limit("login", IP, limit=2, window=A_MINUTE, client=redis)

    assert (first.remaining, second.remaining) == (1, 0)


async def test_different_identifiers_have_their_own_budget(redis: FakePrefixedRedis) -> None:
    await check_rate_limit("login", IP, limit=1, window=A_MINUTE, client=redis)

    decision = await check_rate_limit("login", "10.0.0.2", limit=1, window=A_MINUTE, client=redis)

    assert decision.allowed


async def test_different_actions_have_their_own_budget(redis: FakePrefixedRedis) -> None:
    await check_rate_limit("login", IP, limit=1, window=A_MINUTE, client=redis)

    decision = await check_rate_limit("register", IP, limit=1, window=A_MINUTE, client=redis)

    assert decision.allowed


async def test_a_rejected_request_reports_how_long_the_window_still_has(
    redis: FakePrefixedRedis,
) -> None:
    await check_rate_limit("login", IP, limit=1, window=A_MINUTE, client=redis)

    decision = await check_rate_limit("login", IP, limit=1, window=A_MINUTE, client=redis)

    assert 0 < decision.retry_after <= 60


async def test_an_allowed_request_reports_no_wait(redis: FakePrefixedRedis) -> None:
    decision = await check_rate_limit("login", IP, limit=1, window=A_MINUTE, client=redis)

    assert decision.retry_after == 0


async def test_the_window_never_reports_zero_seconds_left(
    redis: FakePrefixedRedis, raw: FakeAsyncRedis
) -> None:
    """回归：不足一秒时向上取整。回 0 等于告诉客户端立刻重试，它会马上再撞一次。"""
    await check_rate_limit("login", IP, limit=1, window=A_MINUTE, client=redis)
    await raw.pexpire(f"{PREFIX}:global:rate:login:{IP}", 200)

    decision = await check_rate_limit("login", IP, limit=1, window=A_MINUTE, client=redis)

    assert decision.retry_after == 1


async def test_the_counter_expires_with_the_window(
    redis: FakePrefixedRedis, raw: FakeAsyncRedis
) -> None:
    """窗口靠计数器自己过期翻页，没有定时任务清零。"""
    await check_rate_limit("login", IP, limit=1, window=A_MINUTE, client=redis)

    assert 0 < await raw.ttl(f"{PREFIX}:global:rate:login:{IP}") <= 60


async def test_the_window_does_not_slide_while_being_hammered(
    redis: FakePrefixedRedis, raw: FakeAsyncRedis
) -> None:
    """固定窗口：被打满也不续期，否则持续打满的客户端永远等不到窗口翻页。"""
    key = f"{PREFIX}:global:rate:login:{IP}"
    await check_rate_limit("login", IP, limit=1, window=A_MINUTE, client=redis)
    await raw.pexpire(key, 5_000)

    await check_rate_limit("login", IP, limit=1, window=A_MINUTE, client=redis)

    assert await raw.pttl(key) <= 5_000


async def test_counters_live_under_the_rate_namespace(
    redis: FakePrefixedRedis, raw: FakeAsyncRedis
) -> None:
    """收在一个命名空间下，运维能单独观察，delete_by_pattern("global:rate:*") 也才有意义。"""
    await check_rate_limit("login", IP, limit=1, window=A_MINUTE, client=redis)

    assert await raw.get(f"{PREFIX}:global:rate:login:{IP}") == "1"


async def test_empty_action_is_rejected(redis: FakePrefixedRedis) -> None:
    with pytest.raises(ValueError, match="action 不能为空"):
        await check_rate_limit("", IP, limit=1, window=A_MINUTE, client=redis)


async def test_empty_identifier_is_rejected(redis: FakePrefixedRedis) -> None:
    with pytest.raises(ValueError, match="identifier 不能为空"):
        await check_rate_limit("login", "", limit=1, window=A_MINUTE, client=redis)


async def test_a_limit_below_one_is_rejected(redis: FakePrefixedRedis) -> None:
    """限成 0 次是把接口关掉，那该用开关，不该让每个请求都去 redis 转一圈再被拒。"""
    with pytest.raises(ValueError, match="limit 至少是 1"):
        await check_rate_limit("login", IP, limit=0, window=A_MINUTE, client=redis)
