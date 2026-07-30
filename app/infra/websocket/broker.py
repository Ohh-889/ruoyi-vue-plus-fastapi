"""基于 Redis Pub/Sub 的跨进程 WebSocket 消息转发。"""

from __future__ import annotations

import asyncio
import logging
from contextlib import suppress

from redis.asyncio.client import PubSub

from app.infra.redis import PrefixedRedis
from app.infra.websocket.manager import WebSocketConnectionManager
from app.infra.websocket.models import WebSocketDelivery

logger = logging.getLogger(__name__)


class RedisWebSocketBroker:
    """订阅一个 Redis channel，并把收到的消息投递到本机连接。

    Pub/Sub 是在线、至多一次的通知通道，不承担离线消息或必达语义。
    """

    def __init__(
        self,
        redis: PrefixedRedis,
        manager: WebSocketConnectionManager,
        *,
        channel: str,
        instance_id: str,
    ) -> None:
        self._redis = redis
        self._manager = manager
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
            self._listen(), name=f"websocket-broker:{self._channel}"
        )

    async def publish(self, delivery: WebSocketDelivery) -> None:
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
                    delivery = WebSocketDelivery.model_validate_json(item["data"])
                except Exception:
                    logger.exception("忽略格式错误的 WebSocket Redis 消息")
                    continue
                if delivery.source == self._instance_id:
                    continue
                if delivery.user_ids:
                    await asyncio.gather(
                        *(
                            self._manager.send_to_user(user_id, delivery.message)
                            for user_id in delivery.user_ids
                        )
                    )
                else:
                    await self._manager.broadcast(delivery.message)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("WebSocket Redis 订阅任务异常退出")
