"""WebSocket 传输。

握手认证在 ``app.api.websocket``，连接注册表和业务推送入口在 ``app.infra.realtime``。
这个包只负责 WebSocket 自己的事：怎么把消息交给 socket，以及连上之后的收消息循环。
"""

from app.infra.websocket.handler import (
    MessagePublisher,
    WebSocketHandlerOptions,
    handle_websocket,
)
from app.infra.websocket.sink import WebSocketSink

__all__ = [
    "MessagePublisher",
    "WebSocketHandlerOptions",
    "WebSocketSink",
    "handle_websocket",
]
