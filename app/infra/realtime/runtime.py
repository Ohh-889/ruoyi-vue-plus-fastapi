"""实时推送的运行时装配及业务调用入口。

业务代码从这里发消息，三个入口只差接收范围：``send_to_user`` / ``send_to_users`` /
``send_to_all``。返回值统一是**本进程**发送成功的连接数。

三个入口都不区分传输方式：目标用户挂的是 WebSocket 还是 SSE，由他自己连的时候决定，
业务侧只说发给谁。

``cross_instance`` 默认开着。关掉它只发本机，单机开发看不出任何区别，扩到多实例之后
别的机器上的连接会静默收不到 —— 这类故障不会在开发环境暴露，所以默认必须站在安全那边，
想省掉这次 redis publish 得自己写出来。

反过来，``cross_instance=True`` 也不保证一定转发：``REALTIME_REDIS_ENABLED`` 关掉时
broker 压根没起来，三个入口都退化成只发本机。
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable
from uuid import uuid4

from app.config import get_settings
from app.infra.realtime.broker import RedisRealtimeBroker
from app.infra.realtime.constants import REALTIME_TOPIC
from app.infra.realtime.models import RealtimeDelivery, encode_message
from app.infra.realtime.registry import ConnectionRegistry
from app.infra.redis import PrefixedRedis

# 进程身份，broker 靠它认出自己发出去的消息、不再回投给本机。uuid4 是纯计算，放在 import
# 期没有副作用；连接注册表就不行了，见 get_registry。
_instance_id = uuid4().hex
_registry: ConnectionRegistry | None = None
_broker: RedisRealtimeBroker | None = None


def get_registry() -> ConnectionRegistry:
    """惰性创建，避免 import 期就构造持有事件循环相关状态的对象。"""
    global _registry
    if _registry is None:
        _registry = ConnectionRegistry()
    return _registry


def set_registry(registry: ConnectionRegistry | None) -> None:
    """测试用：换成自己的注册表，传 None 恢复成下次调用时重建。"""
    global _registry
    _registry = registry


async def start_realtime(redis: PrefixedRedis) -> None:
    global _broker
    settings = get_settings()
    if not settings.websocket_enabled and not settings.sse_enabled:
        return
    if not settings.realtime_redis_enabled:
        return
    if _broker is not None:
        return
    prefix = settings.redis_prefix.rstrip(":")
    topic = settings.realtime_redis_channel.strip() or REALTIME_TOPIC
    channel = f"{prefix}:{topic}" if prefix else topic
    broker = RedisRealtimeBroker(
        redis,
        get_registry(),
        channel=channel,
        instance_id=_instance_id,
    )
    await broker.start()
    _broker = broker


async def close_realtime() -> None:
    global _broker
    broker, _broker = _broker, None
    if broker is not None:
        await broker.close()
    await get_registry().close_all()


async def send_to_user(
    user_id: int,
    data: object,
    *,
    msg: str = "ok",
    cross_instance: bool = True,
) -> int:
    """发给一个用户的全部在线连接。"""
    return await send_to_users([user_id], data, msg=msg, cross_instance=cross_instance)


async def send_to_users(
    user_ids: Iterable[int],
    data: object,
    *,
    msg: str = "ok",
    cross_instance: bool = True,
) -> int:
    """发给这些用户的全部在线连接。

    返回值只统计本机。转发给其他实例走的是 redis pub/sub，至多一次、没有回执，所以别的
    机器上投递了几条这边不知道，也不等。
    """
    targets = list(dict.fromkeys(user_ids))  # 去重：调用方传了重复 id 时不该收到两条
    if not targets:
        return 0
    message = encode_message(data, msg=msg)
    registry = get_registry()
    sent = sum(
        await asyncio.gather(*(registry.send_to_user(user_id, message) for user_id in targets))
    )
    if cross_instance:
        await _forward(RealtimeDelivery(source=_instance_id, sessionKeys=targets, message=message))
    return sent


async def send_to_all(
    data: object,
    *,
    msg: str = "ok",
    tenant_id: str | None = None,
    cross_instance: bool = True,
) -> int:
    """发给全部在线连接。

    ``tenant_id`` 决定"全部"的范围：给了就只发这个租户的在线连接，不给是**所有租户**都收得
    到。多租户部署里发业务内容必须传，否则 A 租户的东西会推到 B 租户的人面前；不传只适用于
    停机维护这类本来就要通知到所有人的运维公告。
    """
    message = encode_message(data, msg=msg)
    sent = await get_registry().broadcast(message, tenant_id=tenant_id)
    if cross_instance:
        await _forward(RealtimeDelivery(source=_instance_id, message=message, tenantId=tenant_id))
    return sent


async def _forward(delivery: RealtimeDelivery) -> None:
    if _broker is not None:
        await _broker.publish(delivery)
