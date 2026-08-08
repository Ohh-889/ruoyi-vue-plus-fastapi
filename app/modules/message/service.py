"""实时消息的发送用例：谁能把消息发给谁。

客户端可以通过 WebSocket 上行请求"把这条消息投给某些人"或者"投给所有人"。收件人由客户端
指定，所以**必须**先过授权再投递 —— 不校验的话，任何登录用户都能给任意 user_id 推任意内容，
而那条消息在前端通知中心里和真的系统通知长得一模一样。

投递走两个窄端口，实现由 `dependencies.py` 绑到 `send_to_users` / `send_to_all` 上。这里
因此不认识消息类型、不认识连接、也不认识 redis，业务规则可以脱离它们单测。
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Protocol
from uuid import uuid4

from app.modules.message.exceptions import BroadcastNotAllowed, RecipientNotAllowed

# 定向投递。实现见 dependencies.py，底下是 app.infra.realtime.send_to_users。
Publisher = Callable[[list[int], object], Awaitable[int]]
# 群发。签名和上面那个不同，必须带 tenant_id，不然会跨租户。
Broadcaster = Callable[..., Awaitable[int]]


class SuperAdminCheck(Protocol):
    """判断一个人是不是超管。

    只要这一个方法，不要整个 UserService：这个模块用不到别的，端口窄一点，测试里的替身
    也不用跟着 UserService 的签名走。
    """

    async def is_super_admin(self, user_id: int) -> bool: ...


class MessageService:
    """实时消息的发送用例。"""

    def __init__(
        self,
        publish: Publisher,
        broadcast: Broadcaster,
        users: SuperAdminCheck,
    ) -> None:
        self._publish = publish
        self._broadcast = broadcast
        self._users = users

    async def send(self, sender_id: int, recipients: list[int], body: object) -> str:
        """投给指定的收件人，返回这条消息的 id。

        返回的不是"投到了几条连接"：那个数只算本实例，跨实例那部分由投递端自己转发，拿不到
        也不等（见 `send_to_users`），回给客户端只会让人以为消息只到了这么多人。发送方真正
        需要的是这个 id —— 推给收件人的那条带着同一个 id，多端同步时能对上。
        """
        self._ensure_recipients_allowed(sender_id, recipients)
        message_id = uuid4().hex
        await self._publish(recipients, _payload(message_id, sender_id, body))
        return message_id

    async def broadcast_to_tenant(self, sender_id: int, tenant_id: str, body: object) -> str:
        """群发给这个租户的全部在线连接，返回这条消息的 id。

        `tenant_id` 必须传，取发送者自己的。不传就是所有租户都收得到，那时 A 租户的人能给
        B 租户的人推消息。
        """
        await self._ensure_broadcast_allowed(sender_id)
        message_id = uuid4().hex
        await self._broadcast(_payload(message_id, sender_id, body), tenant_id=tenant_id)
        return message_id

    def _ensure_recipients_allowed(self, sender_id: int, recipients: list[int]) -> None:
        """骨架只放行"发给自己"。

        接自己的业务时替换这一个方法，别在调用处补判断：聊天要查两人在不在同一会话，工单要
        查是不是处理人。一个收件人不合规就整条拒绝，部分放行会让调用方以为全发出去了，而少
        了谁没人知道。
        """
        outsiders = sorted({user_id for user_id in recipients if user_id != sender_id})
        if outsiders:
            raise RecipientNotAllowed(sender_id, outsiders)

    async def _ensure_broadcast_allowed(self, sender_id: int) -> None:
        """只有超管能群发。

        判定借 user 模块的 `is_super_admin`，它现在只认 id == 1，是角色模块落地前的过渡，
        所以这条规则会跟着角色模块一起改。
        """
        if not await self._users.is_super_admin(sender_id):
            raise BroadcastNotAllowed(sender_id)


def _payload(message_id: str, sender_id: int, body: object) -> dict[str, object]:
    """推给收件人的信封 data。

    带上发送者，收件人才知道这条是谁发的 —— 客户端指定收件人的链路里，"谁发的"只有服务端
    知道，让发送方自己在 body 里填等于让人随便冒充。
    """
    return {"message_id": message_id, "sender_id": sender_id, "body": body}
