"""WebSocket 基础设施。

业务代码通常只需要 ``send_to_user`` / ``send_to_users`` / ``send_to_all``；连接注册、
Redis 订阅和关闭顺序由应用启动层负责。
"""

from app.infra.websocket.manager import ManagedConnection, WebSocketConnectionManager
from app.infra.websocket.models import WebSocketDelivery, encode_websocket_message
from app.infra.websocket.runtime import (
    close_websocket,
    get_websocket_manager,
    send_to_all,
    send_to_user,
    send_to_users,
    set_websocket_manager,
    start_websocket,
)

__all__ = [
    "ManagedConnection",
    "WebSocketConnectionManager",
    "WebSocketDelivery",
    "close_websocket",
    "encode_websocket_message",
    "get_websocket_manager",
    "send_to_all",
    "send_to_user",
    "send_to_users",
    "set_websocket_manager",
    "start_websocket",
]
