from __future__ import annotations

import asyncio

from fakeredis import FakeServer

from app.infra.realtime import ConnectionRegistry, RealtimeDelivery
from app.infra.realtime.broker import RedisRealtimeBroker
from tests.infra.redis.conftest import FakePrefixedRedis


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
        return 1


async def wait_until(predicate: object) -> None:
    for _ in range(50):
        if callable(predicate) and predicate():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("Redis 实时推送消息未在限定时间内送达")


async def test_broker_forwards_targeted_and_broadcast_messages() -> None:
    server = FakeServer()
    publisher_redis = FakePrefixedRedis(server=server, decode_responses=True)
    subscriber_redis = FakePrefixedRedis(server=server, decode_responses=True)
    registry = RecordingRegistry()
    broker = RedisRealtimeBroker(
        subscriber_redis,
        registry,
        channel="skroc:global:websocket",
        instance_id="subscriber",
    )
    await broker.start()
    try:
        await publisher_redis.publish(
            "skroc:global:websocket",
            RealtimeDelivery(
                source="publisher", sessionKeys=[7, 8], message="targeted"
            ).model_dump_json(by_alias=True),
        )
        await wait_until(lambda: len(registry.targeted) == 2)

        await publisher_redis.publish(
            "skroc:global:websocket",
            RealtimeDelivery(source="publisher", message="broadcast").model_dump_json(
                by_alias=True
            ),
        )
        await wait_until(lambda: registry.broadcasts == [(None, "broadcast")])

        assert registry.targeted == [(7, "targeted"), (8, "targeted")]
    finally:
        await broker.close()
        await publisher_redis.aclose()
        await subscriber_redis.aclose()


async def test_broker_keeps_a_broadcast_inside_its_tenant() -> None:
    """跨实例转发丢了租户号的话，别的机器上就成了全员群发。"""
    server = FakeServer()
    publisher_redis = FakePrefixedRedis(server=server, decode_responses=True)
    subscriber_redis = FakePrefixedRedis(server=server, decode_responses=True)
    registry = RecordingRegistry()
    broker = RedisRealtimeBroker(
        subscriber_redis,
        registry,
        channel="skroc:global:websocket",
        instance_id="subscriber",
    )
    await broker.start()
    try:
        await publisher_redis.publish(
            "skroc:global:websocket",
            RealtimeDelivery(
                source="publisher", message="broadcast", tenantId="000001"
            ).model_dump_json(by_alias=True),
        )

        await wait_until(lambda: registry.broadcasts == [("000001", "broadcast")])
    finally:
        await broker.close()
        await publisher_redis.aclose()
        await subscriber_redis.aclose()


async def test_broker_ignores_messages_from_its_own_instance() -> None:
    server = FakeServer()
    redis = FakePrefixedRedis(server=server, decode_responses=True)
    registry = RecordingRegistry()
    broker = RedisRealtimeBroker(
        redis,
        registry,
        channel="skroc:global:websocket",
        instance_id="same",
    )
    await broker.start()
    try:
        await broker.publish(RealtimeDelivery(source="same", message="duplicate"))
        await asyncio.sleep(0.02)
        assert registry.broadcasts == []
    finally:
        await broker.close()
        await redis.aclose()
