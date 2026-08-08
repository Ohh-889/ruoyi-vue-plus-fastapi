"""实时推送基础设施：连接注册表、跨实例转发，以及业务调用入口。

业务代码通常只需要 ``send_to_user`` / ``send_to_users`` / ``send_to_all``，不用关心目标
用户连的是 WebSocket 还是 SSE。连接注册、Redis 订阅和关闭顺序由应用启动层负责。

两种传输各自的握手和消息循环在 ``app.infra.websocket`` 和 ``app.infra.sse``。
"""

from app.infra.realtime.connection import (
    ConnectionSendError,
    ConnectionSink,
    ManagedConnection,
    OutboundBufferFull,
    OutboundMessageTooLarge,
)
from app.infra.realtime.dispatcher import (
    DuplicateHandler,
    InboundDispatcher,
    UnsupportedMessageType,
    get_dispatcher,
    set_dispatcher,
)
from app.infra.realtime.inbound import (
    InboundCommand,
    InboundHandler,
    InboundMessage,
    Reply,
)
from app.infra.realtime.models import (
    RealtimeDelivery,
    RealtimeEnvelope,
    encode_message,
    encode_ready,
)
from app.infra.realtime.registry import ConnectionRegistry
from app.infra.realtime.runtime import (
    close_realtime,
    get_registry,
    send_to_all,
    send_to_user,
    send_to_users,
    set_registry,
    start_realtime,
)
from app.infra.realtime.session import (
    CredentialStale,
    RealtimePrincipal,
    SessionInvalid,
    SessionValidator,
)

__all__ = [
    "ConnectionRegistry",
    "ConnectionSendError",
    "ConnectionSink",
    "CredentialStale",
    "DuplicateHandler",
    "InboundCommand",
    "InboundDispatcher",
    "InboundHandler",
    "InboundMessage",
    "ManagedConnection",
    "OutboundBufferFull",
    "OutboundMessageTooLarge",
    "RealtimeDelivery",
    "RealtimeEnvelope",
    "RealtimePrincipal",
    "Reply",
    "SessionInvalid",
    "SessionValidator",
    "UnsupportedMessageType",
    "close_realtime",
    "encode_message",
    "encode_ready",
    "get_dispatcher",
    "get_registry",
    "send_to_all",
    "send_to_user",
    "send_to_users",
    "set_dispatcher",
    "set_registry",
    "start_realtime",
]
