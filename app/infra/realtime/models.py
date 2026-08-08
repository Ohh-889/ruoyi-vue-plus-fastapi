"""跨实例传输的推送消息。"""

from __future__ import annotations

from uuid import uuid4

from pydantic import BaseModel, Field

from app.core.codes import Code
from app.core.response import R
from app.infra.realtime.constants import CONNECTION_READY


class RealtimeEnvelope(R[object]):
    """推送信封：HTTP 那套 ``code/msg/data`` 再加 ``msg_id`` / ``type`` / ``request_id``。

    这三个字段没有加进 ``R``：那是所有 HTTP 接口的响应模型，往里加等于每条 HTTP 响应和每份
    OpenAPI schema 都多三个只有推送用得上的东西。
    """

    # 前端去重用。一个用户可以为不同用途同时挂 WebSocket 和 SSE，一次投递会同时落到两条
    # 连接上，前端靠这个 id 认出"这条我已经处理过了"。
    msg_id: str = Field(default_factory=lambda: uuid4().hex, description="消息唯一标识")
    # 这条消息是什么，前端按它分支。命名是 `模块.资源.动作`，见 constants.py。
    #
    # 光有 code/msg/data 是不够的：前端收到一条推送，分不出这是新订单还是聊天消息，只能
    # 翻 data 里的字段猜，而那意味着每加一种推送，前端那段猜的代码就要改一次。
    type: str = Field(description="消息类型，前端按它分支")
    # 这条是对哪一次上行请求的回执，值是客户端自己给的那个 id。服务端主动推的事件没有它。
    #
    # 没有它，客户端并发发两条命令时对不上哪条回执是哪条命令的 —— 只能靠"发出去的顺序"，
    # 而服务端并不保证按顺序回。
    request_id: str | None = Field(default=None, description="对应的上行消息 id，事件为 null")


def encode_message(
    # 消息类型。必填且在第一个位置：加一种推送时先想清楚它叫什么，而不是等前端问起来才补。
    message_type: str,
    # 业务数据。能被 pydantic 序列化就行，通常是 dict。
    data: object | None = None,
    *,
    # 业务码。默认成功码，回错误时给状态码的字符串形式。
    code: str = Code.SUCCESS,
    # 给人看的提示，失败时前端直接弹它。
    msg: str = "ok",
    # 回执才带，值是客户端上行时给的 id。
    request_id: str | None = None,
) -> str:
    """把业务数据编码成推送信封。

    **一次投递只能调它一次。** msg_id 在这里生成，编码出的字符串被原样发给该用户的每条
    连接、也原样塞进跨实例转发的消息里，所以同一条业务消息在所有传输和所有实例上拿到的
    是同一个 id —— 这正是前端去重的前提。改成每条连接各编码一遍，id 就不一样了，前端会把
    同一条消息当成两条。
    """
    return RealtimeEnvelope(
        type=message_type,
        code=code,
        msg=msg,
        data=data,
        request_id=request_id,
    ).model_dump_json()


def encode_ready(*, connection_id: str, user_id: int, transport: str) -> str:
    """连接就绪，从这一刻起推送到得了。

    带上 connection_id 是为了排查：用户报"收不到消息"时让他把这个 id 报过来，日志里能
    直接捞出这条连接从建立到断开的全部记录。
    """
    return encode_message(
        CONNECTION_READY,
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

    # 发出这条命令的实例。收到自己发的就跳过，见 RedisRealtimeBroker._listen。
    source: str
    # 已经编码好的信封文本，原样转发。在这里不解析也不重新编码：msg_id 必须保持是发送侧
    # 生成的那一个，重新编码会让不同实例上的同一条消息拿到不同 id，前端去重就失效。
    message: str
    # 收件人。为空表示群发，那时范围由 tenant_id 决定。
    # 别名是线上协议名，两边不一致会让接收实例把定向投递当成全员群发。
    user_ids: list[int] | None = Field(default=None, alias="sessionKeys")
    # 群发时限定的租户。为空是所有租户，只有运维公告才该这样。
    tenant_id: str | None = Field(default=None, alias="tenantId")

    # 允许用字段名构造（代码里写 user_ids=），序列化时用别名（by_alias=True）
    model_config = {"populate_by_name": True}
