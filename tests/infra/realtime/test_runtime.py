from __future__ import annotations

import json
from collections.abc import Iterator

import pytest

from app.infra.realtime import (
    ConnectionRegistry,
    RealtimeDelivery,
    runtime,
    send_to_all,
    send_to_user,
    send_to_users,
    set_registry,
)


class RecordingRegistry(ConnectionRegistry):
    def __init__(self) -> None:
        super().__init__()
        self.targeted: list[tuple[int, str]] = []
        self.broadcasts: list[str] = []

    async def send_to_user(self, user_id: int, message: str) -> int:
        self.targeted.append((user_id, message))
        return 1

    async def broadcast(self, message: str) -> int:
        self.broadcasts.append(message)
        return 2


class RecordingBroker:
    def __init__(self) -> None:
        self.published: list[tuple[list[int], str]] = []

    async def publish(self, delivery: RealtimeDelivery) -> None:
        # user_ids 为 None 表示群发
        self.published.append((list(delivery.user_ids or []), delivery.message))


@pytest.fixture
def registry(monkeypatch: pytest.MonkeyPatch) -> Iterator[RecordingRegistry]:
    """接管 runtime 的两个进程级全局。

    _broker 也要清掉：session 作用域的 client fixture 让 lifespan 全程开着，会在这里留下
    一个绑在别的事件循环上的真 broker，不清的话默认的跨实例转发会连过去。
    """
    recording = RecordingRegistry()
    monkeypatch.setattr(runtime, "_broker", None)
    set_registry(recording)
    yield recording
    set_registry(None)


@pytest.fixture
def broker(registry: RecordingRegistry, monkeypatch: pytest.MonkeyPatch) -> RecordingBroker:
    recording = RecordingBroker()
    monkeypatch.setattr(runtime, "_broker", recording)
    return recording


async def test_a_message_is_wrapped_in_the_same_envelope_as_http(
    registry: RecordingRegistry,
) -> None:
    assert await send_to_user(7, {"content": "hello"}, msg="消息已发布") == 1

    user_id, message = registry.targeted[0]
    assert user_id == 7
    assert json.loads(message) == {
        "code": "0000",
        "msg": "消息已发布",
        "data": {"content": "hello"},
    }


async def test_duplicate_user_ids_are_only_delivered_once(registry: RecordingRegistry) -> None:
    await send_to_users([7, 8, 7], {"content": "hello"})

    assert [user_id for user_id, _ in registry.targeted] == [7, 8]


async def test_an_empty_target_list_sends_nothing(
    registry: RecordingRegistry, broker: RecordingBroker
) -> None:
    assert await send_to_users([], {"content": "hello"}) == 0

    assert registry.targeted == []
    assert broker.published == []


async def test_messages_reach_other_instances_by_default(
    registry: RecordingRegistry, broker: RecordingBroker
) -> None:
    await send_to_user(7, {"content": "hello"})
    await send_to_all({"content": "everyone"})

    assert [user_ids for user_ids, _ in broker.published] == [[7], []]


async def test_opting_out_of_cross_instance_keeps_the_message_local(
    registry: RecordingRegistry, broker: RecordingBroker
) -> None:
    await send_to_user(7, {"content": "hello"}, cross_instance=False)
    await send_to_users([8], {"content": "hello"}, cross_instance=False)
    await send_to_all({"content": "everyone"}, cross_instance=False)

    assert len(registry.targeted) == 2
    assert len(registry.broadcasts) == 1
    assert broker.published == []


async def test_sending_without_a_broker_still_reaches_local_connections(
    registry: RecordingRegistry,
) -> None:
    """单机部署或关掉 redis 转发时，broker 是 None，三个入口都只发本机而不是报错。"""
    assert await send_to_user(7, {"content": "hello"}) == 1
    assert await send_to_all({"content": "everyone"}) == 2


async def test_the_registry_can_be_replaced_and_reset() -> None:
    replacement = RecordingRegistry()
    set_registry(replacement)

    assert runtime.get_registry() is replacement

    set_registry(None)

    assert runtime.get_registry() is not replacement
