"""Server-Sent Events。两种用法，别混：

1. **会话作用域的通知通道**（``handler.py``）：握手认证在 ``app.api.sse``，连接注册表和
   业务推送入口在 ``app.infra.realtime``。业务代码不需要 import 这个包，发消息一律走
   ``send_to_user``，用户连的是 SSE 还是 WebSocket 由他自己决定。
2. **请求作用域的文本流**（``response.py``）：一次请求一条流，只发给发起它的调用方，用于
   逐字输出这类场景。它不碰注册表，两者的取舍见该模块的 docstring。
"""

from app.infra.sse.handler import SseHandlerOptions, sse_events
from app.infra.sse.response import TextStreamOptions, text_event_stream
from app.infra.sse.sink import SseSink
from app.infra.sse.stream import SSE_HEADERS

__all__ = [
    "SSE_HEADERS",
    "SseHandlerOptions",
    "SseSink",
    "TextStreamOptions",
    "sse_events",
    "text_event_stream",
]
