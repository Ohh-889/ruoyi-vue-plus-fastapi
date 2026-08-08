"""装配是否接得上：上行命令 → 用例 → 投递，一整条走通。

各段自己的规则在 test_service / test_handlers 里。这里只盯"有没有接上"和"下行类型对不对"
—— 两段各自测得再全，少登记一处或者绑错类型照样整条链路不对，而那种故障在单测里看不见。
"""

from __future__ import annotations

import json
from collections.abc import Iterator

import pytest

from app.infra.realtime import (
    ConnectionRegistry,
    InboundMessage,
    get_dispatcher,
    runtime,
    set_dispatcher,
    set_registry,
)
from app.modules.message.constants import (
    BROADCAST_CREATED,
    BROADCAST_SEND,
    DIRECT_CREATED,
    DIRECT_SEND,
)
from app.modules.message.dependencies import register_message_handlers


class _RecordingRegistry(ConnectionRegistry):
    def __init__(self) -> None:
        super().__init__()
        self.targeted: list[tuple[int, str]] = []
        self.broadcasts: list[tuple[str | None, str]] = []

    async def send_to_user(self, user_id: int, message: str) -> int:
        self.targeted.append((user_id, message))
        return 1

    async def broadcast(self, message: str, *, tenant_id: str | None = None) -> int:
        self.broadcasts.append((tenant_id, message))
        return 1


@pytest.fixture
def wired(monkeypatch: pytest.MonkeyPatch) -> Iterator[_RecordingRegistry]:
    """在干净的路由表上重跑一遍真实装配。"""
    registry = _RecordingRegistry()
    monkeypatch.setattr(runtime, "_broker", None)
    set_registry(registry)
    set_dispatcher(None)
    register_message_handlers()
    yield registry
    set_registry(None)
    set_dispatcher(None)


async def _replies(data: object = None, **kwargs: object) -> None:
    return None


def _command(message_type: str, data: dict[str, object]) -> InboundMessage:
    return InboundMessage(
        type=message_type,
        request_id="c_1",
        user_id=42,
        tenant_id="000000",
        dept_id=None,
        connection_id="c1",
        data=data,
        reply=_replies,  # type: ignore[arg-type]
    )


def test_the_inbound_commands_are_claimed(wired: _RecordingRegistry) -> None:
    assert get_dispatcher().types() == [BROADCAST_SEND, DIRECT_SEND]


async def test_a_command_travels_all_the_way_to_the_recipients_connection(
    wired: _RecordingRegistry,
) -> None:
    await get_dispatcher().dispatch(
        _command(DIRECT_SEND, {"recipients": [42], "body": {"content": "hi"}})
    )

    assert [user_id for user_id, _ in wired.targeted] == [42]

    envelope = json.loads(wired.targeted[0][1])

    assert envelope["type"] == DIRECT_CREATED
    assert envelope["data"]["body"] == {"content": "hi"}
    assert envelope["data"]["sender_id"] == 42


async def test_a_broadcast_carries_its_own_type_and_stays_in_the_tenant(
    wired: _RecordingRegistry, monkeypatch: pytest.MonkeyPatch
) -> None:
    """两条下行类型必须不同，前端才能把群发渲染成公告而不是私信。"""
    monkeypatch.setattr(
        "app.modules.message.dependencies._SuperAdminGate.is_super_admin",
        _always_super_admin,
    )
    set_dispatcher(None)
    register_message_handlers()

    await get_dispatcher().dispatch(_command(BROADCAST_SEND, {"body": {"content": "维护通知"}}))

    tenant_id, message = wired.broadcasts[0]

    assert tenant_id == "000000"
    assert json.loads(message)["type"] == BROADCAST_CREATED


async def _always_super_admin(self: object, user_id: int) -> bool:
    return True
