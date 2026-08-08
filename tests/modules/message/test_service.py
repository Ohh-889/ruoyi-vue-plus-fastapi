from __future__ import annotations

import pytest

from app.modules.message.exceptions import (
    MESSAGE_ERROR_MAPPINGS,
    BroadcastNotAllowed,
    RecipientNotAllowed,
)
from app.modules.message.service import MessageService


class _RecordingPublisher:
    def __init__(self) -> None:
        self.calls: list[tuple[list[int], object]] = []

    async def __call__(self, recipients: list[int], payload: object) -> int:
        self.calls.append((recipients, payload))
        return len(recipients)


class _RecordingBroadcaster:
    def __init__(self) -> None:
        self.calls: list[tuple[object, str | None]] = []

    async def __call__(self, payload: object, *, tenant_id: str | None = None) -> int:
        self.calls.append((payload, tenant_id))
        return 3


class _Admins:
    """谁是超管，用一个集合说了算。"""

    def __init__(self, *super_admins: int) -> None:
        self._super_admins = set(super_admins)

    async def is_super_admin(self, user_id: int) -> bool:
        return user_id in self._super_admins


def _service(
    publisher: _RecordingPublisher | None = None,
    broadcaster: _RecordingBroadcaster | None = None,
    *super_admins: int,
) -> MessageService:
    return MessageService(
        publisher or _RecordingPublisher(),
        broadcaster or _RecordingBroadcaster(),
        _Admins(*super_admins),
    )


async def test_a_message_to_oneself_is_published() -> None:
    publisher = _RecordingPublisher()
    service = _service(publisher)

    message_id = await service.send(42, [42], {"content": "hello"})

    assert publisher.calls == [
        ([42], {"message_id": message_id, "sender_id": 42, "body": {"content": "hello"}})
    ]


async def test_the_sender_is_taken_from_the_session_not_the_body() -> None:
    """发送者只有服务端知道，让客户端自己在 body 里填等于让人随便冒充。"""
    publisher = _RecordingPublisher()
    service = _service(publisher)

    await service.send(42, [42], {"sender_id": 999})

    assert publisher.calls[0][1]["sender_id"] == 42


async def test_two_sends_get_different_message_ids() -> None:
    """发送方拿它对上后面推回来的那条，两条共用一个 id 就对不上了。"""
    service = _service()

    first = await service.send(42, [42], {})
    second = await service.send(42, [42], {})

    assert first != second


async def test_a_message_to_someone_else_is_rejected() -> None:
    publisher = _RecordingPublisher()
    service = _service(publisher)

    with pytest.raises(RecipientNotAllowed) as error:
        await service.send(42, [7], {"content": "hello"})

    assert error.value.recipients == [7]
    assert publisher.calls == []


async def test_one_disallowed_recipient_rejects_the_whole_delivery() -> None:
    """部分放行会让调用方以为整条发出去了，而收件人少了一个没人知道。"""
    publisher = _RecordingPublisher()
    service = _service(publisher)

    with pytest.raises(RecipientNotAllowed) as error:
        await service.send(42, [42, 7], {"content": "hello"})

    assert error.value.recipients == [7]
    assert publisher.calls == []


async def test_a_super_admin_can_broadcast_inside_the_tenant() -> None:
    broadcaster = _RecordingBroadcaster()
    service = _service(None, broadcaster, 1)

    message_id = await service.broadcast_to_tenant(1, "000000", {"content": "维护通知"})

    assert broadcaster.calls == [
        (
            {"message_id": message_id, "sender_id": 1, "body": {"content": "维护通知"}},
            "000000",
        )
    ]


async def test_an_ordinary_user_cannot_broadcast() -> None:
    broadcaster = _RecordingBroadcaster()
    service = _service(None, broadcaster, 1)

    with pytest.raises(BroadcastNotAllowed) as error:
        await service.broadcast_to_tenant(42, "000000", {"content": "维护通知"})

    assert error.value.sender_id == 42
    assert broadcaster.calls == []


async def test_a_broadcast_always_carries_the_senders_tenant() -> None:
    """漏了 tenant_id 就是所有租户都收到，A 租户的人能给 B 租户的人推消息。"""
    broadcaster = _RecordingBroadcaster()
    service = _service(None, broadcaster, 1)

    await service.broadcast_to_tenant(1, "000001", {"content": "hi"})

    assert broadcaster.calls[0][1] == "000001"


def test_the_rejections_do_not_leak_ids_to_the_client() -> None:
    """异常里带 id 是给日志看的，对外文案在映射表里。"""
    for exc_type in (RecipientNotAllowed, BroadcastNotAllowed):
        mapping = MESSAGE_ERROR_MAPPINGS[exc_type]

        assert mapping.business_code == "403"
        assert not any(char.isdigit() for char in mapping.message)
