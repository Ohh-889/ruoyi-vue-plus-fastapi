from __future__ import annotations

import asyncio
import json

import pytest

from app.core.tenant import DEFAULT_TENANT_ID
from app.infra.realtime import (
    ConnectionRegistry,
    ConnectionSendError,
    OutboundBufferFull,
    OutboundMessageTooLarge,
    encode_message,
)
from app.infra.realtime.constants import POLICY_VIOLATION, REALTIME_TOPIC, TRY_AGAIN_LATER
from app.infra.websocket.constants import PING, PONG
from tests.infra.realtime.conftest import FakeSink, connect


def test_ruoyi_websocket_constants_are_aligned() -> None:
    assert REALTIME_TOPIC == "global:websocket"
    assert PING == "ping"
    assert PONG == "pong"


async def test_a_user_can_keep_multiple_connections() -> None:
    registry = ConnectionRegistry()
    first = FakeSink()
    second = FakeSink()

    first_connection = await connect(registry, first, 7)
    await connect(registry, second, 7)

    assert first.opened is True
    assert second.opened is True
    assert await registry.connection_count(7) == 2
    assert await registry.send_to_user(7, "hello") == 2
    assert first.messages == ["hello"]
    assert second.messages == ["hello"]

    await registry.disconnect(first_connection)
    assert await registry.connection_count(7) == 1


async def test_two_transports_of_the_same_user_share_one_registry() -> None:
    """业务只说"发给用户 7"，他挂的是哪种传输不该影响投递。"""
    registry = ConnectionRegistry()
    websocket = FakeSink()
    sse = FakeSink()
    await registry.connect(
        websocket,  # type: ignore[arg-type]
        7,
        tenant_id=DEFAULT_TENANT_ID,
        transport="websocket",
    )
    await registry.connect(
        sse,  # type: ignore[arg-type]
        7,
        tenant_id=DEFAULT_TENANT_ID,
        transport="sse",
    )

    assert await registry.send_to_user(7, "hello") == 2

    assert websocket.messages == ["hello"]
    assert sse.messages == ["hello"]


async def test_both_transports_of_one_user_receive_the_same_msg_id() -> None:
    """前端为不同用途同时挂 WebSocket 和 SSE 时，靠 msg_id 认出重复的那条。

    两条连接收到的必须是同一个 id。send_to_users 只调 encode_message 一次就是为了这个，
    改成每条连接各编码一遍会退化成两个 id，前端把一条消息当成两条。
    """
    registry = ConnectionRegistry()
    websocket = FakeSink()
    sse = FakeSink()
    await registry.connect(
        websocket,  # type: ignore[arg-type]
        7,
        tenant_id=DEFAULT_TENANT_ID,
        transport="websocket",
    )
    await registry.connect(
        sse,  # type: ignore[arg-type]
        7,
        tenant_id=DEFAULT_TENANT_ID,
        transport="sse",
    )

    await registry.send_to_user(7, encode_message("message.direct.created", {"content": "hello"}))

    assert json.loads(websocket.messages[0])["msg_id"] == json.loads(sse.messages[0])["msg_id"]


async def test_every_connection_gets_its_own_generated_id() -> None:
    registry = ConnectionRegistry()

    first = await connect(registry, FakeSink(), 7)
    second = await connect(registry, FakeSink(), 7)

    assert first.id != second.id
    assert await registry.connection_count(7) == 2


async def test_kicking_a_connection_removes_it_before_closing_the_transport() -> None:
    registry = ConnectionRegistry()
    counts_at_close: list[int] = []

    class TrackingSink(FakeSink):
        async def close(self, *, code: int, reason: str) -> None:
            counts_at_close.append(await registry.connection_count(7))
            await super().close(code=code, reason=reason)

    sink = TrackingSink()
    connection = await connect(registry, sink, 7)

    await registry.disconnect(connection, code=TRY_AGAIN_LATER, reason="客户端接收速度过慢")

    assert counts_at_close == [0]
    assert sink.close_args == {"code": TRY_AGAIN_LATER, "reason": "客户端接收速度过慢"}


async def test_disconnect_only_removes_the_exact_connection() -> None:
    registry = ConnectionRegistry()
    old_sink = FakeSink()
    new_sink = FakeSink()
    old = await connect(registry, old_sink, 7)
    await connect(registry, new_sink, 7)

    await registry.disconnect(old)
    assert await registry.send_to_user(7, "still here") == 1
    assert old_sink.messages == []
    assert new_sink.messages == ["still here"]


async def test_disconnecting_a_user_closes_every_connection_of_that_user() -> None:
    registry = ConnectionRegistry()
    first = FakeSink()
    second = FakeSink()
    other_user = FakeSink()
    await connect(registry, first, 7)
    await connect(registry, second, 7)
    await connect(registry, other_user, 8)

    kicked = await registry.disconnect_user(7, reason="登录状态已失效")

    assert kicked == 2
    assert await registry.has_user(7) is False
    assert first.close_args == {"code": POLICY_VIOLATION, "reason": "登录状态已失效"}
    assert second.close_args == {"code": POLICY_VIOLATION, "reason": "登录状态已失效"}
    assert other_user.close_args is None
    assert await registry.connection_count(8) == 1


async def test_online_user_ids_lists_users_holding_a_connection() -> None:
    registry = ConnectionRegistry()
    await connect(registry, FakeSink(), 7)
    connection = await connect(registry, FakeSink(), 8)

    assert await registry.online_user_ids() == {7, 8}

    await registry.disconnect(connection)

    assert await registry.online_user_ids() == {7}


