from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator

import pytest
from fakeredis import FakeServer

from app.config import get_settings
from app.infra.realtime import (
    ConnectionRegistry,
    RealtimeDelivery,
    close_realtime,
    runtime,
    send_to_all,
    send_to_user,
    send_to_users,
    set_registry,
    start_realtime,
)
from tests.infra.redis.conftest import FakePrefixedRedis

# 任意一个业务类型，这一层不解释它，只要求必须有。
TYPE = "message.direct.created"


class RecordingRegistry(ConnectionRegistry):
    def __init__(self) -> None:
        super().__init__()
        self.targeted: list[tuple[int, str]] = []
        self.broadcasts: list[tuple[str | None, str]] = []

    async def send_to_user(self, user_id: int, message: str) -> int:
        self.targeted.append((user_id, message))
        return 1

    async def broadcast(self, message: str, *, tenant_id: str | None = None) -> int:
        self.broadcasts.append((tenant_id, message))
        return 2


class RecordingBroker:
    def __init__(self) -> None:
        self.published: list[tuple[list[int], str]] = []
        self.deliveries: list[RealtimeDelivery] = []

    async def publish(self, delivery: RealtimeDelivery) -> None:
        # user_ids 为 None 表示群发
        self.published.append((list(delivery.user_ids or []), delivery.message))
        self.deliveries.append(delivery)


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
    assert await send_to_user(7, {"content": "hello"}, message_type=TYPE, msg="消息已发布") == 1

    user_id, message = registry.targeted[0]
    envelope = json.loads(message)

    assert user_id == 7
    # 前端按 type 分支：没有它，一条推送是新订单还是聊天消息只能翻 data 猜
    assert envelope["type"] == TYPE
    # 服务端主动推的事件不是任何一次上行请求的回执
    assert envelope["request_id"] is None
    assert envelope["code"] == "0000"
    assert envelope["msg"] == "消息已发布"
    assert envelope["data"] == {"content": "hello"}
    assert envelope["msg_id"]


async def test_every_recipient_of_one_send_gets_the_same_msg_id(
    registry: RecordingRegistry,
) -> None:
    """前端去重的前提：同一条业务消息在所有连接、所有传输、所有实例上是同一个 id。

    改成每条连接各编码一遍就会退化成两个 id，前端把一条消息当成两条。
    """
    await send_to_users([7, 8], {"content": "hello"}, message_type=TYPE)

    ids = {json.loads(message)["msg_id"] for _, message in registry.targeted}

    assert len(ids) == 1


async def test_two_sends_get_different_msg_ids(registry: RecordingRegistry) -> None:
    await send_to_user(7, {"content": "hello"}, message_type=TYPE)
    await send_to_user(7, {"content": "hello"}, message_type=TYPE)

    first, second = (json.loads(message)["msg_id"] for _, message in registry.targeted)

    assert first != second


async def test_duplicate_user_ids_are_only_delivered_once(registry: RecordingRegistry) -> None:
    await send_to_users([7, 8, 7], {"content": "hello"}, message_type=TYPE)

    assert [user_id for user_id, _ in registry.targeted] == [7, 8]


async def test_an_empty_target_list_sends_nothing(
    registry: RecordingRegistry, broker: RecordingBroker
) -> None:
    assert await send_to_users([], {"content": "hello"}, message_type=TYPE) == 0

    assert registry.targeted == []
    assert broker.published == []


async def test_messages_reach_other_instances_by_default(
    registry: RecordingRegistry, broker: RecordingBroker
) -> None:
    await send_to_user(7, {"content": "hello"}, message_type=TYPE)
    await send_to_all({"content": "everyone"}, message_type=TYPE)

    assert [user_ids for user_ids, _ in broker.published] == [[7], []]


