"""连接建立后的 WebSocket 消息处理循环。"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import WebSocket, WebSocketDisconnect

from app.infra.websocket.constants import (
    INTERNAL_ERROR,
    MESSAGE_TOO_BIG,
    PING,
    POLICY_VIOLATION,
    PONG,
    TOKEN_STALE,
    TRY_AGAIN_LATER,
)
from app.infra.websocket.manager import WebSocketBufferFull, WebSocketConnectionManager
from app.infra.websocket.models import encode_websocket_message

logger = logging.getLogger(__name__)


class WebSocketSessionInvalid(Exception):
    """长连接绑定的登录会话已经结束，重连也连不上了。"""


class WebSocketCredentialStale(Exception):
    """凭据不能用了，但这次登录还活着。前端换新令牌重连就行。"""


@dataclass(frozen=True, slots=True)
class WebSocketPrincipal:
    """WebSocket 基础设施需要的最小登录身份。"""

    user_id: int
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class WebSocketHandlerOptions:
    max_message_size: int
    send_timeout: float
    outbound_queue_size: int
    outbound_buffer_size: int
    auth_check_interval: float


SessionValidator = Callable[[], Awaitable[WebSocketPrincipal]]
MessagePublisher = Callable[[Iterable[int], object], Awaitable[int]]


async def handle_websocket(
    websocket: WebSocket,
    *,
    principal: WebSocketPrincipal,
    validate_session: SessionValidator,
    manager: WebSocketConnectionManager,
    publish_message: MessagePublisher,
    options: WebSocketHandlerOptions,
) -> None:
    """注册连接并处理消息，直到客户端断开或会话失效。"""
    connection = await manager.connect(
        websocket,
        principal.user_id,
        send_timeout=options.send_timeout,
        buffer_size_limit=options.outbound_buffer_size,
        queue_size_limit=options.outbound_queue_size,
    )
    logger.info(
        "WebSocket 已连接 connection_id=%s user_id=%s",
        connection.id,
        principal.user_id,
    )
    loop = asyncio.get_running_loop()
    next_auth_check = loop.time() + options.auth_check_interval
    try:
        while True:
            expires_in = (principal.expires_at - datetime.now(UTC)).total_seconds()
            if expires_in <= 0:
                await websocket.close(code=TOKEN_STALE, reason="登录已过期")
                return
            if loop.time() >= next_auth_check:
                try:
                    principal = await validate_session()
                except WebSocketCredentialStale:
                    await websocket.close(code=TOKEN_STALE, reason="令牌已轮换")
                    return
                except WebSocketSessionInvalid:
                    await websocket.close(code=POLICY_VIOLATION, reason="登录状态已失效")
                    return
                except Exception:
                    logger.exception("WebSocket 会话复核服务异常")
                    await websocket.close(code=INTERNAL_ERROR, reason="WebSocket 服务异常")
                    return
                next_auth_check = loop.time() + options.auth_check_interval
                continue

            timeout = min(expires_in, next_auth_check - loop.time())
            try:
                event = await asyncio.wait_for(websocket.receive(), timeout=timeout)
            except TimeoutError:
                continue

            if event["type"] == "websocket.disconnect":
                raise WebSocketDisconnect(
                    code=event.get("code", 1000),
                    reason=event.get("reason"),
                )
            if event.get("bytes") is not None:
                # 对齐 Spring AbstractWebSocketHandler 的空实现：忽略，不转发，也不关闭连接。
                logger.debug(
                    "忽略 WebSocket 二进制消息 connection_id=%s user_id=%s",
                    connection.id,
                    principal.user_id,
                )
                continue
            message = event.get("text")
            if message is None:
                continue
            logger.info(
                "收到 WebSocket 文本消息 connection_id=%s user_id=%s bytes=%s message=%s",
                connection.id,
                principal.user_id,
                len(message.encode()),
                message,
            )
            if len(message.encode()) > options.max_message_size:
                await websocket.close(code=MESSAGE_TOO_BIG, reason="消息超过大小限制")
                return
            if message == PING:
                await connection.send_text(PONG)
                continue
            try:
                data = json.loads(message)
            except json.JSONDecodeError:
                await connection.send_text(
                    encode_websocket_message(
                        code="400",
                        msg="WebSocket 消息必须是 JSON 对象",
                    )
                )
                continue
            if not isinstance(data, dict):
                await connection.send_text(
                    encode_websocket_message(
                        code="400",
                        msg="WebSocket 消息必须是 JSON 对象",
                    )
                )
                continue
            # 测试链路：收到业务对象后，用统一信封回发给当前用户的所有在线连接。
            await publish_message([principal.user_id], data)
    except WebSocketDisconnect:
        pass
    except (TimeoutError, WebSocketBufferFull):
        logger.warning(
            "WebSocket 客户端接收过慢 connection_id=%s user_id=%s",
            connection.id,
            principal.user_id,
        )
        await connection.close(code=TRY_AGAIN_LATER, reason="客户端接收速度过慢")
    except Exception:
        logger.exception(
            "WebSocket 传输异常 connection_id=%s user_id=%s",
            connection.id,
            principal.user_id,
        )
        await connection.close(code=INTERNAL_ERROR, reason="WebSocket 传输异常")
    finally:
        await manager.disconnect(connection)
        logger.info(
            "WebSocket 已断开 connection_id=%s user_id=%s",
            connection.id,
            principal.user_id,
        )