async def test_failed_connections_are_removed_after_send() -> None:
    registry = ConnectionRegistry()
    broken = FakeSink(fail_send=True)
    await connect(registry, broken, 7)

    assert await registry.send_to_user(7, "hello") == 0
    assert await registry.has_user(7) is False


async def test_a_stuck_close_does_not_hold_up_the_other_failed_connections() -> None:
    registry = ConnectionRegistry()
    gate = asyncio.Event()
    # 只数清理发起的那次关闭：写协程自己发现连接坏掉时也会关一次，两者的 reason 不同
    cleanup_closes: list[str] = []

    class StuckCloseSink(FakeSink):
        async def close(self, *, code: int, reason: str) -> None:
            if reason == "消息发送失败":
                cleanup_closes.append(reason)
            await gate.wait()
            await super().close(code=code, reason=reason)

    first = StuckCloseSink(fail_send=True)
    second = StuckCloseSink(fail_send=True)
    await connect(registry, first, 7)
    await connect(registry, second, 7)

    sending = asyncio.create_task(registry.send_to_user(7, "hello"))
    for _ in range(50):
        if len(cleanup_closes) == 2:
            break
        await asyncio.sleep(0)

    # 串行清理时第一条会卡在 close 里，第二条永远进不来，这里只会是 1
    assert len(cleanup_closes) == 2

    gate.set()
    assert await sending == 0
    assert await registry.has_user(7) is False


async def test_broadcast_reaches_every_connection_and_close_all_cleans_up() -> None:
    registry = ConnectionRegistry()
    first = FakeSink()
    second = FakeSink()
    await connect(registry, first, 7)
    await connect(registry, second, 8)

    assert await registry.broadcast("notice") == 2
    await registry.close_all()

    assert first.messages == ["notice"]
    assert second.messages == ["notice"]
    assert first.close_args == {"code": 1012, "reason": "实时推送服务正在关闭"}
    assert second.close_args == {"code": 1012, "reason": "实时推送服务正在关闭"}
    assert await registry.connection_count() == 0


async def test_a_broadcast_to_one_tenant_leaves_the_other_tenants_out() -> None:
    """群发不按租户收口的话，A 租户的公告会推到 B 租户的人面前。"""
    registry = ConnectionRegistry()
    mine = FakeSink()
    theirs = FakeSink()
    await connect(registry, mine, 7, tenant_id="000000")
    await connect(registry, theirs, 8, tenant_id="000001")

    assert await registry.broadcast("notice", tenant_id="000000") == 1

    assert mine.messages == ["notice"]
    assert theirs.messages == []


async def test_a_broadcast_without_a_tenant_still_reaches_every_tenant() -> None:
    """停机维护这类运维公告本来就要通知到所有人。"""
    registry = ConnectionRegistry()
    mine = FakeSink()
    theirs = FakeSink()
    await connect(registry, mine, 7, tenant_id="000000")
    await connect(registry, theirs, 8, tenant_id="000001")

    assert await registry.broadcast("notice") == 2

    assert mine.messages == ["notice"]
    assert theirs.messages == ["notice"]


async def test_slow_client_send_times_out_and_is_removed() -> None:
    registry = ConnectionRegistry()
    blocked = FakeSink(send_gate=asyncio.Event())
    await connect(registry, blocked, 7, send_timeout=0.01)

    assert await registry.send_to_user(7, "hello") == 0
    assert await registry.has_user(7) is False
    assert blocked.close_args is not None
    assert blocked.close_args["code"] == 1013


async def test_outbound_buffer_rejects_a_slow_client_before_memory_grows() -> None:
    registry = ConnectionRegistry()
    gate = asyncio.Event()
    blocked = FakeSink(send_gate=gate)
    connection = await connect(registry, blocked, 7, buffer_size_limit=4)

    first_send = asyncio.create_task(connection.send_text("1234"))
    await asyncio.sleep(0)
    with pytest.raises(OutboundBufferFull):
        await connection.send_text("5")

    gate.set()
    await first_send
    await registry.disconnect(connection)


async def test_an_oversized_message_is_rejected_without_blaming_the_client() -> None:
    registry = ConnectionRegistry()
    sink = FakeSink()
    connection = await connect(registry, sink, 7, buffer_size_limit=8)

    with pytest.raises(OutboundMessageTooLarge):
        await connection.send_text("这条消息明显超过八个字节")

    assert await registry.send_to_user(7, "这条消息明显超过八个字节") == 0
    assert sink.close_args is None
    assert await registry.connection_count(7) == 1


async def test_an_oversized_broadcast_leaves_healthy_connections_online() -> None:
    registry = ConnectionRegistry()
    first = FakeSink()
    second = FakeSink()
    await connect(registry, first, 7, buffer_size_limit=8)
    await connect(registry, second, 8, buffer_size_limit=8)

    assert await registry.broadcast("超过八个字节的一条广播") == 0

    assert await registry.online_user_ids() == {7, 8}
    assert await registry.broadcast("ok") == 2


async def test_disconnect_releases_a_sender_waiting_on_the_writer() -> None:
    registry = ConnectionRegistry()
    blocked = FakeSink(send_gate=asyncio.Event())
    connection = await connect(registry, blocked, 7)
    sending = asyncio.create_task(connection.send_text("pending"))
    await asyncio.sleep(0)

    await registry.disconnect(connection)

    with pytest.raises((asyncio.CancelledError, ConnectionSendError)):
        await sending
