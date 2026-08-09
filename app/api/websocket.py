"""WebSocket 路由及认证适配。

握手取参和会话复核的规则和 SSE 共用，在 ``app.api.realtime``。这里只剩 WebSocket 独有的
部分：认证失败要怎么让前端知道。
"""

from __future__ import annotations

import structlog
from fastapi import APIRouter, WebSocket

from app.api.deps import DispatcherDep, RegistryDep
from app.api.realtime import (
    allowed_origin,
    credential,
    header_or_query,
    principal,
    session_validator,
)
from app.config import get_settings
from app.infra.realtime.constants import INTERNAL_ERROR, POLICY_VIOLATION
from app.infra.websocket import WebSocketHandlerOptions, handle_websocket
from app.modules.auth.dependencies import AuthServiceDep
from app.modules.auth.exceptions import AuthError, ClientIdMismatch

logger = structlog.get_logger(__name__)
settings = get_settings()

router = APIRouter(tags=["websocket"])


async def _reject(websocket: WebSocket, code: int, reason: str) -> None:
    """先握手成功再发关闭帧，让前端拿得到关闭码和文案。

    accept 之前调 close，服务器只能把握手回成 HTTP 403，关闭帧根本没机会发出去；浏览器
    的 WebSocket API 也不暴露握手响应，onclose 一律收到 1006，认证失败和网络断线长得一样。
    代价是未认证连接会短暂建立一次，换前端能区分「静默重连」和「跳登录页」。
    """
    await websocket.accept()
    await websocket.close(code=code, reason=reason)


async def websocket_endpoint(
    websocket: WebSocket,
    service: AuthServiceDep,
    registry: RegistryDep,
    dispatcher: DispatcherDep,
) -> None:
    if not allowed_origin(websocket, settings.websocket_allowed_origins):
        await _reject(websocket, POLICY_VIOLATION, "Origin 不在允许列表")
        return

    token = credential(websocket, settings.websocket_token_param)
    if token is None:
        await _reject(websocket, POLICY_VIOLATION, "WebSocket 认证失败")
        return
    try:
        session = await service.resolve_for_connection(
            token,
            client_id=header_or_query(websocket, settings.websocket_client_id_param),
            require_client_id=settings.websocket_client_id_required,
        )
    # ClientIdMismatch 必须排在 AuthError 前面，它是 AuthError 的子类
    except ClientIdMismatch:
        await _reject(websocket, POLICY_VIOLATION, "clientId 与登录会话不匹配")
        return
    except AuthError:
        logger.info("WebSocket 令牌认证失败")
        await _reject(websocket, POLICY_VIOLATION, "WebSocket 认证失败")
        return
    except Exception:
        logger.exception("WebSocket 握手认证服务异常")
        await _reject(websocket, INTERNAL_ERROR, "WebSocket 服务异常")
        return

    await handle_websocket(
        websocket,
        principal=principal(session),
        validate_session=session_validator(service, token),
        registry=registry,
        dispatcher=dispatcher,
        options=WebSocketHandlerOptions(
            max_message_size=settings.websocket_max_message_size,
            send_timeout=settings.websocket_send_timeout_seconds,
            outbound_queue_size=settings.websocket_outbound_queue_size,
            outbound_buffer_size=settings.websocket_outbound_buffer_size,
            auth_check_interval=settings.websocket_auth_check_interval_seconds,
        ),
    )


router.add_api_websocket_route(settings.websocket_path, websocket_endpoint)
