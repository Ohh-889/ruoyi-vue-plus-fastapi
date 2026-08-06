"""基于 Redis Pub/Sub 的跨进程消息转发。"""

from __future__ import annotations

import asyncio
import logging
from contextlib import suppress

from redis.asyncio.client import PubSub

from app.infra.realtime.models import RealtimeDelivery
from app.infra.realtime.registry import ConnectionRegistry
from app.infra.redis import PrefixedRedis

logger = logging.getLogger(__name__)


class RedisRealtimeBroker:
    """订阅一个 Redis channel，并把收到的消息投递到本机连接。

    Pub/Sub 是在线、至多一次的通知通道，不承担离线消息或必达语义。
    """

    def __init__(
        self,
        redis: PrefixedRedis,
        registry: ConnectionRegistry,
        *,
        channel: str,
        instance_id: str,
    ) -> None:
        self._redis = redis
        self._registry = registry
        self._channel = channel
        self._instance_id = instance_id
        self._pubsub: PubSub | None = None
        self._listener: asyncio.Task[None] | None = None

    async def start(self) -> None:
        if self._listener is not None:
            return
        self._pubsub = self._redis.pubsub(ignore_subscribe_messages=True)
        await self._pubsub.subscribe(self._channel)
        self._listener = asyncio.create_task(
            self._listen(), name=f"realtime-broker:{self._channel}"
        )

    async def publish(self, delivery: RealtimeDelivery) -> None:
        await self._redis.publish(
            self._channel,
            delivery.model_dump_json(by_alias=True),
        )

    async def close(self) -> None:
        listener, pubsub = self._listener, self._pubsub
        self._listener = None
        self._pubsub = None
        if listener is not None:
            listener.cancel()
            with suppress(asyncio.CancelledError):
                await listener
        if pubsub is not None:
            await pubsub.unsubscribe(self._channel)
            await pubsub.aclose()

    async def _listen(self) -> None:
        assert self._pubsub is not None
        try:
            async for item in self._pubsub.listen():
                if item["type"] != "message":
                    continue
                try:
                    delivery = RealtimeDelivery.model_validate_json(item["data"])
                except Exception:
                    logger.exception("忽略格式错误的实时推送 Redis 消息")
                    continue
                if delivery.source == self._instance_id:
                    continue
                if delivery.user_ids:
                    await asyncio.gather(
                        *(
                            self._registry.send_to_user(user_id, delivery.message)
                            for user_id in delivery.user_ids
                        )
                    )
                else:
                    await self._registry.broadcast(delivery.message, tenant_id=delivery.tenant_id)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("实时推送 Redis 订阅任务异常退出")
