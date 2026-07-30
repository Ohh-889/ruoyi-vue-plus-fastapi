"""当前进程内的 WebSocket 连接管理。"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from uuid import uuid4

from fastapi import WebSocket

from app.infra.websocket.constants import INTERNAL_ERROR, SERVICE_RESTART, TRY_AGAIN_LATER

logger = logging.getLogger(__name__)


class WebSocketSendError(RuntimeError):
    """WebSocket 消息没有成功发送。"""


class WebSocketBufferFull(WebSocketSendError):
    """慢客户端的有界出站缓冲已经用完。"""


@dataclass(slots=True)
class _OutboundMessage:
    text: str
    size: int
    delivered: asyncio.Future[None]


@dataclass(slots=True)
class ManagedConnection:
    id: str
    user_id: int
    websocket: WebSocket
    send_timeout: float
    buffer_size_limit: int
    queue_size_limit: int
    _queue: asyncio.Queue[_OutboundMessage] = field(init=False)
    _writer: asyncio.Task[None] | None = field(default=None, init=False)
    _state_lock: asyncio.Lock = field(default_factory=asyncio.Lock, init=False)
    _pending_bytes: int = field(default=0, init=False)
    _closed: bool = field(default=False, init=False)

    def __post_init__(self) -> None:
        self._queue = asyncio.Queue(maxsize=self.queue_size_limit)

    def start(self) -> None:
        self._writer = asyncio.create_task(
            self._write_messages(), name=f"websocket-writer:{self.id}"
        )

    async def send_text(self, message: str) -> None:
        size = len(message.encode())
        loop = asyncio.get_running_loop()
        delivered: asyncio.Future[None] = loop.create_future()
        async with self._state_lock:
            if self._closed:
                raise WebSocketSendError("WebSocket 连接已经关闭")
            if self._queue.full() or self._pending_bytes + size > self.buffer_size_limit:
                raise WebSocketBufferFull("WebSocket 出站缓冲已满")
            self._pending_bytes += size
            self._queue.put_nowait(_OutboundMessage(message, size, delivered))
        await delivered

    async def stop(self) -> None:
        async with self._state_lock:
            self._closed = True
        writer, self._writer = self._writer, None
        if writer is not None and writer is not asyncio.current_task():
            writer.cancel()
            try:
                await writer
            except asyncio.CancelledError:
                pass
        self._fail_pending(WebSocketSendError("WebSocket 连接已经关闭"))

    async def close(self, *, code: int, reason: str) -> None:
        await self.stop()
        try:
            await self.websocket.close(code=code, reason=reason)
        except Exception:
            logger.debug("关闭 WebSocket 连接失败 connection_id=%s", self.id, exc_info=True)

    async def _write_messages(self) -> None:
        try:
            while True:
                outbound = await self._queue.get()
                try:
                    await asyncio.wait_for(
                        self.websocket.send_text(outbound.text),
                        timeout=self.send_timeout,
                    )
                except asyncio.CancelledError:
                    if not outbound.delivered.done():
                        outbound.delivered.cancel()
                    raise
                except Exception as exc:
                    if not outbound.delivered.done():
                        outbound.delivered.set_exception(exc)
                    raise
                else:
                    if not outbound.delivered.done():
                        outbound.delivered.set_result(None)
                finally:
                    async with self._state_lock:
                        self._pending_bytes -= outbound.size
                    self._queue.task_done()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception(
                "WebSocket 发送异常 connection_id=%s user_id=%s",
                self.id,
                self.user_id,
            )
            async with self._state_lock:
                self._closed = True
            self._fail_pending(exc)
            try:
                await self.websocket.close(
                    code=TRY_AGAIN_LATER,
                    reason="客户端接收消息超时",
                )
            except Exception:
                logger.debug(
                    "发送异常后关闭 WebSocket 失败 connection_id=%s",
                    self.id,
                    exc_info=True,
                )

    def _fail_pending(self, exc: BaseException) -> None:
        while True:
            try:
                outbound = self._queue.get_nowait()
            except asyncio.QueueEmpty:
                return
            self._pending_bytes -= outbound.size
            if not outbound.delivered.done():
                outbound.delivered.set_exception(exc)
            self._queue.task_done()


class WebSocketConnectionManager:
    """保存本进程连接，并提供定向发送和群发。

    一个用户对应多个连接，允许多个浏览器、设备和标签页同时在线。断开时按 connection_id
    精确删除，旧连接的清理回调不会误删刚建立的新连接。
    """

    def __init__(self) -> None:
        self._connections: dict[int, dict[str, ManagedConnection]] = {}
        self._lock = asyncio.Lock()

    async def connect(
        self,
        websocket: WebSocket,
        user_id: int,
        *,
        send_timeout: float = 10.0,
        buffer_size_limit: int = 64_000,
        queue_size_limit: int = 100,
    ) -> ManagedConnection:
        await websocket.accept()
        connection = ManagedConnection(
            id=uuid4().hex,
            user_id=user_id,
            websocket=websocket,
            send_timeout=send_timeout,
            buffer_size_limit=buffer_size_limit,
            queue_size_limit=queue_size_limit,
        )
        connection.start()
        async with self._lock:
            self._connections.setdefault(user_id, {})[connection.id] = connection
        return connection

    async def disconnect(self, connection: ManagedConnection) -> None:
        async with self._lock:
            user_connections = self._connections.get(connection.user_id)
            if user_connections is not None:
                user_connections.pop(connection.id, None)
                if not user_connections:
                    self._connections.pop(connection.user_id, None)
        await connection.stop()

    async def has_user(self, user_id: int) -> bool:
        async with self._lock:
            return bool(self._connections.get(user_id))

    async def connection_count(self, user_id: int | None = None) -> int:
        async with self._lock:
            if user_id is not None:
                return len(self._connections.get(user_id, {}))
            return sum(len(connections) for connections in self._connections.values())

    async def send_to_user(self, user_id: int, message: str) -> int:
        connections = await self._snapshot(user_id)
        return await self._send(connections, message)

    async def broadcast(self, message: str) -> int:
        connections = await self._snapshot()
        return await self._send(connections, message)

    async def close_all(self) -> None:
        async with self._lock:
            connections = [
                connection
                for user_connections in self._connections.values()
                for connection in user_connections.values()
            ]
            self._connections.clear()
        await asyncio.gather(
            *(
                connection.close(code=SERVICE_RESTART, reason="WebSocket 服务正在关闭")
                for connection in connections
            ),
            return_exceptions=True,
        )

    async def _snapshot(self, user_id: int | None = None) -> list[ManagedConnection]:
        async with self._lock:
            if user_id is not None:
                return list(self._connections.get(user_id, {}).values())
            return [
                connection
                for connections in self._connections.values()
                for connection in connections.values()
            ]

    async def _send(self, connections: list[ManagedConnection], message: str) -> int:
        if not connections:
            return 0
        results = await asyncio.gather(
            *(connection.send_text(message) for connection in connections),
            return_exceptions=True,
        )
        failed = [
            (connection, result)
            for connection, result in zip(connections, results, strict=True)
            if isinstance(result, BaseException)
        ]
        for connection, error in failed:
            code = (
                TRY_AGAIN_LATER
                if isinstance(error, WebSocketBufferFull | TimeoutError)
                else INTERNAL_ERROR
            )
            reason = "客户端接收速度过慢" if code == TRY_AGAIN_LATER else "消息发送失败"
            await connection.close(code=code, reason=reason)
            await self.disconnect(connection)
        return len(connections) - len(failed)
