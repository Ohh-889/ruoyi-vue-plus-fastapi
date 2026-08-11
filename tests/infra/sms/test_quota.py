"""单号当日额度：放行前 N 条、按号码分开算、跨天归零。"""

from __future__ import annotations

from datetime import datetime

import pytest
from fakeredis import FakeAsyncRedis

from app.infra.sms import DailyQuota, SmsQuotaExceeded
from app.infra.sms import quota as quota_module
from tests.infra.redis.conftest import FakePrefixedRedis

from .conftest import PHONE

OTHER_PHONE = "13900139000"


def freeze(monkeypatch: pytest.MonkeyPatch, moment: datetime) -> None:
    monkeypatch.setattr(quota_module, "_now", lambda: moment)


async def take_times(quota: DailyQuota, count: int, *, phone: str = PHONE) -> None:
    for _ in range(count):
        await quota.take(phone)


async def test_the_first_calls_go_through(redis: FakePrefixedRedis) -> None:
    await take_times(DailyQuota(3, client=redis), 3)


async def test_the_call_past_the_quota_is_refused(redis: FakePrefixedRedis) -> None:
    quota = DailyQuota(3, client=redis)
    await take_times(quota, 3)

    with pytest.raises(SmsQuotaExceeded):
        await quota.take(PHONE)


async def test_each_number_has_its_own_quota(redis: FakePrefixedRedis) -> None:
    """按号码分开算，否则一个号刷满就把全站的短信停了。"""
    quota = DailyQuota(2, client=redis)
    await take_times(quota, 2)

    await quota.take(OTHER_PHONE)


async def test_the_count_starts_over_the_next_day(
    redis: FakePrefixedRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    """日期进了 key，跨天天然从 1 开始，不需要清理任务。"""
    quota = DailyQuota(2, client=redis)
    freeze(monkeypatch, datetime(2026, 8, 10, 23, 59))
    await take_times(quota, 2)

    freeze(monkeypatch, datetime(2026, 8, 11, 0, 1))
    await quota.take(PHONE)


async def test_the_counter_expires_at_midnight(
    redis: FakePrefixedRedis, raw: FakeAsyncRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    """计数器只活到今天结束：留过夜的话第二天的额度是被昨天用掉的。"""
    freeze(monkeypatch, datetime(2026, 8, 10, 23, 0))
    await DailyQuota(5, client=redis).take(PHONE)

    ttl = await raw.ttl("skroc:global:sms:quota:20260810:13800138000")
    assert 0 < ttl <= 3600


async def test_the_key_is_not_scoped_to_a_tenant(
    redis: FakePrefixedRedis, raw: FakeAsyncRedis, monkeypatch: pytest.MonkeyPatch
) -> None:
    """发码发生在登录之前，那时还不知道租户是谁，key 必须落在 global 命名空间下。"""
    freeze(monkeypatch, datetime(2026, 8, 10, 12, 0))
    await DailyQuota(5, client=redis).take(PHONE)

    assert await raw.keys("skroc:global:sms:quota:*")
