"""WebSocket 基础设施。

业务代码通常只需要 ``publish_message`` 或 ``publish_all``；连接注册、Redis 订阅和关闭顺序
由应用启动层负责。
"""

from app.infra.websocket.manager import ManagedConnection, WebSocketConnectionManager
from app.infra.websocket.models import WebSocketDelivery, encode_websocket_message
from app.infra.websocket.runtime import (
    close_websocket,
    get_websocket_manager,
    publish_all,
    publish_message,
    send_message,
    start_websocket,
)

__all__ = [
    "ManagedConnection",
    "WebSocketConnectionManager",
    "WebSocketDelivery",
    "close_websocket",
    "encode_websocket_message",
    "get_websocket_manager",
    "publish_all",
    "publish_message",
    "send_message",
    "start_websocket",
]
