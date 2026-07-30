"""当前进程内的 WebSocket 连接管理。"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from uuid import uuid4

from fastapi import WebSocket

from app.infra.websocket.constants import (
    INTERNAL_ERROR,
    POLICY_VIOLATION,
    SERVICE_RESTART,
    TRY_AGAIN_LATER,
)

logger = logging.getLogger(__name__)


class WebSocketSendError(RuntimeError):
    """WebSocket 消息没有成功发送。"""


class WebSocketBufferFull(WebSocketSendError):
    """慢客户端的有界出站缓冲已经用完。"""


class WebSocketMessageTooLarge(WebSocketSendError):
    """单条消息超过了整个出站缓冲的预算，再空闲的连接也发不出去。

    和 WebSocketBufferFull 分开，是因为责任方不同：缓冲满是客户端读得太慢，这个是服务端
    推了一条超预算的消息，跟连接快慢无关。混成一种，一次群发会把所有在线连接都当成慢客户端
    踢掉，日志里还全是"客户端接收速度过慢"，排查方向直接被带偏。
    """


@dataclass(slots=True)
class _OutboundMessage:
    text: str
    size: int
    delivered: asyncio.Future[None]


@dataclass(slots=True)
class ManagedConnection:
    # 连接自己的身份，不由调用方指定，避免两条连接拿到同一个 id 后互相顶掉注册表里的位置
    id: str = field(default_factory=lambda: uuid4().hex, init=False)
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

    async def send_text(self, message: str, *, size: int | None = None) -> None:
        """排队等写协程发出去，返回时消息已经写进 socket。

        size 是 message 的 UTF-8 字节数。群发时同一条消息要发给成千上万条连接，让每条连接
        各编码一遍纯属白烧，所以允许调用方算好一次传进来。
        """
        if size is None:
            size = len(message.encode())
        loop = asyncio.get_running_loop()
        delivered: asyncio.Future[None] = loop.create_future()
        async with self._state_lock:
            if self._closed:
                raise WebSocketSendError("WebSocket 连接已经关闭")
            if size > self.buffer_size_limit:
                raise WebSocketMessageTooLarge(
                    f"单条 WebSocket 消息 {size} 字节，超过出站缓冲上限 {self.buffer_size_limit}"
                )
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
        async with self._state_lock:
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
        """清空队列并把等待方全部唤醒。必须持有 _state_lock 调用，它会改 _pending_bytes。"""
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

    async def disconnect(
        self,
        connection: ManagedConnection,
        *,
        code: int | None = None,
        reason: str = "",
    ) -> None:
        """摘除连接并停止它的写协程，给了 code 就顺带关闭 socket。

        主动踢连接时必须走 code 这条路，先摘再关：反过来先关后摘的话，两步之间连接
        已经关了却还留在注册表里，并发的群发会选中它、发失败、再走一遍清理。
        """
        async with self._lock:
            user_connections = self._connections.get(connection.user_id)
            if user_connections is not None:
                user_connections.pop(connection.id, None)
                if not user_connections:
                    self._connections.pop(connection.user_id, None)
        if code is None:
            await connection.stop()
        else:
            await connection.close(code=code, reason=reason)

    async def disconnect_user(
        self,
        user_id: int,
        *,
        code: int = POLICY_VIOLATION,
        reason: str = "",
    ) -> int:
        """踢掉该用户在本进程的全部连接，返回踢掉的条数。

        默认用 1008 而不是 1007：前端拿到 1008 会停止重连，用于登出、封禁、会话失效这类
        "这次登录已经结束"的场景。只作用于本进程，多实例下要广播一条踢人指令。
        """
        async with self._lock:
            connections = list(self._connections.pop(user_id, {}).values())
        await asyncio.gather(
            *(connection.close(code=code, reason=reason) for connection in connections),
            return_exceptions=True,
        )
        return len(connections)

    async def online_user_ids(self) -> set[int]:
        """本进程当前有连接的用户 id。

        返回的是拷贝，调用方遍历期间连接增减都不受影响；这也意味着它只是一张瞬时快照。
        多实例部署时它不等于全站在线用户，那份数据要各实例上报到 redis 再汇总。
        """
        async with self._lock:
            return set(self._connections)

    async def has_user(self, user_id: int) -> bool:
        async with self._lock:
            return bool(self._connections.get(user_id))

    async def connection_count(self, user_id: int | None = None) -> int:
        async with self._lock:
            if user_id is not None:
                return len(self._connections.get(user_id, {}))
            return sum(len(connections) for connections in self._connections.values())

    async def send_to_user(self, user_id: int, message: str) -> int:
        """发给该用户在本进程的全部连接，返回发送成功的连接数。

        只覆盖本进程。多实例部署要让其他机器上的连接也收到，走 runtime 的 send_to_users。
        """
        connections = await self._snapshot(user_id)
        return await self._send(connections, message)

    async def broadcast(self, message: str) -> int:
        """发给本进程的全部在线连接，返回发送成功的连接数。

        同样只覆盖本进程，跨实例走 runtime 的 send_to_all。
        """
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
        """把目标连接拷成列表，让后续的发送可以在锁外进行。

        发送要 await，而 connect / disconnect 随时会改这两层字典。持锁发送会让一个慢客户端
        堵住进程里所有的连接操作；直接遍历原字典发送，则会在中途撞上 dictionary changed
        size during iteration。拷贝的代价是可能发给一条刚断开的连接，那条会以
        WebSocketSendError 结束，由 _send 顺手清理掉。
        """
        async with self._lock:
            if user_id is not None:
                return list(self._connections.get(user_id, {}).values())
            return [
                connection
                for connections in self._connections.values()
                for connection in connections.values()
            ]

    async def _send(self, connections: list[ManagedConnection], message: str) -> int:
        """并发发给这批连接，清掉发失败的，返回成功交给 socket 的连接数。

        计数只说明消息已经写进 socket。WebSocket 没有应用层回执，客户端有没有真的处理，
        这里不知道也不保证。

        gather 必须带 return_exceptions=True：否则第一个异常会立刻上抛，剩下的连接虽然还在
        发，结果却没人收，成功数和清理都会漏。
        """
        if not connections:
            return 0
        size = len(message.encode())
        results = await asyncio.gather(
            *(connection.send_text(message, size=size) for connection in connections),
            return_exceptions=True,
        )
        failed = [
            (connection, result)
            for connection, result in zip(connections, results, strict=True)
            if isinstance(result, BaseException)
        ]
        # 失败的多半是慢客户端，它们的 close 帧同样可能卡住，串行清理会让第一个拖住其余的
        await asyncio.gather(
            *(self._handle_failure(connection, error) for connection, error in failed),
            return_exceptions=True,
        )
        return len(connections) - len(failed)

    async def _handle_failure(self, connection: ManagedConnection, error: BaseException) -> None:
        if isinstance(error, WebSocketMessageTooLarge):
            # 服务端推了超预算的消息，连接本身是好的。踢掉它等于把服务端的 bug 转嫁成
            # 一次全员掉线，而重连之后同样发不出去。
            logger.error(
                "WebSocket 消息超过出站缓冲上限 connection_id=%s user_id=%s: %s",
                connection.id,
                connection.user_id,
                error,
            )
            return
        if isinstance(error, WebSocketBufferFull | TimeoutError):
            code, reason = TRY_AGAIN_LATER, "客户端接收速度过慢"
        else:
            code, reason = INTERNAL_ERROR, "消息发送失败"
        await self.disconnect(connection, code=code, reason=reason)
