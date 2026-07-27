import logging
from datetime import datetime, timedelta

import pytest
from fakeredis import FakeAsyncRedis

from app.infra.redis import sequence
from app.infra.redis.sequence import Period, next_serial, next_value

from .conftest import PREFIX, FakePrefixedRedis


@pytest.fixture
def frozen_now(monkeypatch: pytest.MonkeyPatch):
    """把发号器看到的当前时间钉住，返回一个可以改时间的函数。"""
    holder = {"now": datetime(2025, 7, 27, 15, 30, 42)}
    monkeypatch.setattr(sequence, "_now", lambda: holder["now"])

    def travel_to(moment: datetime) -> None:
        holder["now"] = moment

    return travel_to


async def test_serial_is_prefix_plus_date_plus_padded_number(
    redis: FakePrefixedRedis, frozen_now
) -> None:
    serial = await next_serial("ORD", client=redis)

    assert serial == "ORD20250727000001"


async def test_serial_increments_within_the_same_day(redis: FakePrefixedRedis, frozen_now) -> None:
    first = await next_serial("ORD", client=redis)
    second = await next_serial("ORD", client=redis)
    third = await next_serial("ORD", client=redis)

    assert [first, second, third] == [
        "ORD20250727000001",
        "ORD20250727000002",
        "ORD20250727000003",
    ]


async def test_serial_restarts_from_one_on_the_next_day(
    redis: FakePrefixedRedis, frozen_now
) -> None:
    await next_serial("ORD", client=redis)
    await next_serial("ORD", client=redis)
    frozen_now(datetime(2025, 7, 28, 0, 0, 1))

    assert await next_serial("ORD", client=redis) == "ORD20250728000001"


async def test_different_prefixes_count_separately(redis: FakePrefixedRedis, frozen_now) -> None:
    await next_serial("ORD", client=redis)
    await next_serial("ORD", client=redis)

    assert await next_serial("PAY", client=redis) == "PAY20250727000001"


async def test_month_period_uses_year_month(redis: FakePrefixedRedis, frozen_now) -> None:
    assert await next_serial("CT", period=Period.MONTH, client=redis) == "CT202507000001"


async def test_year_period_uses_year(redis: FakePrefixedRedis, frozen_now) -> None:
    assert await next_serial("CT", period=Period.YEAR, client=redis) == "CT2025000001"


async def test_second_period_uses_full_timestamp(redis: FakePrefixedRedis, frozen_now) -> None:
    serial = await next_serial("PAY", period=Period.SECOND, width=3, client=redis)

    assert serial == "PAY20250727153042001"


async def test_serial_can_leave_the_business_prefix_out(
    redis: FakePrefixedRedis, frozen_now
) -> None:
    serial = await next_serial("ORD", include_prefix=False, client=redis)

    assert serial == "20250727000001"


async def test_hidden_prefix_still_counts_per_business(
    redis: FakePrefixedRedis, frozen_now
) -> None:
    """去掉显示的前缀不能让两个业务共用计数器，各自的序号必须照旧连续。"""
    await next_serial("ORD", include_prefix=False, client=redis)
    await next_serial("ORD", include_prefix=False, client=redis)

    assert await next_serial("PAY", include_prefix=False, client=redis) == "20250727000001"


async def test_counter_lives_in_the_seq_namespace_with_the_global_prefix(
    redis: FakePrefixedRedis, raw: FakeAsyncRedis, frozen_now
) -> None:
    await next_serial("ORD", client=redis)

    assert await raw.get(f"{PREFIX}:seq:ORD20250727") == "1"


async def test_ttl_outlives_the_period_it_counts_for(
    redis: FakePrefixedRedis, raw: FakeAsyncRedis, frozen_now
) -> None:
    """在 00:00:01 建的日计数器，必须活到当天 23:59:59 之后。

    固定 1 天的 TTL 在这里恰好不够——那正是这个实现按"周期剩余时间"算 TTL 的原因。
    """
    frozen_now(datetime(2025, 7, 27, 0, 0, 1))

    await next_serial("ORD", client=redis)

    assert await raw.ttl(f"{PREFIX}:seq:ORD20250727") > 24 * 3600 - 1


async def test_ttl_is_not_refreshed_on_later_calls(
    redis: FakePrefixedRedis, raw: FakeAsyncRedis, frozen_now
) -> None:
    """回归：TTL 只在计数器创建时设置，不能每次发号都续期成滑动过期。"""
    key = f"{PREFIX}:seq:ORD20250727"
    await next_serial("ORD", client=redis)
    await raw.pexpire(key, 5_000)

    await next_serial("ORD", client=redis)

    assert await raw.pttl(key) <= 5_000


async def test_counter_without_ttl_gets_one_assigned(
    redis: FakePrefixedRedis, raw: FakeAsyncRedis, frozen_now
) -> None:
    """回归：已存在但没有 TTL 的计数器会被补上过期时间，不会永远漏在 redis 里。"""
    key = f"{PREFIX}:seq:ORD20250727"
    await raw.set(key, "7")

    await next_serial("ORD", client=redis)

    assert await raw.ttl(key) > 0


async def test_serial_grows_past_width_instead_of_failing(
    redis: FakePrefixedRedis, raw: FakeAsyncRedis, frozen_now, caplog: pytest.LogCaptureFixture
) -> None:
    await raw.set(f"{PREFIX}:seq:ORD20250727", "999999")

    with caplog.at_level(logging.WARNING, logger="app.infra.redis.sequence"):
        serial = await next_serial("ORD", client=redis)

    assert serial == "ORD202507271000000"
    assert "请调大 width" in caplog.text


async def test_empty_prefix_is_rejected(redis: FakePrefixedRedis, frozen_now) -> None:
    with pytest.raises(ValueError, match="prefix 不能为空"):
        await next_serial("", client=redis)


async def test_empty_key_is_rejected(redis: FakePrefixedRedis) -> None:
    with pytest.raises(ValueError, match="key 不能为空"):
        await next_value("", ttl=None, client=redis)


async def test_next_value_counts_from_one(redis: FakePrefixedRedis) -> None:
    first = await next_value("quota:user:1", ttl=timedelta(minutes=5), client=redis)
    second = await next_value("quota:user:1", ttl=timedelta(minutes=5), client=redis)

    assert (first, second) == (1, 2)


async def test_next_value_without_ttl_never_expires(
    redis: FakePrefixedRedis, raw: FakeAsyncRedis
) -> None:
    await next_value("forever", ttl=None, client=redis)

    assert await raw.ttl(f"{PREFIX}:seq:forever") == -1


def test_period_end_rolls_into_the_next_year() -> None:
    end = sequence._period_end(Period.MONTH, datetime(2025, 12, 31, 23, 59, 59))

    assert end == datetime(2026, 1, 1)


def test_period_end_handles_short_months() -> None:
    end = sequence._period_end(Period.MONTH, datetime(2024, 2, 1))

    assert end == datetime(2024, 3, 1)


def test_period_end_of_a_year_is_the_next_new_year() -> None:
    end = sequence._period_end(Period.YEAR, datetime(2025, 7, 27, 15, 30, 42))

    assert end == datetime(2026, 1, 1)
