"""SSE 路由及认证适配。

握手取参和会话复核的规则和 WebSocket 共用，在 ``app.api.realtime``。这里只剩 SSE 独有的
部分：它是普通 HTTP 请求，认证失败可以直接回 401/403 的统一信封，不需要 WebSocket 那套
"先 accept 再发关闭帧"的绕法。

这个端点返回 ``StreamingResponse`` 而不是 ``R[T]``：响应体是 text/event-stream，不是一次
性的 JSON，本来就没有可以校验的响应模型。事件里那层 ``code/msg/data`` 信封仍然和 HTTP
接口一致，由 ``app.infra.realtime.models`` 统一编码。
"""

from __future__ import annotations

from http import HTTPStatus

import structlog
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from app.api.deps import RegistryDep
from app.api.realtime import (
    allowed_origin,
    credential,
    header_or_query,
    principal,
    session_validator,
)
from app.config import get_settings
from app.infra.sse import SSE_HEADERS, SseHandlerOptions, sse_events
from app.modules.auth.dependencies import AuthServiceDep
from app.modules.auth.exceptions import NotAuthenticated

logger = structlog.get_logger(__name__)
settings = get_settings()

router = APIRouter(tags=["sse"])


@router.get(
    settings.sse_path,
    response_class=StreamingResponse,
    summary="建立 SSE 连接",
)
async def sse_endpoint(
    request: Request,
    service: AuthServiceDep,
    registry: RegistryDep,
) -> StreamingResponse:
    if not allowed_origin(request, settings.sse_allowed_origins):
        raise HTTPException(status_code=HTTPStatus.FORBIDDEN, detail="Origin 不在允许列表")

    token = credential(request, settings.sse_token_param)
    if token is None:
        raise NotAuthenticated("SSE 握手没有携带访问令牌")
    # 认证异常一路上抛，由异常处理器转成信封。和 WebSocket 不同，这里前端拿得到状态码和
    # 业务码，登录失效那条会带 8888，走的是和普通接口完全一样的跳登录页逻辑。
    session = await service.resolve_for_connection(
        token,
        client_id=header_or_query(request, settings.sse_client_id_param),
        require_client_id=settings.sse_client_id_required,
    )

    return StreamingResponse(
        sse_events(
            principal=principal(session),
            validate_session=session_validator(service, token),
            registry=registry,
            options=SseHandlerOptions(
                send_timeout=settings.sse_send_timeout_seconds,
                outbound_queue_size=settings.sse_outbound_queue_size,
                outbound_buffer_size=settings.sse_outbound_buffer_size,
                auth_check_interval=settings.sse_auth_check_interval_seconds,
                ping_interval=settings.sse_ping_interval_seconds,
                retry_ms=settings.sse_retry_milliseconds,
            ),
        ),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )
