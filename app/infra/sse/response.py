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
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass

from app.infra.sse.stream import format_comment, format_event

logger = logging.getLogger(__name__)

# 一段新产出的文本，data 是 {"text": "..."}。前端把它追加到已有内容后面。
DELTA_EVENT = "delta"
# 正常产出完毕，data 是 {"chunks": n}。
DONE_EVENT = "done"
# 产出中途失败，data 是 {"code": "...", "msg": "..."}。
ERROR_EVENT = "error"

# 流已经开始之后再失败，HTTP 状态码早就发出去了（200），改不了。所以错误只能在流里带回去，
# 而且和别处一样，对外文案是与异常无关的固定句子，真正的原因只进日志。
_FAILED_MESSAGE = "内容生成失败，请重试"

_END = object()


@dataclass(frozen=True, slots=True)
class TextStreamOptions:
    # 空闲多久发一行注释。产出第一个字之前可能要等很久（模型在想），这段时间里没有任何字节
    # 的话，反代会按空闲超时把连接掐掉。
    ping_interval: float = 15.0
    # 待发送的增量条数上限。满了产出端就得等，这就是背压的落点。
    queue_size: int = 32


async def text_event_stream(
    source: AsyncIterator[str],
    *,
    options: TextStreamOptions | None = None,
) -> AsyncIterator[str]:
    """把一串文本增量编码成 ``delta`` / ``done`` / ``error`` 事件流。

    ``source`` 产出的每一段都原样发出去，切多细由调用方决定（一个字、一个词、模型给多少
    就发多少）。空串会被跳过：SSE 里一条空 data 没有意义，只是白占一次往返。
    """
    options = options or TextStreamOptions()
    queue: asyncio.Queue[str | object] = asyncio.Queue(maxsize=options.queue_size)
    failure: BaseException | None = None

    async def produce() -> None:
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
