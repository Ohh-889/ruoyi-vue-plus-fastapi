from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app.infra.websocket import WebSocketConnectionManager
from app.infra.websocket.constants import (
    PING,
    POLICY_VIOLATION,
    PONG,
    TRY_AGAIN_LATER,
    WEB_SOCKET_TOPIC,
)
from app.infra.websocket.manager import (
    WebSocketBufferFull,
    WebSocketMessageTooLarge,
    WebSocketSendError,
)


def test_ruoyi_websocket_constants_are_aligned() -> None:
    assert WEB_SOCKET_TOPIC == "global:websocket"
    assert PING == "ping"
    assert PONG == "pong"


class FakeWebSocket:
    def __init__(
        self,
        *,
        fail_send: bool = False,
        send_gate: asyncio.Event | None = None,
    ) -> None:
        self.accepted = False
        self.fail_send = fail_send
        self.send_gate = send_gate
        self.messages: list[str] = []
        self.close_args: dict[str, Any] | None = None

    async def accept(self) -> None:
        self.accepted = True

    async def send_text(self, message: str) -> None:
        if self.fail_send:
            raise RuntimeError("connection lost")
        if self.send_gate is not None:
            await self.send_gate.wait()
        self.messages.append(message)

    async def close(self, **kwargs: Any) -> None:
        self.close_args = kwargs


async def test_a_user_can_keep_multiple_connections() -> None:
    manager = WebSocketConnectionManager()
    first = FakeWebSocket()
    second = FakeWebSocket()

    first_connection = await manager.connect(first, user_id=7)  # type: ignore[arg-type]
    await manager.connect(second, user_id=7)  # type: ignore[arg-type]

    assert first.accepted is True
    assert second.accepted is True
    assert await manager.connection_count(7) == 2
    assert await manager.send_to_user(7, "hello") == 2
    assert first.messages == ["hello"]
    assert second.messages == ["hello"]

    await manager.disconnect(first_connection)
    assert await manager.connection_count(7) == 1


async def test_every_connection_gets_its_own_generated_id() -> None:
    manager = WebSocketConnectionManager()

    first = await manager.connect(FakeWebSocket(), user_id=7)  # type: ignore[arg-type]
    second = await manager.connect(FakeWebSocket(), user_id=7)  # type: ignore[arg-type]

    assert first.id != second.id
    assert await manager.connection_count(7) == 2


async def test_kicking_a_connection_removes_it_before_closing_the_socket() -> None:
    manager = WebSocketConnectionManager()
    counts_at_close: list[int] = []

    class TrackingWebSocket(FakeWebSocket):
        async def close(self, **kwargs: Any) -> None:
            counts_at_close.append(await manager.connection_count(7))
            await super().close(**kwargs)

    socket = TrackingWebSocket()
    connection = await manager.connect(socket, user_id=7)  # type: ignore[arg-type]

    await manager.disconnect(connection, code=TRY_AGAIN_LATER, reason="客户端接收速度过慢")

    assert counts_at_close == [0]
    assert socket.close_args == {"code": TRY_AGAIN_LATER, "reason": "客户端接收速度过慢"}


async def test_disconnect_only_removes_the_exact_connection() -> None:
    manager = WebSocketConnectionManager()
    old_socket = FakeWebSocket()
    new_socket = FakeWebSocket()
    old = await manager.connect(old_socket, user_id=7)  # type: ignore[arg-type]
    await manager.connect(new_socket, user_id=7)  # type: ignore[arg-type]

    await manager.disconnect(old)
    assert await manager.send_to_user(7, "still here") == 1
    assert old_socket.messages == []
    assert new_socket.messages == ["still here"]


async def test_disconnecting_a_user_closes_every_connection_of_that_user() -> None:
    manager = WebSocketConnectionManager()
    first = FakeWebSocket()
    second = FakeWebSocket()
    other_user = FakeWebSocket()
    await manager.connect(first, user_id=7)  # type: ignore[arg-type]
    await manager.connect(second, user_id=7)  # type: ignore[arg-type]
    await manager.connect(other_user, user_id=8)  # type: ignore[arg-type]

    kicked = await manager.disconnect_user(7, reason="登录状态已失效")

    assert kicked == 2
    assert await manager.has_user(7) is False
    assert first.close_args == {"code": POLICY_VIOLATION, "reason": "登录状态已失效"}
    assert second.close_args == {"code": POLICY_VIOLATION, "reason": "登录状态已失效"}
    assert other_user.close_args is None
    assert await manager.connection_count(8) == 1


async def test_online_user_ids_lists_users_holding_a_connection() -> None:
    manager = WebSocketConnectionManager()
    await manager.connect(FakeWebSocket(), user_id=7)  # type: ignore[arg-type]
    connection = await manager.connect(FakeWebSocket(), user_id=8)  # type: ignore[arg-type]

    assert await manager.online_user_ids() == {7, 8}

    await manager.disconnect(connection)

    assert await manager.online_user_ids() == {7}


