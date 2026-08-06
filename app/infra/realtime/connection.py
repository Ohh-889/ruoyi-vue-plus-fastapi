"""与传输方式无关的单连接出站通道。

一条连接的出站缓冲、背压判定和写协程都在这里，WebSocket 和 SSE 各自只提供一个
``ConnectionSink``：怎么把一段文本交出去、怎么关闭。慢客户端的判定规则因此只有一份。
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Protocol
from uuid import uuid4

from app.infra.realtime.constants import TRY_AGAIN_LATER

logger = logging.getLogger(__name__)


class ConnectionSendError(RuntimeError):
    """消息没有成功发送。"""


class OutboundBufferFull(ConnectionSendError):
    """慢客户端的有界出站缓冲已经用完。"""


class OutboundMessageTooLarge(ConnectionSendError):
    """单条消息超过了整个出站缓冲的预算，再空闲的连接也发不出去。

    和 OutboundBufferFull 分开，是因为责任方不同：缓冲满是客户端读得太慢，这个是服务端
    推了一条超预算的消息，跟连接快慢无关。混成一种，一次群发会把所有在线连接都当成慢客户端
    踢掉，日志里还全是"客户端接收速度过慢"，排查方向直接被带偏。
    """


class ConnectionSink(Protocol):
    """一条实时连接的传输端。

    ``close`` 的 code 是 RFC 6455 关闭码：WebSocket 原样写进关闭帧，SSE 没有关闭帧，
    由它自己决定怎么把这个码送到前端。
    """

    async def open(self) -> None: ...

    async def send_text(self, text: str) -> None: ...

    async def close(self, *, code: int, reason: str) -> None: ...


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
    # 这条连接属于哪个租户。群发按它过滤，见 ConnectionRegistry.broadcast。
    tenant_id: str
    sink: ConnectionSink
    transport: str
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
            self._write_messages(), name=f"{self.transport}-writer:{self.id}"
        )

    async def send_text(self, message: str, *, size: int | None = None) -> None:
        """排队等写协程发出去，返回时消息已经交给传输端。

        size 是 message 的 UTF-8 字节数。群发时同一条消息要发给成千上万条连接，让每条连接
        各编码一遍纯属白烧，所以允许调用方算好一次传进来。
        """
        if size is None:
            size = len(message.encode())
        loop = asyncio.get_running_loop()
        delivered: asyncio.Future[None] = loop.create_future()
        async with self._state_lock:
            if self._closed:
                raise ConnectionSendError("连接已经关闭")
            if size > self.buffer_size_limit:
                raise OutboundMessageTooLarge(
                    f"单条消息 {size} 字节，超过出站缓冲上限 {self.buffer_size_limit}"
                )
            if self._queue.full() or self._pending_bytes + size > self.buffer_size_limit:
                raise OutboundBufferFull("出站缓冲已满")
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
            self._fail_pending(ConnectionSendError("连接已经关闭"))

    async def close(self, *, code: int, reason: str) -> None:
        await self.stop()
        try:
            await self.sink.close(code=code, reason=reason)
        except Exception:
            logger.debug(
                "关闭 %s 连接失败 connection_id=%s", self.transport, self.id, exc_info=True
            )

    async def _write_messages(self) -> None:
        try:
            while True:
                outbound = await self._queue.get()
                try:
                    await asyncio.wait_for(
                        self.sink.send_text(outbound.text),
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
                "%s 发送异常 connection_id=%s user_id=%s",
                self.transport,
                self.id,
                self.user_id,
            )
            async with self._state_lock:
                self._closed = True
                self._fail_pending(exc)
            try:
                await self.sink.close(
                    code=TRY_AGAIN_LATER,
                    reason="客户端接收消息超时",
                )
            except Exception:
                logger.debug(
                    "发送异常后关闭 %s 连接失败 connection_id=%s",
                    self.transport,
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
