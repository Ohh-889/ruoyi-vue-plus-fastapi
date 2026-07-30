"""跨实例传输的 WebSocket 消息。"""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.core.codes import Code
from app.core.response import R


def encode_websocket_message(
    data: object | None = None,
    *,
    code: str = Code.SUCCESS,
    msg: str = "ok",
) -> str:
    """把业务数据编码为与 HTTP 接口一致的 ``code/msg/data`` 信封。"""
    return R[object](code=code, msg=msg, data=data).model_dump_json()


class WebSocketDelivery(BaseModel):
    """Redis Pub/Sub 中传输的投递命令。

    ``user_ids`` 为空表示群发。``source`` 用来让发布消息的实例忽略自己的回环消息：本机连接
    已经同步发送过一次，订阅端再发会重复。
    """

    source: str
    message: str
    user_ids: list[int] | None = Field(default=None, alias="sessionKeys")

    model_config = {"populate_by_name": True}