async def test_opting_out_of_cross_instance_keeps_the_message_local(
    registry: RecordingRegistry, broker: RecordingBroker
) -> None:
    await send_to_user(7, {"content": "hello"}, message_type=TYPE, cross_instance=False)
    await send_to_users([8], {"content": "hello"}, message_type=TYPE, cross_instance=False)
    await send_to_all({"content": "everyone"}, message_type=TYPE, cross_instance=False)

    assert len(registry.targeted) == 2
    assert len(registry.broadcasts) == 1
    assert broker.published == []


async def test_sending_without_a_broker_still_reaches_local_connections(
    registry: RecordingRegistry,
) -> None:
    """单机部署或关掉 redis 转发时，broker 是 None，三个入口都只发本机而不是报错。"""
    assert await send_to_user(7, {"content": "hello"}, message_type=TYPE) == 1
    assert await send_to_all({"content": "everyone"}, message_type=TYPE) == 2


async def test_a_broadcast_can_be_confined_to_one_tenant(
    registry: RecordingRegistry, broker: RecordingBroker
) -> None:
    """租户号要一路带到注册表和跨实例转发，少一处别的实例就把消息发给所有租户了。"""
    await send_to_all({"content": "维护通知"}, message_type=TYPE, tenant_id="000001")

    assert [tenant_id for tenant_id, _ in registry.broadcasts] == ["000001"]
    assert [delivery.tenant_id for delivery in broker.deliveries] == ["000001"]


async def test_a_broadcast_without_a_tenant_still_reaches_everyone(
    registry: RecordingRegistry, broker: RecordingBroker
) -> None:
    """运维公告要发给所有租户，所以默认仍然是不带条件的群发。"""
    await send_to_all({"content": "停机维护"}, message_type=TYPE)

    assert [tenant_id for tenant_id, _ in registry.broadcasts] == [None]
    assert [delivery.tenant_id for delivery in broker.deliveries] == [None]


async def test_the_registry_can_be_replaced_and_reset() -> None:
    replacement = RecordingRegistry()
    set_registry(replacement)

    assert runtime.get_registry() is replacement

    set_registry(None)

    assert runtime.get_registry() is not replacement


@pytest.fixture
def realtime_enabled(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """让 start_realtime 走完整流程：两种传输至少开一个，且开着 redis 转发。"""
    monkeypatch.setenv("WEBSOCKET_ENABLED", "true")
    monkeypatch.setenv("REALTIME_REDIS_ENABLED", "true")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


async def test_publish_only_mode_forwards_without_consuming(
    registry: RecordingRegistry, realtime_enabled: None
) -> None:
    """后台任务进程要能推送，但不该消费投递指令。

    两个断言各盯一个故障：转发通道没建起来的话，worker 推的消息不报错也不到达；
    订阅了的话，worker 会把别的实例的投递指令收下来然后全部命中 0 条连接。
    """
    server = FakeServer()
    worker_redis = FakePrefixedRedis(server=server, decode_responses=True)
    other_instance = FakePrefixedRedis(server=server, decode_responses=True)

    await start_realtime(worker_redis, subscribe=False)
    try:
        # 一、发布通道要在：send_to_user 得把投递指令发到频道上
        await send_to_user(7, {"content": "hello"}, message_type=TYPE)

        # 二、不订阅：别的实例发来的投递指令不该落到本进程的注册表上
        await other_instance.publish(
            "skroc:global:websocket",
            RealtimeDelivery(source="other", sessionKeys=[9], message="{}").model_dump_json(
                by_alias=True
            ),
        )
        await asyncio.sleep(0.05)

        assert [user_id for user_id, _ in registry.targeted] == [7]
    finally:
        await close_realtime()


async def test_close_is_safe_for_a_broker_that_never_subscribed(
    registry: RecordingRegistry, realtime_enabled: None
) -> None:
    """发布专用的 broker 从没 start 过，关闭时不能因为 listener/pubsub 是 None 就炸。"""
    redis = FakePrefixedRedis(server=FakeServer(), decode_responses=True)
    await start_realtime(redis, subscribe=False)

    await close_realtime()

    assert runtime._broker is None
