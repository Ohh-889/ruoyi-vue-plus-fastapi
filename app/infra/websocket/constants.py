"""WebSocket 协议常量，对齐 RuoYi ``WebSocketConstants``。

关闭码是两种传输共用的，定义在 ``app.infra.realtime.constants``，这里重新导出，免得
WebSocket 侧的代码为了一个 1008 去 import 另一个包。
"""

from app.infra.realtime.constants import (
    INTERNAL_ERROR,
    MESSAGE_TOO_BIG,
    POLICY_VIOLATION,
    SERVICE_RESTART,
    TOKEN_STALE,
    TRY_AGAIN_LATER,
)

# 前端心跳命令及服务端响应。都是纯文本，不套信封：每几十秒一个来回，套一层 JSON 只是白烧
# 带宽和解析。SSE 那边没有对应的东西，它是单向的，心跳只能由服务端发注释行。
PING = "ping"
PONG = "pong"

__all__ = [
    "INTERNAL_ERROR",
    "MESSAGE_TOO_BIG",
    "PING",
    "POLICY_VIOLATION",
    "PONG",
    "SERVICE_RESTART",
    "TOKEN_STALE",
    "TRY_AGAIN_LATER",
]
