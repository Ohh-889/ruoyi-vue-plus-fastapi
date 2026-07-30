from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app.infra.websocket import WebSocketConnectionManager
from app.infra.websocket.constants import PING, PONG, WEB_SOCKET_TOPIC
from app.infra.websocket.manager import WebSocketBufferFull, WebSocketSendError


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


async def test_failed_connections_are_removed_after_send() -> None:
    manager = WebSocketConnectionManager()
    broken = FakeWebSocket(fail_send=True)
    await manager.connect(broken, user_id=7)  # type: ignore[arg-type]

    assert await manager.send_to_user(7, "hello") == 0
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


async def test_disconnect_releases_a_sender_waiting_on_the_writer() -> None:
    manager = WebSocketConnectionManager()
    blocked = FakeWebSocket(send_gate=asyncio.Event())
    connection = await manager.connect(blocked, user_id=7)  # type: ignore[arg-type]
    sending = asyncio.create_task(connection.send_text("pending"))
    await asyncio.sleep(0)

    await manager.disconnect(connection)

    with pytest.raises((asyncio.CancelledError, WebSocketSendError)):
        await sending
