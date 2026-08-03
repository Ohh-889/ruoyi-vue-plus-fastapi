"""text/event-stream 的帧格式化。

有意不发 ``id:`` 字段。发了它浏览器重连时会带上 Last-Event-ID，意思是"从这条之后接着给
我"，而底层 Redis Pub/Sub 是至多一次、不留历史的，服务端根本补不出断线期间漏掉的消息。
给一个兑现不了的续传承诺，比不给更糟。
"""

from __future__ import annotations

import json

# 业务消息统一走这个事件名，前端 addEventListener("message") 或 onmessage 都能收到。
MESSAGE_EVENT = "message"
# 连接就绪，data 是带 Code.CONNECTED 的信封。给独立事件名而不是混进 message，是为了让
# 前端的 onmessage 只需要处理业务数据，不用先分辨"这条是不是协议消息"。
READY_EVENT = "ready"
# 服务端主动结束这条连接，data 是 {"code": ..., "reason": ...}。
CLOSE_EVENT = "close"

# 响应头。SSE 最常见的线上故障是"本地好好的，上了生产收不到消息"，几乎都出在这三行上：
# 反代默认会缓冲响应体，攒够一块才转发，事件流因此卡住。X-Accel-Buffering 是 Nginx 的
# 关闭开关，no-transform 拦住中间层的压缩改写。
SSE_HEADERS = {
    "Cache-Control": "no-cache, no-transform",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


def format_comment(text: str) -> str:
    """注释行。客户端不会当成事件，用来探活和顶开代理的空闲超时。"""
    return f": {text}\n\n"


def format_retry(milliseconds: int) -> str:
    """告诉 EventSource 断线后隔多久重连。不发的话浏览器用自己的默认值（通常 3 秒）。"""
    return f"retry: {milliseconds}\n\n"


def format_event(event: str, data: str) -> str:
    """一条事件。data 逐行加前缀：含换行的消息不拆行，浏览器只会收到第一行。"""
    body = "".join(f"data: {line}\n" for line in data.split("\n"))
    return f"event: {event}\n{body}\n"


def format_close(code: int, reason: str) -> str:
    """结束事件。

    SSE 没有关闭帧，服务端单方面断流只会让 EventSource 自动重连，停不下来。所以关闭码
    改从消息体送出去，由前端决定是 ``es.close()`` 还是重连 —— 具体哪个码对应哪种，见
    ``app.infra.realtime.constants``。
    """
    return format_event(CLOSE_EVENT, json.dumps({"code": code, "reason": reason}))
