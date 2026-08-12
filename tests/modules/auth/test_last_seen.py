"""活跃时间写入节流的测试。

节流器本身是纯内存的，用假时钟推进窗口。后半段跑真仓储（fakeredis），盯的是"窗口内到底有
没有少写一次 redis"——节流器自己返回什么都对，但仓储没照着做的话一次也没省下。
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fakeredis import FakeAsyncRedis

from app.config import get_settings
from app.modules.auth.credentials import PasswordCredentials
from app.modules.auth.exceptions import NotAuthenticated, SessionIdle
from app.modules.auth.last_seen import (
    LastSeenThrottle,
    get_last_seen_throttle,
    set_last_seen_throttle,
)
from app.modules.auth.repository import TokenRepository
from app.modules.auth.service import AuthService
from tests.infra.redis.conftest import PREFIX, FakePrefixedRedis

from .conftest import (
    ALICE,
    PC_CLIENT_ID,
    FakeCaptchaService,
    FakeTenantService,
    FakeUserService,
    make_service,
)

WINDOW = timedelta(seconds=10)
IDLE_TIMEOUT = timedelta(minutes=15)


class FakeClock:
    """手动推进的单调时钟。"""

    def __init__(self) -> None:
        self._now = 1_000.0

    def __call__(self) -> float:
        return self._now

    def advance(self, seconds: float) -> None:
        self._now += seconds


def a_throttle(clock: FakeClock, *, capacity: int = 100) -> LastSeenThrottle:
    return LastSeenThrottle(WINDOW, capacity=capacity, clock=clock)


def a_password_login() -> PasswordCredentials:
    return PasswordCredentials(
        username="alice", password="s3cret", client_id=PC_CLIENT_ID, tenant_id=ALICE.tenant_id
    )


# --- 节流器本身 ---------------------------------------------------------------


def test_the_first_request_of_a_device_always_writes() -> None:
    throttle = a_throttle(FakeClock())

    assert throttle.should_write("sid-1") is True


def test_a_second_request_inside_the_window_does_not_write() -> None:
    clock = FakeClock()
    throttle = a_throttle(clock)
    throttle.should_write("sid-1")

    clock.advance(9)

    assert throttle.should_write("sid-1") is False


def test_a_request_past_the_window_writes_again() -> None:
    clock = FakeClock()
    throttle = a_throttle(clock)
    throttle.should_write("sid-1")

    clock.advance(10)

    assert throttle.should_write("sid-1") is True


def test_the_window_is_counted_per_device() -> None:
    """一台设备的写入不能把另一台挡掉，否则忙的那台会永久压住闲的那台。"""
    throttle = a_throttle(FakeClock())
    throttle.should_write("sid-1")

    assert throttle.should_write("sid-2") is True


def test_writing_restarts_the_window() -> None:
    """窗口从上一次真的写入算起，不是从第一次算起。"""
    clock = FakeClock()
    throttle = a_throttle(clock)
    throttle.should_write("sid-1")
    clock.advance(10)
    throttle.should_write("sid-1")

    clock.advance(5)

    assert throttle.should_write("sid-1") is False


def test_a_forgotten_device_writes_on_its_next_request() -> None:
    clock = FakeClock()
    throttle = a_throttle(clock)
    throttle.should_write("sid-1")

    throttle.forget("sid-1")

    assert throttle.should_write("sid-1") is True


def test_forgetting_a_device_that_was_never_seen_is_fine() -> None:
    """踢人那条路对每台设备都摘一次，不管它有没有来过。"""
    throttle = a_throttle(FakeClock())

    throttle.forget("sid-nobody")


def test_the_least_recently_used_device_is_dropped_when_full() -> None:
    """撑满之后淘汰最久没来过的那台，被淘汰的只是下次多写一次。"""
    clock = FakeClock()
    throttle = a_throttle(clock, capacity=2)
    throttle.should_write("sid-1")
    throttle.should_write("sid-2")

    throttle.should_write("sid-3")

    assert throttle.should_write("sid-1") is True
    assert throttle.should_write("sid-3") is False


def test_a_device_that_keeps_coming_back_is_not_dropped() -> None:
    """窗口内被挡掉的请求也算"来过"，不然忙的设备会被闲的挤出去，节流对它就失效了。"""
    clock = FakeClock()
    throttle = a_throttle(clock, capacity=2)
    throttle.should_write("sid-1")
    throttle.should_write("sid-2")

    throttle.should_write("sid-1")
    throttle.should_write("sid-3")

    assert throttle.should_write("sid-1") is False


# --- 进程级单例 ---------------------------------------------------------------


@pytest.fixture
def reset_throttle() -> Iterator[None]:
    """惰性创建的单例会跨测试留下来，两头都清一次。"""
    set_last_seen_throttle(None)
    get_settings.cache_clear()
    yield
    set_last_seen_throttle(None)
    get_settings.cache_clear()


def test_the_process_throttle_is_created_once(
    monkeypatch: pytest.MonkeyPatch, reset_throttle: None
) -> None:
    monkeypatch.setenv("AUTH_LAST_SEEN_THROTTLE_SECONDS", "10")

    assert get_last_seen_throttle() is get_last_seen_throttle()


def test_a_zero_window_turns_the_throttle_off(
    monkeypatch: pytest.MonkeyPatch, reset_throttle: None
) -> None:
    """配成 0 要退回每请求一写，所以这里必须是 None 而不是一个窗口为 0 的节流器。"""
    monkeypatch.setenv("AUTH_LAST_SEEN_THROTTLE_SECONDS", "0")

    assert get_last_seen_throttle() is None


def test_the_process_throttle_can_be_replaced(reset_throttle: None) -> None:
    replacement = a_throttle(FakeClock())

    set_last_seen_throttle(replacement)

    assert get_last_seen_throttle() is replacement


# --- 跑在仓储上 ---------------------------------------------------------------


def make_throttled_service(
    users: FakeUserService,
    tenants: FakeTenantService,
    redis: FakePrefixedRedis,
    clock: FakeClock,
    *,
    idle_timeout: timedelta | None = None,
) -> AuthService:
    """带节流器的一套。`tokens` 那个 fixture 不节流，所以仓储自己重建一份。"""
    tokens = TokenRepository(
        redis,
        refresh_ttl=timedelta(days=7),
        access_ttl=timedelta(minutes=30),
        idle_timeout=idle_timeout,
        last_seen_throttle=a_throttle(clock),
    )
    return make_service(users, tenants, FakeCaptchaService(enabled=False), tokens)


async def seen_at(raw: FakeAsyncRedis, sid: str) -> str | None:
    return await raw.get(f"{PREFIX}:global:auth:seen:{sid}")


async def backdate(raw: FakeAsyncRedis, sid: str, *, minutes: int) -> str:
    """把最近活跃时间改成 minutes 分钟前，返回写进去的那个值。"""
    stale = (datetime.now(UTC) - timedelta(minutes=minutes)).isoformat()
    await raw.set(f"{PREFIX}:global:auth:seen:{sid}", stale)
    return stale


async def test_a_request_inside_the_window_leaves_redis_untouched(
    users: FakeUserService,
    tenants: FakeTenantService,
    redis: FakePrefixedRedis,
    raw: FakeAsyncRedis,
) -> None:
    """省下来的那次往返就是这条测试盯的东西：值一点没动，说明 SET 根本没发出去。"""
    clock = FakeClock()
    service = make_throttled_service(users, tenants, redis, clock)
    token = await service.login(a_password_login())
    sid = (await service.resolve(token.access_token)).sid
    untouched = await backdate(raw, sid, minutes=1)

    clock.advance(9)
    await service.resolve(token.access_token)

    assert await seen_at(raw, sid) == untouched


async def test_a_request_past_the_window_writes_to_redis_again(
    users: FakeUserService,
    tenants: FakeTenantService,
    redis: FakePrefixedRedis,
    raw: FakeAsyncRedis,
) -> None:
    clock = FakeClock()
    service = make_throttled_service(users, tenants, redis, clock)
    token = await service.login(a_password_login())
    sid = (await service.resolve(token.access_token)).sid
    stale = await backdate(raw, sid, minutes=1)

    clock.advance(10)
    await service.resolve(token.access_token)

    assert await seen_at(raw, sid) != stale


async def test_throttling_does_not_stop_an_idle_session_from_being_caught(
    users: FakeUserService,
    tenants: FakeTenantService,
    redis: FakePrefixedRedis,
    raw: FakeAsyncRedis,
) -> None:
    """节流挡住的是写，不是判定。窗口过完那次请求照样要把闲置会话作废。"""
    clock = FakeClock()
    service = make_throttled_service(users, tenants, redis, clock, idle_timeout=IDLE_TIMEOUT)
    token = await service.login(a_password_login())
    sid = (await service.resolve(token.access_token)).sid
    await backdate(raw, sid, minutes=20)

    clock.advance(10)

    with pytest.raises(SessionIdle):
        await service.resolve(token.access_token)


async def test_the_idle_check_is_delayed_by_at_most_one_window(
    users: FakeUserService,
    tenants: FakeTenantService,
    redis: FakePrefixedRedis,
    raw: FakeAsyncRedis,
) -> None:
    """窗口内的请求不判闲置，所以作废最晚延后一个窗口。

    这么做是安全的：能落在窗口里说明这台设备几秒前才活跃过。真正闲置了很久的会话，它的
    上一次请求必然在一个窗口之前，下一次请求就会判到。
    """
    clock = FakeClock()
    service = make_throttled_service(users, tenants, redis, clock, idle_timeout=IDLE_TIMEOUT)
    token = await service.login(a_password_login())
    sid = (await service.resolve(token.access_token)).sid
    await backdate(raw, sid, minutes=20)

    clock.advance(9)

    assert (await service.resolve(token.access_token)).user_id == ALICE.id


async def test_a_device_kicked_inside_the_window_is_refused_right_away(
    users: FakeUserService,
    tenants: FakeTenantService,
    redis: FakePrefixedRedis,
) -> None:
    """节流挡掉的那次写不是放行凭据。窗口内被踢的设备，下一个请求照样当场 401。

    拦住它的是令牌校验：踢人删掉了 access token 那个 key，`resolve` 的第一步就落空，走不到
    节流这一层。
    """
    clock = FakeClock()
    service = make_throttled_service(users, tenants, redis, clock, idle_timeout=IDLE_TIMEOUT)
    token = await service.login(a_password_login())
    await service.resolve(token.access_token)
    await service.logout(token.access_token)

    clock.advance(1)

    with pytest.raises(NotAuthenticated):
        await service.resolve(token.access_token)


async def test_a_revoked_device_stops_holding_a_slot(
    users: FakeUserService,
    tenants: FakeTenantService,
    redis: FakePrefixedRedis,
) -> None:
    """下线时摘掉记录，不然死 sid 会一直占着容量，把还在线的设备挤出去。"""
    clock = FakeClock()
    throttle = a_throttle(clock)
    tokens = TokenRepository(
        redis,
        refresh_ttl=timedelta(days=7),
        access_ttl=timedelta(minutes=30),
        last_seen_throttle=throttle,
    )
    service = make_service(users, tenants, FakeCaptchaService(enabled=False), tokens)
    token = await service.login(a_password_login())
    session = await service.resolve(token.access_token)

    await tokens.revoke(session.tenant_id, session.user_id, session.sid)

    assert throttle.should_write(session.sid) is True
