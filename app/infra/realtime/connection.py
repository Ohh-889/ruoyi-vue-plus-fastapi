"""与传输方式无关的单连接出站通道。

一条连接的出站缓冲、背压判定和写协程都在这里，WebSocket 和 SSE 各自只提供一个
``ConnectionSink``：怎么把一段文本交出去、怎么关闭。慢客户端的判定规则因此只有一份。
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Protocol
from uuid import uuid4

import structlog

from app.infra.realtime.constants import TRY_AGAIN_LATER

logger = structlog.get_logger(__name__)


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

    # 握手收尾。WebSocket 在这里 accept，SSE 什么都不做（响应头归接口层发）。
    # 由注册表在登记之前调，实现方不用自己判断调过没有。
    async def open(self) -> None: ...

    # 把一段文本交给传输。只会被这条连接的写协程串行调用，实现方不需要自己加锁。
    # 发不出去要抛异常，别静默丢——上层靠异常判定慢客户端。
    async def send_text(self, text: str) -> None: ...

    # 结束这条连接，并且尽量把 code 和 reason 送到前端。
    # 可能在连接已经断掉之后被调到，实现方要能重复调用而不炸。
    async def close(self, *, code: int, reason: str) -> None: ...


@dataclass(slots=True)
class _OutboundMessage:
    """排在出站队列里的一条消息。"""

    text: str
    # UTF-8 字节数，算好一次带着走。出队时要拿它回冲 _pending_bytes，那时再算一遍等于
    # 每条消息编码两次。
    size: int
    # 写协程发完之后拿它唤醒等在 send_text 里的调用方。有这个 Future，send_text 返回就
    # 意味着"已经交给传输端了"，而不只是"排上队了"——群发的成功计数靠这个语义才有意义。
    delivered: asyncio.Future[None]


@dataclass(slots=True)
class ManagedConnection:
    # 连接自己的身份，不由调用方指定，避免两条连接拿到同一个 id 后互相顶掉注册表里的位置
    id: str = field(default_factory=lambda: uuid4().hex, init=False)
    user_id: int
    # 这条连接属于哪个租户。群发按它过滤，见 ConnectionRegistry.broadcast。
    tenant_id: str
    # 传输端。这个类不知道自己是 WebSocket 还是 SSE，背压和慢客户端判定因此只有一份实现。
    sink: ConnectionSink
    # "websocket" / "sse"。只用于日志和写协程的名字，好让 asyncio 的任务列表看得懂。
    transport: str
    # 单条消息交给 sink 的超时。慢客户端就是在这里被判出来的。
    send_timeout: float
    # 等待发送的累计字节上限。也是单条消息的上限：比它还大的消息再空闲的连接也发不出去。
    buffer_size_limit: int
    # 等待发送的条数上限。和字节数双限制，几万条小消息同样能撑爆内存。
    queue_size_limit: int
    # 出站队列。有界，满了 send_text 直接抛 OutboundBufferFull 而不是阻塞——群发不能被
    # 一条慢连接拖住。
    _queue: asyncio.Queue[_OutboundMessage] = field(init=False)
    # 唯一的写协程。串行发送保证同一条连接上的消息顺序，也让 sink 不需要自己加锁。
    _writer: asyncio.Task[None] | None = field(default=None, init=False)
    # 护住 _closed 和 _pending_bytes 这两个跨 await 读改的字段。
    _state_lock: asyncio.Lock = field(default_factory=asyncio.Lock, init=False)
    # 队列里还没发出去的字节数。入队加、发完减，是 buffer_size_limit 的实际计量。
    _pending_bytes: int = field(default=0, init=False)
    # 关过之后 send_text 一律抛错，不再往队列里塞。
    _closed: bool = field(default=False, init=False)

    def __post_init__(self) -> None:
        # 队列要在事件循环上建，所以放这里而不是字段默认值
        self._queue = asyncio.Queue(maxsize=self.queue_size_limit)

    def start(self) -> None:
        """起写协程。注册表在登记这条连接时调，调用方不用自己管。

        任务名带上传输和 connection_id：排查连接泄漏时 asyncio 的任务列表能直接指到
        具体哪条连接没关掉。
        """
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
        # 写协程发完之后 set_result 它，这个函数才返回。返回即"已经交给传输端了"。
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
        """停掉写协程并把还在等的调用方全部唤醒。不碰传输端，摘连接时用。

        `writer is not asyncio.current_task()` 那个判断是必须的：写协程自己发现连接坏掉
        时也会走到关闭这条路，取消并 await 自己会死锁。
        """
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
        """停写协程，再让传输端把关闭码送到前端。

        关闭失败只记 debug：走到这里连接多半已经没了，而调用方这时正在清理，再抛异常
        只会让清理半途而废、把连接留在注册表里。
        """
        await self.stop()
        try:
            await self.sink.close(code=code, reason=reason)
        except Exception:
            logger.debug(
                "关闭连接失败", transport=self.transport, connection_id=self.id, exc_info=True
            )

    async def _write_messages(self) -> None:
        """出队、发送、唤醒等待方，一直到被取消或者传输端坏掉。

        每条消息的成败都要落到它自己的 `delivered` 上，漏一个就会有调用方永远等在
        send_text 里。所以 try 的三个分支（取消 / 异常 / 成功）都显式处理了那个 Future。
        """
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
                "发送异常",
                transport=self.transport,
                connection_id=self.id,
                user_id=self.user_id,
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
                    "发送异常后关闭连接失败",
                    transport=self.transport,
                    connection_id=self.id,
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
