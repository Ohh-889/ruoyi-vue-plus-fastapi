"""把一次请求的文本增量流式发回给调用方。

和 ``handler.py`` 那条长连接是两件事，别混：

- 那条是**会话作用域**的通知通道，一个用户的所有连接都会收到同一条消息，靠注册表扇出。
- 这条是**请求作用域**的，一次请求一条流，只发给发起它的那个调用方，产出完就结束。

用注册表发逐字输出是错的：用户在手机上也开着页面的话，那边会跟着一起刷字；而且跨实例
转发是至多一次、不保证顺序的，token 顺序一乱内容就废了。

慢客户端的处理也相反。通知那边读得慢就踢掉（一条通知丢了无所谓），这里读得慢要让产出端
停下来等——有界队列满了 ``put`` 自己会阻塞，生成侧自然降速，一个字都不会丢。
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass

import structlog

from app.infra.sse.stream import format_comment, format_event

logger = structlog.get_logger(__name__)

# 一段新产出的文本，data 是 {"text": "..."}。前端把它追加到已有内容后面。
DELTA_EVENT = "delta"
# 正常产出完毕，data 是 {"chunks": n}。
DONE_EVENT = "done"
# 产出中途失败，data 是 {"code": "...", "msg": "..."}。
ERROR_EVENT = "error"

# 流已经开始之后再失败，HTTP 状态码早就发出去了（200），改不了。所以错误只能在流里带回去，
# 而且和别处一样，对外文案是与异常无关的固定句子，真正的原因只进日志。
_FAILED_MESSAGE = "内容生成失败，请重试"

# 队列里的结束标记。用哨兵对象而不是 None：产出端可能合法地产出空串或 None，用它们当
# 标记会让内容提前截断。
_END = object()


@dataclass(frozen=True, slots=True)
class TextStreamOptions:
    # 空闲多久发一行注释。产出第一个字之前可能要等很久（模型在想），这段时间里没有任何字节
    # 的话，反代会按空闲超时把连接掐掉。
    ping_interval: float = 15.0
    # 待发送的增量条数上限。满了产出端就得等，这就是背压的落点。
    queue_size: int = 32


async def text_event_stream(
    # 内容来源，产出多细由它决定。接真实模型时换成模型 SDK 的流式响应，这一层不用改。
    source: AsyncIterator[str],
    *,
    options: TextStreamOptions | None = None,
) -> AsyncIterator[str]:
    """把一串文本增量编码成 ``delta`` / ``done`` / ``error`` 事件流。

    ``source`` 产出的每一段都原样发出去，切多细由调用方决定（一个字、一个词、模型给多少
    就发多少）。空串会被跳过：SSE 里一条空 data 没有意义，只是白占一次往返。
    """
    options = options or TextStreamOptions()
    # 有界队列。满了 produce 里的 put 会阻塞，产出端自然降速，一个字都不会丢 —— 和通知
    # 那条链路相反，那边读得慢是直接踢掉。
    queue: asyncio.Queue[str | object] = asyncio.Queue(maxsize=options.queue_size)
    # 产出端的异常先存这里，等队列排空之后再发 error 事件。当场发的话，已经排在队列里的
    # 内容会被丢掉，前端看到的是残缺的一半内容加一个错误。
    failure: BaseException | None = None

    async def produce() -> None:
        """把 source 的产出搬进队列，结束或出错都以 _END 收尾。

        独立成一个任务，是为了让消费侧能在等内容的同时按时发心跳。
        """
        nonlocal failure
        try:
            async for piece in source:
                if piece:
                    await queue.put(piece)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            failure = exc
        finally:
            await queue.put(_END)

    producer = asyncio.create_task(produce(), name="sse-text-producer")
    # 已经发出去的段数，done 事件带上它，前端能自查有没有漏收
    delivered = 0
    try:
        while True:
            try:
                item = await asyncio.wait_for(queue.get(), timeout=options.ping_interval)
            except TimeoutError:
                yield format_comment("ping")
                continue
            if item is _END:
                break
            delivered += 1
            yield format_event(DELTA_EVENT, json.dumps({"text": item}, ensure_ascii=False))

        if failure is not None:
            logger.error("SSE 文本流产出失败", exc_info=failure)
            yield format_event(
                ERROR_EVENT,
                json.dumps({"code": "500", "msg": _FAILED_MESSAGE}, ensure_ascii=False),
            )
            return
        yield format_event(DONE_EVENT, json.dumps({"chunks": delivered}))
    finally:
        # 客户端中途走人时这里跑在被取消的任务里，产出端必须跟着停，否则它会一直算下去，
        # 算完还卡在一个再也没人取的队列上。
        producer.cancel()
