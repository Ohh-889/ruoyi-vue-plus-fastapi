"""WebSocket 路由及认证适配。"""

from __future__ import annotations

import logging
from functools import lru_cache

from fastapi import APIRouter, WebSocket

from app.api.deps import PublisherDep, WebSocketManagerDep
from app.config import get_settings
from app.infra.websocket.constants import INTERNAL_ERROR, POLICY_VIOLATION
from app.infra.websocket.handler import (
    WebSocketCredentialStale,
    WebSocketHandlerOptions,
    WebSocketPrincipal,
    WebSocketSessionInvalid,
    handle_websocket,
)
from app.modules.auth.dependencies import AuthServiceDep
from app.modules.auth.exceptions import AccessTokenRotated, AuthError, ClientIdMismatch
from app.modules.auth.session import AuthSession

logger = logging.getLogger(__name__)
settings = get_settings()

router = APIRouter(tags=["websocket"])


@lru_cache(maxsize=1)
def _origin_allowlist(raw: str) -> frozenset[str]:
    return frozenset(item.strip() for item in raw.split(",") if item.strip())


def _allowed_origin(websocket: WebSocket) -> bool:
    origin = websocket.headers.get("origin")
    if origin is None:
        # 只有浏览器会带 Origin，非浏览器客户端想绕过随手就能绕。这道检查防的是别的站点
        # 用用户的凭据把 WebSocket 连过来（CSWSH），拦不住也不该拦直连的脚本和移动端。
        return True
    allowed = _origin_allowlist(settings.websocket_allowed_origins)
    return "*" in allowed or origin in allowed


def _header_or_query(websocket: WebSocket, name: str) -> str | None:
    """握手参数一律先看请求头再看查询参数，两者用同一个名字。

    浏览器的 WebSocket API 不让设请求头，只能走查询参数；非浏览器客户端两种都行。
    """
    return websocket.headers.get(name) or websocket.query_params.get(name)


def _credential(websocket: WebSocket) -> str | None:
    value = _header_or_query(websocket, settings.websocket_token_param)
    if value is None:
        return None
    scheme, separator, credential = value.partition(" ")
    if separator and scheme.lower() == "bearer":
        return credential
    return value


def _client_id(websocket: WebSocket) -> str | None:
    return _header_or_query(websocket, settings.websocket_client_id_param)


def _principal(session: AuthSession) -> WebSocketPrincipal:
    return WebSocketPrincipal(user_id=session.user_id, expires_at=session.expires_at)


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
    manager: WebSocketManagerDep,
    publish: PublisherDep,
) -> None:
    if not _allowed_origin(websocket):
        await _reject(websocket, POLICY_VIOLATION, "Origin 不在允许列表")
        return

    token = _credential(websocket)
    if token is None:
        await _reject(websocket, POLICY_VIOLATION, "WebSocket 认证失败")
        return
    try:
        session = await service.resolve_for_connection(
            token,
            client_id=_client_id(websocket),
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

    async def validate_session() -> WebSocketPrincipal:
        """定期复核用。仍然拿握手时那张 token 去查。

        用户续签换了新令牌，旧的这张就查不到了，这条连接会被关掉 —— 这是想要的：连接不该
        比签发它的那次登录活得更久。分成两种异常是因为前端的应对相反：被换掉了拿新令牌
        重连，被登出了停下别再连。AccessTokenRotated 是 AuthError 的子类，顺序不能反。
        """
        try:
            current = await service.resolve(token)
        except AccessTokenRotated as exc:
            raise WebSocketCredentialStale from exc
        except AuthError as exc:
            raise WebSocketSessionInvalid from exc
        return _principal(current)

    await handle_websocket(
        websocket,
        principal=_principal(session),
        validate_session=validate_session,
        manager=manager,
        publish_message=publish,
        options=WebSocketHandlerOptions(
            max_message_size=settings.websocket_max_message_size,
            send_timeout=settings.websocket_send_timeout_seconds,
            outbound_queue_size=settings.websocket_outbound_queue_size,
            outbound_buffer_size=settings.websocket_outbound_buffer_size,
            auth_check_interval=settings.websocket_auth_check_interval_seconds,
        ),
    )


router.add_api_websocket_route(settings.websocket_path, websocket_endpoint)