async def test_failed_connections_are_removed_after_send() -> None:
    manager = WebSocketConnectionManager()
    broken = FakeWebSocket(fail_send=True)
    await manager.connect(broken, user_id=7)  # type: ignore[arg-type]

    assert await manager.send_to_user(7, "hello") == 0
    assert await manager.has_user(7) is False


async def test_a_stuck_close_does_not_hold_up_the_other_failed_connections() -> None:
    manager = WebSocketConnectionManager()
    gate = asyncio.Event()
    # 只数清理发起的那次关闭：写协程自己发现连接坏掉时也会关一次，两者的 reason 不同
    cleanup_closes: list[str] = []

    class StuckCloseWebSocket(FakeWebSocket):
        async def close(self, **kwargs: Any) -> None:
            if kwargs.get("reason") == "消息发送失败":
                cleanup_closes.append(kwargs["reason"])
            await gate.wait()
            await super().close(**kwargs)

    first = StuckCloseWebSocket(fail_send=True)
    second = StuckCloseWebSocket(fail_send=True)
    await manager.connect(first, user_id=7)  # type: ignore[arg-type]
    await manager.connect(second, user_id=7)  # type: ignore[arg-type]

    sending = asyncio.create_task(manager.send_to_user(7, "hello"))
    for _ in range(50):
        if len(cleanup_closes) == 2:
            break
        await asyncio.sleep(0)

    # 串行清理时第一条会卡在 close 里，第二条永远进不来，这里只会是 1
    assert len(cleanup_closes) == 2

    gate.set()
    assert await sending == 0
    assert await manager.has_user(7) is False


async def test_broadcast_reaches_every_connection_and_close_all_cleans_up() -> None:
    manager = WebSocketConnectionManager()
    first = FakeWebSocket()
    second = FakeWebSocket()
    await manager.connect(first, user_id=7)  # type: ignore[arg-type]
    await manager.connect(second, user_id=8)  # type: ignore[arg-type]

    assert await manager.broadcast("notice") == 2
    await manager.close_all()

    assert first.messages == ["notice"]
    assert second.messages == ["notice"]
    assert first.close_args == {"code": 1012, "reason": "WebSocket 服务正在关闭"}
    assert second.close_args == {"code": 1012, "reason": "WebSocket 服务正在关闭"}
    assert await manager.connection_count() == 0


async def test_slow_client_send_times_out_and_is_removed() -> None:
    manager = WebSocketConnectionManager()
    blocked = FakeWebSocket(send_gate=asyncio.Event())
    await manager.connect(blocked, user_id=7, send_timeout=0.01)  # type: ignore[arg-type]

    assert await manager.send_to_user(7, "hello") == 0
    assert await manager.has_user(7) is False
    assert blocked.close_args is not None
    assert blocked.close_args["code"] == 1013


async def test_outbound_buffer_rejects_a_slow_client_before_memory_grows() -> None:
    manager = WebSocketConnectionManager()
    gate = asyncio.Event()
    blocked = FakeWebSocket(send_gate=gate)
    connection = await manager.connect(  # type: ignore[arg-type]
        blocked,
        user_id=7,
        buffer_size_limit=4,
    )

    first_send = asyncio.create_task(connection.send_text("1234"))
    await asyncio.sleep(0)
    with pytest.raises(WebSocketBufferFull):
        await connection.send_text("5")

    gate.set()
    await first_send
    await manager.disconnect(connection)


async def test_an_oversized_message_is_rejected_without_blaming_the_client() -> None:
    manager = WebSocketConnectionManager()
    socket = FakeWebSocket()
    connection = await manager.connect(socket, user_id=7, buffer_size_limit=8)  # type: ignore[arg-type]

    with pytest.raises(WebSocketMessageTooLarge):
        await connection.send_text("这条消息明显超过八个字节")

    assert await manager.send_to_user(7, "这条消息明显超过八个字节") == 0
    assert socket.close_args is None
    assert await manager.connection_count(7) == 1


async def test_an_oversized_broadcast_leaves_healthy_connections_online() -> None:
    manager = WebSocketConnectionManager()
    first = FakeWebSocket()
    second = FakeWebSocket()
    await manager.connect(first, user_id=7, buffer_size_limit=8)  # type: ignore[arg-type]
    await manager.connect(second, user_id=8, buffer_size_limit=8)  # type: ignore[arg-type]

    assert await manager.broadcast("超过八个字节的一条广播") == 0

    assert await manager.online_user_ids() == {7, 8}
    assert await manager.broadcast("ok") == 2


async def test_disconnect_releases_a_sender_waiting_on_the_writer() -> None:
    manager = WebSocketConnectionManager()
    blocked = FakeWebSocket(send_gate=asyncio.Event())
    connection = await manager.connect(blocked, user_id=7)  # type: ignore[arg-type]
    sending = asyncio.create_task(connection.send_text("pending"))
    await asyncio.sleep(0)

    await manager.disconnect(connection)

    with pytest.raises((asyncio.CancelledError, WebSocketSendError)):
        await sending
