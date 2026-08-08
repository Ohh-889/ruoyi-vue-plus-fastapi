"""客户端上行消息的信封和处理端口。

传输层只保证三件事：交过来的是一个带 ``type`` 的 JSON 对象、``type`` 找得到处理器、以及
回话的方式。「这条消息意味着什么、准不准发」是业务规则，所以这里只定义端口，实现由各业务
模块登记进 dispatcher。

上行不是长连接的必需能力。客户端要调用业务走普通 HTTP 更划算，那条路上有认证、操作日志、
参数校验和统一的异常信封，这里一样都没有。
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel, Field

from app.core.codes import Code


class InboundCommand(BaseModel):
    """客户端上行的信封。

    ``{"id": "c_001", "type": "chat.message.send", "data": {...}}``

    只有这三个字段，刻意不留公共字段位。``user_id`` 之类一律不收客户端的：握手时已经认证过，
    身份从连接上取，收下来等于让人随便冒充谁；时间同理，以服务端为准。
    """

    # 客户端自己给这条消息的 id，服务端原样写进回执的 request_id。不给就没有回执关联，
    # 客户端只能靠顺序猜，所以并发发命令的客户端必须给。
    id: str | None = None
    # 这条消息要服务端做什么。命名和下行一样是 `模块.资源.动作`。
    type: str = Field(min_length=1)
    # 业务数据。字段长什么样由认领这个 type 的模块决定，这一层不校验。
    data: dict[str, object] = Field(default_factory=dict)


class Reply(Protocol):
    """把一条信封发回**这一条**连接。

    只回发起方，不碰注册表：发给别人是另一件事，得先过授权，走 ``send_to_users``。
    """

    async def __call__(
        self,
        # 业务数据，进信封的 data 字段。
        data: object = None,
        *,
        # 回执的类型。不给就是命令的 type 加 ".result"，绝大多数情况用默认的就对了。
        message_type: str | None = None,
        # 业务码。默认是成功码，回错误时给状态码的字符串形式或 app.core.codes 里的流程码。
        code: str = Code.SUCCESS,
        # 给人看的提示，失败时前端会直接弹出来。
        msg: str = "ok",
    ) -> None: ...


@dataclass(frozen=True, slots=True)
class InboundMessage:
    """一条已经解析好、并且确定了由谁处理的上行消息。

    带 tenant_id 和 dept_id 是为了让处理方能自己补上数据层上下文：长连接不是请求，
    `get_current_session` 那条路上的审计/租户填充不会执行。
    """

    # 这条消息的类型。处理器是按它挑出来的，所以在处理器里它是已知的常量；留着是为了让
    # 处理器能拼回执类型、也能进日志。
    type: str
    # 客户端给的消息 id，回执要原样带回去。客户端没给就是 None。
    request_id: str | None
    # 谁发的。握手时认证过，处理方可以直接信它，不用再核令牌。
    user_id: int
    # 发送者属于哪个租户。处理方要用它开 tenant_scope，否则查询一个租户条件都不补。
    tenant_id: str
    # 发送者的部门，审计列 create_dept 记它。老会话里可能没有，所以可空。
    dept_id: int | None
    # 哪条连接发来的。只用于日志，别拿它做路由——回话用下面的 reply。
    connection_id: str
    # 信封里的 data，已经确认是 JSON 对象。字段长什么样由处理这个 type 的模块的契约决定。
    data: dict[str, object]
    # 回话的方式，只发回这一条连接。
    reply: Reply


# 一种上行消息的处理端口。实现放在业务模块，登记进 dispatcher —— 这一层不认识任何业务概念。
InboundHandler = Callable[[InboundMessage], Awaitable[None]]
