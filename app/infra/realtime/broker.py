"""基于 Redis Pub/Sub 的跨进程消息转发。

订阅一个投递频道，收到 ``RealtimeDelivery`` 就往本机连接上写 —— 一条消息发给谁由发布方
决定，这一端只负责投递。
"""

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
    """订阅投递频道，把别的实例发来的投递指令投给本机连接。

    Pub/Sub 是在线、至多一次的通知通道，不承担离线消息或必达语义。
    """

    def __init__(
        self,
        redis: PrefixedRedis,
        # 收到投递指令之后投给谁。传进来而不是用 get_registry()，测试才能换成 fake。
        registry: ConnectionRegistry,
        *,
        # 已经带上项目前缀的投递频道名，前缀由 start_realtime 拼好。不同项目共用一台
        # redis 时，前缀是唯一防止串消息的东西。
        channel: str,
        # 本进程的身份，用来认出自己发出去的回环消息。
        instance_id: str,
    ) -> None:
        self._redis = redis
        self._registry = registry
        self._channel = channel
        self._instance_id = instance_id
        # 订阅句柄。start 之前是 None，close 之后回到 None。
        self._pubsub: PubSub | None = None
        # 收消息的后台任务。它同时是"起没起过"的标记，见 start 的幂等判断。
        self._listener: asyncio.Task[None] | None = None

    async def start(self) -> None:
        """订阅 channel 并起收消息的后台任务。重复调用直接返回。

        幂等是必须的：lifespan 在多 worker、热重载下可能走到不止一次，起两个 listener
        会让每条跨实例消息投递两遍。
        """
        if self._listener is not None:
            return
        # ignore_subscribe_messages：订阅确认那条不是业务消息，放进来会走到 _listen 的
        # 解析分支然后报格式错误
        self._pubsub = self._redis.pubsub(ignore_subscribe_messages=True)
        await self._pubsub.subscribe(self._channel)
        self._listener = asyncio.create_task(
            self._listen(), name=f"realtime-broker:{self._channel}"
        )
        logger.info(
            "Redis 订阅已建立 instance_id=%s 投递频道=%s",
            self._instance_id,
            self._channel,
        )

    async def publish(self, delivery: RealtimeDelivery) -> None:
        """把一条投递命令发到投递频道，让其他实例投给它们自己的连接。

        by_alias=True 不能省：字段在模型里叫 user_ids / tenant_id，线上协议是
        sessionKeys / tenantId，漏了别的实例会认成"这是一次全员群发"。
        """
        await self._redis.publish(
            self._channel,
            delivery.model_dump_json(by_alias=True),
        )

    async def close(self) -> None:
        """退订并停掉后台任务。在 lifespan 里由 close_realtime 调。

        必须排在关 redis 客户端之前：反了的话 listener 会在一个已经关掉的连接上醒来。
        """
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
        logger.info("Redis 订阅已停止 instance_id=%s", self._instance_id)

    async def _listen(self) -> None:
        """投递收到的每条消息，直到被取消。

        整个循环外面兜一层 except：这个任务一旦静默退出，跨实例推送就全断了而且没有任何
        报错，只表现为"别的机器上的人收不到消息"。
        """
        assert self._pubsub is not None
        try:
            async for item in self._pubsub.listen():
                if item["type"] != "message":
                    continue
                await self._deliver(item["data"])
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("实时推送 Redis 订阅任务异常退出")

    async def _deliver(self, raw: str | bytes) -> None:
        """把信封写到本机连接上。"""
        try:
            delivery = RealtimeDelivery.model_validate_json(raw)
        except Exception:
            logger.exception("忽略格式错误的实时推送 Redis 消息")
            return
        # 自己发的回环：本机连接在 send_to_users 里已经同步发过一次了，这里再发一遍前端会
        # 收到两条。redis pub/sub 的发布者一定会收到自己的消息。
        if delivery.source == self._instance_id:
            logger.debug("跳过自己发布的投递指令 source=%s", delivery.source)
            return
        if delivery.user_ids:
            counts = await asyncio.gather(
                *(
                    self._registry.send_to_user(user_id, delivery.message)
                    for user_id in delivery.user_ids
                )
            )
            logger.info(
                "收到跨实例定向投递 source=%s users=%s 本机命中=%d 条",
                delivery.source,
                delivery.user_ids,
                sum(counts),
            )
        else:
            sent = await self._registry.broadcast(delivery.message, tenant_id=delivery.tenant_id)
            logger.info(
                "收到跨实例群发 source=%s 租户=%s 本机命中=%d 条",
                delivery.source,
                delivery.tenant_id or "所有租户",
                sent,
            )
