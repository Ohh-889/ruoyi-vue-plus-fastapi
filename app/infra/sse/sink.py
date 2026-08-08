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
    # 生成器交接完之后拿它放行下一条。结束标记那条是 None：没人等它，而且这时写协程
    # 已经停了。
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
        # 无界，但实际最多躺一条数据加一条结束标记：send_text 要等交接完才返回。
        # 无界是 close() 需要的 —— 它用 put_nowait，不能因为队列满而失败。
        self._queue: asyncio.Queue[SseChunk] = asyncio.Queue()
        # 关过之后 send_text 一律抛错，也保证 close 只生效一次。
        self._closed = False
        # 结束时要告诉前端的码和原因。默认值是给"没走 close 就结束了"兜底的，比如进程退出。
        self._close_info: tuple[int, str] = (SERVICE_RESTART, "连接已结束")

    @property
    def close_info(self) -> tuple[int, str]:
        """生成器读它来拼 close 事件。取到结束标记之后才有意义。"""
        return self._close_info

    async def open(self) -> None:
        """什么都不做。建流的活儿归接口层：响应头要在 StreamingResponse 里发。"""
        return None

    async def send_text(self, text: str) -> None:
        """把一段文本交给生成器，等它真的交出去才返回。

        等待是背压的关键：立刻返回的话 ManagedConnection 的 _pending_bytes 会马上归零，
        64KB 那道闸就形同虚设，积压全跑到这个无界队列里。
        """
        if self._closed:
            raise ConnectionSendError("SSE 连接已经关闭")
        handed_off = asyncio.get_running_loop().create_future()
        self._queue.put_nowait(SseChunk(text, handed_off))
        await handed_off

    async def close(self, *, code: int, reason: str) -> None:
        """记下关闭码，并往队列里放一个结束标记让生成器收尾。

        这里不能直接断流：SSE 没有关闭帧，服务端单方面断开只会让 EventSource 自动重连，
        停不下来。码得从消息体送出去，由前端决定停还是重连。
        """
        if self._closed:
            return
        self._closed = True
        self._close_info = (code, reason)
        # put_nowait 而不是 await put：关闭一条连接不该被这条连接自己的慢客户端拖住。
        # 队列无界，排在前面那条还没交接的数据仍会先发出去，最后一条消息不会因为关闭丢掉。
        self._queue.put_nowait(SseChunk(None, None))

    async def next_chunk(self) -> SseChunk:
        """生成器用它取下一段。`text` 是 None 表示该结束了。

        只有生成器一个消费者，所以不用管并发取。
        """
        return await self._queue.get()
