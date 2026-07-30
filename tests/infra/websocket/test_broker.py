from __future__ import annotations

import asyncio

from fakeredis import FakeServer

from app.infra.websocket import WebSocketConnectionManager, WebSocketDelivery
from app.infra.websocket.broker import RedisWebSocketBroker
from tests.infra.redis.conftest import FakePrefixedRedis


class RecordingManager(WebSocketConnectionManager):
    def __init__(self) -> None:
        super().__init__()
        self.targeted: list[tuple[int, str]] = []
        self.broadcasts: list[str] = []

    async def send_to_user(self, user_id: int, message: str) -> int:
        self.targeted.append((user_id, message))
        return 1

    async def broadcast(self, message: str) -> int:
        self.broadcasts.append(message)
        return 1


async def wait_until(predicate: object) -> None:
    for _ in range(50):
        if callable(predicate) and predicate():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("Redis WebSocket 消息未在限定时间内送达")


async def test_broker_forwards_targeted_and_broadcast_messages() -> None:
    server = FakeServer()
    publisher_redis = FakePrefixedRedis(server=server, decode_responses=True)
    subscriber_redis = FakePrefixedRedis(server=server, decode_responses=True)
    manager = RecordingManager()
    broker = RedisWebSocketBroker(
        subscriber_redis,
        manager,
        channel="skroc:global:websocket",
        instance_id="subscriber",
    )
    await broker.start()
    try:
        await publisher_redis.publish(
            "skroc:global:websocket",
            WebSocketDelivery(
                source="publisher", sessionKeys=[7, 8], message="targeted"
            ).model_dump_json(by_alias=True),
        )
        await wait_until(lambda: len(manager.targeted) == 2)

        await publisher_redis.publish(
            "skroc:global:websocket",
            WebSocketDelivery(source="publisher", message="broadcast").model_dump_json(
                by_alias=True
            ),
        )
        await wait_until(lambda: manager.broadcasts == ["broadcast"])

        assert manager.targeted == [(7, "targeted"), (8, "targeted")]
    finally:
        await broker.close()
        await publisher_redis.aclose()
        await subscriber_redis.aclose()


async def test_broker_ignores_messages_from_its_own_instance() -> None:
    server = FakeServer()
    redis = FakePrefixedRedis(server=server, decode_responses=True)
    manager = RecordingManager()
    broker = RedisWebSocketBroker(
        redis,
        manager,
        channel="skroc:global:websocket",
        instance_id="same",
    )
    await broker.start()
    try:
        await broker.publish(WebSocketDelivery(source="same", message="duplicate"))
        await asyncio.sleep(0.02)
        assert manager.broadcasts == []
    finally:
        await broker.close()
        await redis.aclose()
