from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import suppress
from datetime import UTC, datetime, timedelta

import pytest

from app.core.tenant import DEFAULT_TENANT_ID
from app.infra.realtime import (
    ConnectionRegistry,
    CredentialStale,
    RealtimePrincipal,
    SessionInvalid,
)
from app.infra.realtime.constants import (
    CONNECTION_CLOSED,
    CONNECTION_READY,
    POLICY_VIOLATION,
    SERVICE_RESTART,
    TOKEN_STALE,
)
from app.infra.sse import SseHandlerOptions, sse_events

USER_ID = 7
TENANT_ID = DEFAULT_TENANT_ID


def options(**overrides: float | int) -> SseHandlerOptions:
    defaults: dict[str, float | int] = {
        "send_timeout": 1.0,
        "outbound_queue_size": 10,
        "outbound_buffer_size": 1_000,
        "auth_check_interval": 60.0,
        "ping_interval": 0.05,
        "retry_ms": 5_000,
    }
    return SseHandlerOptions(**{**defaults, **overrides})  # type: ignore[arg-type]


def principal(expires_in_seconds: float = 1800) -> RealtimePrincipal:
    return RealtimePrincipal(
        user_id=USER_ID,
        tenant_id=TENANT_ID,
        expires_at=datetime.now(UTC) + timedelta(seconds=expires_in_seconds),
    )


async def valid_session() -> RealtimePrincipal:
    return principal()


async def opened(
    registry: ConnectionRegistry,
    *,
    validate_session: object = valid_session,
    expires_in_seconds: float = 1800,
    **option_overrides: float | int,
) -> AsyncIterator[str]:
    """拿到一个已经握手完的事件流，开头那两帧已经消费掉了。"""
    events = sse_events(
        principal=principal(expires_in_seconds),
        validate_session=validate_session,  # type: ignore[arg-type]
        registry=registry,
        options=options(**option_overrides),
    )

    assert await anext(events) == "retry: 5000\n\n"
    assert (await anext(events)).startswith("event: ready\n")

    return events


async def test_the_stream_opens_with_a_retry_hint_then_a_ready_event() -> None:
    """开头必须立刻有东西发出去，否则反代可能一直不 flush，前端的 onopen 迟迟不触发。"""
    registry = ConnectionRegistry()
    events = sse_events(
        principal=principal(),
        validate_session=valid_session,
        registry=registry,
        options=options(),
    )

    assert await anext(events) == "retry: 5000\n\n"
    ready = await anext(events)

    announcement = json.loads(ready.removeprefix("event: ready\ndata: ").strip())

    assert ready.startswith("event: ready\ndata: ")
    # msg_id 每条都不一样，只确认它在：前端同时挂 WebSocket 和 SSE 时靠它去重
    assert announcement.pop("msg_id")
    assert announcement == {
        "type": CONNECTION_READY,
        "request_id": None,
        "code": "0001",
        "msg": "连接成功",
        "data": {
            "connection_id": _only_connection_id(registry),
            "user_id": USER_ID,
            "transport": "sse",
        },
    }
    await events.aclose()


async def test_the_connection_is_already_registered_when_ready_goes_out() -> None:
    """ready 的含义是"现在推得到了"。发在注册之前的话，前端收到它立刻订阅仍会漏消息。"""
    registry = ConnectionRegistry()

    events = await opened(registry)

    assert await registry.connection_count(USER_ID) == 1
    await events.aclose()


async def test_a_pushed_message_arrives_as_a_message_event() -> None:
    registry = ConnectionRegistry()
    events = await opened(registry)

    sending = asyncio.create_task(registry.send_to_user(USER_ID, '{"content":"hello"}'))
    frame = await anext(events)

    assert frame == 'event: message\ndata: {"content":"hello"}\n\n'

    sending.cancel()
    await events.aclose()


async def test_the_sender_is_held_until_the_frame_is_handed_to_the_client() -> None:
    """背压的落点：客户端不来取，写协程就卡在这里，出站缓冲随之填满。"""
    registry = ConnectionRegistry()
    events = await opened(registry)

    sending = asyncio.create_task(registry.send_to_user(USER_ID, "hello"))
    await anext(events)
    await asyncio.sleep(0)

    assert sending.done() is False

    # 再拉一次，生成器恢复执行才会放行上一条
    following = asyncio.create_task(anext(events))
    assert await sending == 1

    following.cancel()
    with suppress(asyncio.CancelledError):
        await following


