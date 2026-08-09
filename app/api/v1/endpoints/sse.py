"""SSE 联调接口。

和 ``/websocket/push`` 是同一件事的两个入口，区别只有一处：这里按 ``SSE_ENABLED`` 判断
服务开没开。**投递本身不区分传输** —— 注册表是同一张，推给当前用户就是推给他的全部在线
连接，同时挂着 WebSocket 和 SSE 的话两边都会收到。分成两个接口是为了让两个联调页各自
自洽：只开了 SSE 的部署上调 ``/websocket/push`` 会拿到 503，反过来也一样。

正式业务应在自己的 use case 中直接调用 ``send_to_user``，由业务规则决定接收用户，不能开放
一个任意 user_id 的公共接口。
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Literal

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.config import get_settings
from app.core.response import R
from app.infra.realtime import send_to_user
from app.infra.realtime.constants import DEBUG_PUSHED
from app.infra.sse import SSE_HEADERS, text_event_stream
from app.modules.auth.dependencies import CurrentUserDep

router = APIRouter(prefix="/sse", tags=["sse"])


class SsePushRequest(BaseModel):
    """前端通知中心可以直接消费的测试消息。"""

    title: str = Field(default="SSE 测试", min_length=1, max_length=100)
    content: str = Field(min_length=1, max_length=4000)
    type: Literal["error", "info", "message", "success", "warning"] = "info"


class SsePushResponse(BaseModel):
    """本实例立即投递到的连接数，含该用户的 WebSocket 连接。"""

    local_connections: int


@router.post(
    "/push",
    response_model=R[SsePushResponse],
    summary="向当前登录用户推送 SSE 测试消息",
)
async def push_to_current_user(
    body: SsePushRequest,
    session: CurrentUserDep,
) -> R[SsePushResponse]:
    settings = get_settings()
    if not settings.sse_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="SSE 服务未开启",
        )

    local_connections = await send_to_user(
        session.user_id,
        body.model_dump(),
        message_type=DEBUG_PUSHED,
        msg="消息已发布",
    )
    return R.ok(
        SsePushResponse(local_connections=local_connections),
        msg="消息已发布",
    )


class TextStreamRequest(BaseModel):
    """要逐字发回来的内容。接真实模型时，这里换成 prompt 和模型参数。"""

    text: str = Field(min_length=1, max_length=4000)
    # 每段之间停多久，只是为了让联调时看得见逐字的效果；真实产出的节奏由模型决定。
    delay_ms: int = Field(default=30, ge=0, le=1000)


async def _echo_by_character(text: str, delay_ms: int) -> AsyncIterator[str]:
    """把文本一个字一个字地产出，模拟模型逐 token 吐字。

    接真实模型时整个换掉它：拿模型 SDK 的流式响应，``async for`` 出来的每段原样 yield，
    ``text_event_stream`` 那层一行不用改。
    """
    for character in text:
        if delay_ms:
            await asyncio.sleep(delay_ms / 1000)
        yield character


@router.post(
    "/stream",
    response_class=StreamingResponse,
    summary="逐字流式返回一段文本",
)
async def stream_text(
    body: TextStreamRequest,
    session: CurrentUserDep,
) -> StreamingResponse:
    """一次请求一条流，只发给发起它的这个调用方。

    有意不看 ``SSE_ENABLED``：那个开关管的是 /resource/sse 那条常驻通知连接，和这里没关系。
    这条流不进连接注册表，也不跨实例转发，纯粹是这次请求的响应体。

    和别的接口一样返回 ``StreamingResponse`` 而不是 ``R[T]``：响应体是 text/event-stream，
    没有可以校验的响应模型。流一旦开始，HTTP 状态码就已经是 200 了，中途失败只能靠流里的
    error 事件带回去。
    """
    return StreamingResponse(
        text_event_stream(_echo_by_character(body.text, body.delay_ms)),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )
