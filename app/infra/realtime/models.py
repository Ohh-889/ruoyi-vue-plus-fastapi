"""跨实例传输的推送消息。"""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.core.codes import Code
from app.core.response import R


def encode_message(
    data: object | None = None,
    *,
    code: str = Code.SUCCESS,
    msg: str = "ok",
) -> str:
    """把业务数据编码为与 HTTP 接口一致的 ``code/msg/data`` 信封。"""
    return R[object](code=code, msg=msg, data=data).model_dump_json()


def encode_ready(*, connection_id: str, user_id: int, transport: str) -> str:
    """连接就绪，从这一刻起推送到得了。

    带上 connection_id 是为了排查：用户报"收不到消息"时让他把这个 id 报过来，日志里能
    直接捞出这条连接从建立到断开的全部记录。
    """
    return encode_message(
        {"connection_id": connection_id, "user_id": user_id, "transport": transport},
        code=Code.CONNECTED,
        msg="连接成功",
    )


class RealtimeDelivery(BaseModel):
    """Redis Pub/Sub 中传输的投递命令。

    ``user_ids`` 为空表示群发，这时 ``tenant_id`` 决定发给谁：给了就只发这个租户的连接。
    ``source`` 用来让发布消息的实例忽略自己的回环消息：本机连接已经同步发送过一次，订阅端
    再发会重复。

    这里只带一段已经编码好的文本，不区分 WebSocket 还是 SSE —— 投递端按用户找连接，用户
    正连着哪种传输是接收实例自己的事。

    **滚动升级期间要先把所有实例升到带 tenant_id 的版本再启用按租户群发**：不认识这个字段的
    旧实例会把它当成一次全员群发，那正是要避免的跨租户投递。
    """

    source: str
    message: str
    user_ids: list[int] | None = Field(default=None, alias="sessionKeys")
    tenant_id: str | None = Field(default=None, alias="tenantId")

    model_config = {"populate_by_name": True}
