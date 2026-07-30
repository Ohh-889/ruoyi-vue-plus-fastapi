"""WebSocket 联调接口。

这里只提供“当前登录用户给自己推送”的安全测试入口。正式业务应在自己的 use case 中直接
调用 ``publish_message``，由业务规则决定接收用户，不能开放一个任意 user_id 的公共接口。
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from app.config import get_settings
from app.core.response import R
from app.infra.websocket import publish_message
from app.modules.auth.dependencies import CurrentUserDep

router = APIRouter(prefix="/websocket", tags=["websocket"])


class WebSocketPushRequest(BaseModel):
    """前端通知中心可以直接消费的测试消息。"""

    title: str = Field(default="WebSocket 测试", min_length=1, max_length=100)
    content: str = Field(min_length=1, max_length=4000)
    type: Literal["error", "info", "message", "success", "warning"] = "info"


class WebSocketPushResponse(BaseModel):
    """本实例立即投递到的连接数。"""

    local_connections: int


@router.post(
    "/push",
    response_model=R[WebSocketPushResponse],
    summary="向当前登录用户推送 WebSocket 测试消息",
)
async def push_to_current_user(
    body: WebSocketPushRequest,
    session: CurrentUserDep,
) -> R[WebSocketPushResponse]:
    settings = get_settings()
    if not settings.websocket_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WebSocket 服务未开启",
        )

    local_connections = await publish_message(
        [session.user_id],
        body.model_dump(),
        msg="消息已发布",
    )
    return R.ok(
        WebSocketPushResponse(local_connections=local_connections),
        msg="消息已发布",
    )