async def test_an_idle_stream_keeps_sending_ping_comments() -> None:
    registry = ConnectionRegistry()
    events = await opened(registry)

    assert await anext(events) == ": ping\n\n"
    assert await anext(events) == ": ping\n\n"

    await events.aclose()


async def test_being_kicked_ends_the_stream_with_a_close_event() -> None:
    registry = ConnectionRegistry()
    events = await opened(registry)

    kicking = asyncio.create_task(
        registry.disconnect_user(USER_ID, code=POLICY_VIOLATION, reason="登录状态已失效")
    )
    frame = await anext(events)

    assert _close_payload(frame) == {"code": POLICY_VIOLATION, "reason": "登录状态已失效"}
    with pytest.raises(StopAsyncIteration):
        await anext(events)
    assert await kicking == 1


async def test_shutting_down_ends_every_stream_with_a_close_event() -> None:
    registry = ConnectionRegistry()
    events = await opened(registry)

    closing = asyncio.create_task(registry.close_all())
    frame = await anext(events)

    assert _close_payload(frame)["code"] == SERVICE_RESTART
    await closing


async def test_a_revoked_session_stops_the_stream_and_tells_the_client_not_to_retry() -> None:
    async def revoked() -> RealtimePrincipal:
        raise SessionInvalid

    registry = ConnectionRegistry()
    events = await opened(registry, validate_session=revoked, auth_check_interval=0.01)

    frame = await _first_close(events)

    assert _close_payload(frame) == {"code": POLICY_VIOLATION, "reason": "登录状态已失效"}
    assert await registry.connection_count(USER_ID) == 0


async def test_a_rotated_token_gets_its_own_code_so_the_client_can_reconnect() -> None:
    async def rotated() -> RealtimePrincipal:
        raise CredentialStale

    registry = ConnectionRegistry()
    events = await opened(registry, validate_session=rotated, auth_check_interval=0.01)

    frame = await _first_close(events)

    assert _close_payload(frame) == {"code": TOKEN_STALE, "reason": "令牌已轮换"}


async def test_an_expired_token_ends_the_stream_without_waiting_for_the_next_check() -> None:
    registry = ConnectionRegistry()
    events = await opened(registry, expires_in_seconds=0.05, auth_check_interval=60.0)

    frame = await _first_close(events)

    assert _close_payload(frame) == {"code": TOKEN_STALE, "reason": "登录已过期"}


async def test_a_vanished_client_is_removed_from_the_registry() -> None:
    """客户端断开时生成器是被取消的，清理必须照样跑完，否则连接永远留在表里。"""
    registry = ConnectionRegistry()
    events = await opened(registry)
    draining = asyncio.create_task(_drain(events))
    await asyncio.sleep(0)

    draining.cancel()
    with pytest.raises(asyncio.CancelledError):
        await draining
    await asyncio.sleep(0.01)  # 摘除跑在独立任务里，给它一轮事件循环

    assert await registry.connection_count(USER_ID) == 0


async def _drain(events: AsyncIterator[str]) -> None:
    async for _ in events:
        pass


async def _first_close(events: AsyncIterator[str]) -> str:
    """跳过期间可能插进来的心跳，取到那条结束事件。"""
    for _ in range(20):
        frame = await anext(events)
        if frame.startswith("event: close\n"):
            return frame
    raise AssertionError("事件流没有以 close 事件结束")


def _close_payload(frame: str) -> dict[str, object]:
    """close 事件的 data 也是信封，取出它的业务数据。"""
    envelope = json.loads(frame.removeprefix("event: close\ndata: ").strip())

    assert envelope["type"] == CONNECTION_CLOSED

    return envelope["data"]


def _only_connection_id(registry: ConnectionRegistry) -> str:
    (connection,) = registry._connections[USER_ID].values()  # noqa: SLF001
    return connection.id
