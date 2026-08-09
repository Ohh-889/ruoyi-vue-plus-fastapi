"""通知模块的领域异常与对外错误映射。

**不新增业务码**：按 `app/core/codes.py` 的判据，"前端拿到它会做什么？答案是弹个 msg"
就不需要码。通知的失败全部属于这一类，所以走默认的 HTTP 状态码字符串。
"""

from __future__ import annotations

from http import HTTPStatus

from app.core.exceptions import ErrorMapping


class NotificationError(Exception):
    """本模块所有领域异常的根。"""


class MsgNotFound(NotificationError):
    def __init__(self, msg_id: int) -> None:
        super().__init__(f"通知消息 {msg_id} 不存在")
        self.msg_id = msg_id


class MsgNotEditable(NotificationError):
    """状态不允许这次操作。草稿才能改内容，已发布才能撤回。"""

    def __init__(self, msg_id: int, status: str, action: str) -> None:
        super().__init__(f"通知消息 {msg_id} 当前是 {status}，不能{action}")
        self.msg_id = msg_id


class MsgRevisionConflict(NotificationError):
    """乐观锁撞车：两个管理员同时改同一条公告。

    不静默覆盖：后提交的那次会把前一次的改动无声无息地盖掉，而两个人都以为自己保存成功了。
    """

    def __init__(self, msg_id: int, expected: int, actual: int) -> None:
        super().__init__(f"通知消息 {msg_id} 已被他人修改（当前第 {actual} 版），请重新加载")
        self.msg_id = msg_id


class AudienceEmpty(NotificationError):
    """受众展开后是空的。

    发布一条谁都收不到的公告不是"成功"，它只会让发布者以为通知已经发出去了。
    """

    def __init__(self) -> None:
        super().__init__("受众为空，没有任何人会收到这条通知")


class AudienceTooLarge(NotificationError):
    """写扩散人数超上限。提示改用全员公告（读扩散），而不是硬写几十万行收件箱。"""

    def __init__(self, size: int, limit: int) -> None:
        super().__init__(f"受众 {size} 人超过写扩散上限 {limit} 人，请改用全员公告")
        self.size = size


class ImmutableFieldChanged(NotificationError):
    """改了已发布消息上不许改的字段。

    category / intent / priority 改了意味着偏好过滤要重算 —— 本来因为 informational 被
    过滤掉的人，改成 security 之后该收到吗？这条路走不通，应该撤回重发。
    """

    def __init__(self, field_name: str) -> None:
        super().__init__(f"已发布的通知不能修改 {field_name}，请撤回后重新发布")
        self.field_name = field_name


class PreferenceLocked(NotificationError):
    """想关一个系统策略锁定的渠道。

    服务端也要挡，不能只靠前端置灰 —— 直接调接口就绕过去了。security 类的站内和邮件
    不可关是系统策略，不是界面上的一个建议。
    """

    def __init__(self, intent: str, channel: str) -> None:
        super().__init__(f"{intent} 类通知的 {channel} 渠道不可关闭")
        self.intent = intent
        self.channel = channel


NOTIFICATION_ERROR_MAPPINGS = {
    MsgNotFound: ErrorMapping(HTTPStatus.NOT_FOUND, "通知消息不存在"),
    MsgNotEditable: ErrorMapping(HTTPStatus.CONFLICT, "当前状态不允许该操作"),
    MsgRevisionConflict: ErrorMapping(HTTPStatus.CONFLICT, "内容已被他人修改"),
    AudienceEmpty: ErrorMapping(HTTPStatus.BAD_REQUEST, "受众为空"),
    AudienceTooLarge: ErrorMapping(HTTPStatus.BAD_REQUEST, "受众超出上限"),
    ImmutableFieldChanged: ErrorMapping(HTTPStatus.BAD_REQUEST, "该字段不可修改"),
    PreferenceLocked: ErrorMapping(HTTPStatus.BAD_REQUEST, "该渠道不可关闭"),
}
