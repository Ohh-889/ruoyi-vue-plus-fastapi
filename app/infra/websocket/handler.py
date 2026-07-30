"""连接建立后的 WebSocket 消息处理循环。"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from http import HTTPStatus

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
from app.infra.websocket.manager import (
    ManagedConnection,
    WebSocketBufferFull,
    WebSocketConnectionManager,
)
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
    try:
        # connect() 之后的所有代码都必须在 try 里：漏在外面的话，那几行一旦抛异常，
        # finally 不执行，连接和它的写协程会一直挂到进程退出。
        logger.info(
            "WebSocket 已连接 connection_id=%s user_id=%s",
            connection.id,
            principal.user_id,
        )
        loop = asyncio.get_running_loop()
        next_auth_check = loop.time() + options.auth_check_interval
        while True:
            expires_in = (principal.expires_at - datetime.now(UTC)).total_seconds()
            if expires_in <= 0:
                await connection.close(code=TOKEN_STALE, reason="登录已过期")
                return
            if loop.time() >= next_auth_check:
                try:
                    principal = await validate_session()
                except WebSocketCredentialStale:
                    await connection.close(code=TOKEN_STALE, reason="令牌已轮换")
                    return
                except WebSocketSessionInvalid:
                    await connection.close(code=POLICY_VIOLATION, reason="登录状态已失效")
                    return
                except Exception:
                    logger.exception("WebSocket 会话复核服务异常")
                    await connection.close(code=INTERNAL_ERROR, reason="WebSocket 服务异常")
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
            if not await _handle_text_message(
                connection,
                message,
                publish_message=publish_message,
                max_message_size=options.max_message_size,
            ):
                return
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


async def _handle_text_message(
    connection: ManagedConnection,
    message: str,
    *,
    publish_message: MessagePublisher,
    max_message_size: int,
) -> bool:
    """处理一条文本消息，返回是否继续接收。返回 False 时连接已经关掉了。"""
    size = len(message.encode())
    if size > max_message_size:
        # 先判大小再记日志，反过来的话一条超限的大消息会被完整写进日志，然后才被拒绝
        logger.warning(
            "WebSocket 消息超过大小限制 connection_id=%s user_id=%s bytes=%s",
            connection.id,
            connection.user_id,
            size,
        )
        await connection.close(code=MESSAGE_TOO_BIG, reason="消息超过大小限制")
        return False
    # 只记长度不记内容。消息体里可能有令牌、密码，落进日志就是明文，operlog 那套按子串
    # 脱敏的机制在这条链路上是不生效的。
    logger.debug(
        "收到 WebSocket 文本消息 connection_id=%s user_id=%s bytes=%s",
        connection.id,
        connection.user_id,
        size,
    )
    if message == PING:
        await connection.send_text(PONG)
        return True
    try:
        data = json.loads(message)
    except json.JSONDecodeError:
        data = None
    if not isinstance(data, dict):
        await connection.send_text(
            encode_websocket_message(
                code=str(HTTPStatus.BAD_REQUEST),
                msg="WebSocket 消息必须是 JSON 对象",
            )
        )
        return True
    # 测试链路：收到业务对象后，用统一信封回发给当前用户的所有在线连接。
    await publish_message([connection.user_id], data)
    return True
