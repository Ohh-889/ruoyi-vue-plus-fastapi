"""把 ManagedConnection 的推，转成响应体生成器的拉。

WebSocket 那边是服务端主动写 socket，SSE 反过来：Starlette 迭代响应体生成器，生成器
yield 什么才发什么。这个 sink 就是两种方向之间的交接点。
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from app.infra.realtime import ConnectionSendError
from app.infra.realtime.constants import SERVICE_RESTART


@dataclass(slots=True)
class SseChunk:
    """交接出来的一段内容。``text`` 为 None 表示这条连接该结束了。"""

    text: str | None
    _handed_off: asyncio.Future[None] | None

    def done(self) -> None:
        """生成器把它交给 Starlette 之后调，唤醒等在 send_text 里的写协程。"""
        if self._handed_off is not None and not self._handed_off.done():
            self._handed_off.set_result(None)


class SseSink:
    """一条 SSE 连接的传输端。

    队列里最多只会积压一条数据：``send_text`` 要等生成器真的把上一条交出去才返回，而
    ManagedConnection 只有一个写协程在调它。真正的缓冲在 ManagedConnection 那边，有条数和
    字节双限制 —— 客户端读得慢，交接就卡住，队列很快填满，慢客户端在那里被判定出来，和
    WebSocket 走的是同一套规则。
    """

    __slots__ = ("_close_info", "_closed", "_queue")

    def __init__(self) -> None:
        self._queue: asyncio.Queue[SseChunk] = asyncio.Queue()
        self._closed = False
        self._close_info: tuple[int, str] = (SERVICE_RESTART, "连接已结束")

    @property
    def close_info(self) -> tuple[int, str]:
        return self._close_info

    async def open(self) -> None:
        # 建流的活儿归接口层：响应头和第一条注释要在 StreamingResponse 里发。
        return None

    async def send_text(self, text: str) -> None:
        if self._closed:
            raise ConnectionSendError("SSE 连接已经关闭")
        handed_off = asyncio.get_running_loop().create_future()
        self._queue.put_nowait(SseChunk(text, handed_off))
        await handed_off

    async def close(self, *, code: int, reason: str) -> None:
        if self._closed:
            return
        self._closed = True
        self._close_info = (code, reason)
        # put_nowait 而不是 await put：关闭一条连接不该被这条连接自己的慢客户端拖住。
        # 队列无界，排在前面那条还没交接的数据仍会先发出去，最后一条消息不会因为关闭丢掉。
        self._queue.put_nowait(SseChunk(None, None))

    async def next_chunk(self) -> SseChunk:
        return await self._queue.get()
