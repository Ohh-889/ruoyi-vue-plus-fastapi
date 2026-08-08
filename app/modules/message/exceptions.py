"""实时消息的业务异常，以及它们对外表现成什么 HTTP。

异常类本身不带 HTTP 语义，状态码只出现在下面那张表里。这些异常目前由 WebSocket 上行链路
触发，不是 HTTP 接口抛的，但对外表现要和 HTTP 一致：同一个错误换个传输不该换个说法。
"""

from __future__ import annotations

from http import HTTPStatus

from app.core.exceptions import ErrorMapping


class MessageError(Exception):
    """实时消息模块的业务异常基类。"""


class RecipientNotAllowed(MessageError):
    """不允许把消息发给这些用户。"""

    def __init__(self, sender_id: int, recipients: list[int]) -> None:
        super().__init__(f"用户 {sender_id} 不允许发送给 {recipients}")
        self.sender_id = sender_id
        # 只进日志，不进响应：回显进去等于提供一个"这个 user_id 存不存在"的探测口
        self.recipients = recipients


class BroadcastNotAllowed(MessageError):
    """不允许群发。

    和 RecipientNotAllowed 分开：前端的处理不同，收件人不对是改收件人重试，群发被拒是这个
    账号压根没这个权限，重试没有意义。
    """

    def __init__(self, sender_id: int) -> None:
        super().__init__(f"用户 {sender_id} 不允许群发")
        self.sender_id = sender_id


# 由 app/main.py 在启动时登记进全局映射表。
#
# 都用 403 而不是 400：请求本身合法，是这个人没有权限。对外文案不带 id，也不区分"目标不存在"
# 和"没权限"，那个区别本身就是可以拿来探测的信息。
MESSAGE_ERROR_MAPPINGS: dict[type[Exception], ErrorMapping] = {
    RecipientNotAllowed: ErrorMapping(HTTPStatus.FORBIDDEN, "没有权限发送给指定用户"),
    BroadcastNotAllowed: ErrorMapping(HTTPStatus.FORBIDDEN, "没有权限群发消息"),
}
