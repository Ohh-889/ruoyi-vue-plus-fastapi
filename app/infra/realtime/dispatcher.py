"""上行消息按 ``type`` 找处理器。

没有这一层的话，"收到这条消息该谁处理"只能写成接收循环里的一串 if，每加一种上行消息就要
改一次传输层，而传输层不该认识任何业务概念。有了它，加一种能力等于加一个处理器加一行登记。

处理器相当于 HTTP 那边的 controller：把信封里的 data 解成本模块的入参、调用例、把结果和
异常转成回执。真正的业务规则在用例里，不在处理器里。
"""

from __future__ import annotations

import structlog

from app.infra.realtime.inbound import InboundHandler, InboundMessage

logger = structlog.get_logger(__name__)


class UnsupportedMessageType(Exception):
    """这个 type 没有人认领。

    由传输层转成一条回给客户端的 400，不断开连接：客户端发错一条不代表这条连接坏了。
    """

    def __init__(self, message_type: str) -> None:
        super().__init__(f"未登记的上行消息类型：{message_type}")
        self.message_type = message_type


class DuplicateHandler(Exception):
    """同一个 type 登记了两次。

    直接抛而不是后来者覆盖：覆盖之后哪个处理器生效取决于 import 顺序，改个 import 就换了
    一套行为，而且不报错。报错很吵，但错在启动期，不会带到线上。
    """

    def __init__(self, message_type: str) -> None:
        super().__init__(f"上行消息类型重复登记：{message_type}")
        self.message_type = message_type


class InboundDispatcher:
    """type → 处理器的路由表。"""

    __slots__ = ("_handlers",)

    def __init__(self) -> None:
        self._handlers: dict[str, InboundHandler] = {}

    def register(self, message_type: str, handler: InboundHandler) -> None:
        """登记一种上行消息的处理器。

        在启动时登记，不要在请求里登记。重复登记直接抛 ``DuplicateHandler``。
        """
        if message_type in self._handlers:
            raise DuplicateHandler(message_type)
        self._handlers[message_type] = handler

    def types(self) -> list[str]:
        """已经登记的类型，排好序。给启动日志和排查用。"""
        return sorted(self._handlers)

    async def dispatch(self, message: InboundMessage) -> None:
        """把消息交给认领它的处理器。没人认领就抛 ``UnsupportedMessageType``。"""
        handler = self._handlers.get(message.type)
        if handler is None:
            raise UnsupportedMessageType(message.type)
        await handler(message)


_dispatcher: InboundDispatcher | None = None


def get_dispatcher() -> InboundDispatcher:
    """惰性创建，避免 import 期副作用。"""
    global _dispatcher
    if _dispatcher is None:
        _dispatcher = InboundDispatcher()
    return _dispatcher


def set_dispatcher(dispatcher: InboundDispatcher | None) -> None:
    """测试用：换成自己的路由表，传 None 恢复成下次调用时重建。

    用例之间必须重置，否则第二次登记同一个类型会撞上 ``DuplicateHandler``。
    """
    global _dispatcher
    _dispatcher = dispatcher
