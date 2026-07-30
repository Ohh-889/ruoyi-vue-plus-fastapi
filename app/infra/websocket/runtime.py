"""WebSocket 运行时装配及业务调用入口。

业务代码从这里发消息，三个入口只差接收范围：``send_to_user`` / ``send_to_users`` /
``send_to_all``。返回值统一是**本进程**发送成功的连接数。

``cross_instance`` 默认开着。关掉它只发本机，单机开发看不出任何区别，扩到多实例之后
别的机器上的连接会静默收不到 —— 这类故障不会在开发环境暴露，所以默认必须站在安全那边，
想省掉这次 redis publish 得自己写出来。

反过来，``cross_instance=True`` 也不保证一定转发：``WEBSOCKET_REDIS_ENABLED`` 关掉时
broker 压根没起来，三个入口都退化成只发本机。
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable
from uuid import uuid4

from app.config import get_settings
from app.infra.redis import PrefixedRedis
from app.infra.websocket.broker import RedisWebSocketBroker
from app.infra.websocket.constants import WEB_SOCKET_TOPIC
from app.infra.websocket.manager import WebSocketConnectionManager
from app.infra.websocket.models import WebSocketDelivery, encode_websocket_message

# 进程身份，broker 靠它认出自己发出去的消息、不再回投给本机。uuid4 是纯计算，放在 import
# 期没有副作用；连接注册表就不行了，见 get_websocket_manager。
_instance_id = uuid4().hex
_manager: WebSocketConnectionManager | None = None
_broker: RedisWebSocketBroker | None = None


def get_websocket_manager() -> WebSocketConnectionManager:
    """惰性创建，避免 import 期就构造持有事件循环相关状态的对象。"""
    global _manager
    if _manager is None:
        _manager = WebSocketConnectionManager()
    return _manager


def set_websocket_manager(manager: WebSocketConnectionManager | None) -> None:
    """测试用：换成自己的注册表，传 None 恢复成下次调用时重建。"""
    global _manager
    _manager = manager


async def start_websocket(redis: PrefixedRedis) -> None:
    global _broker
    settings = get_settings()
    if not settings.websocket_enabled or not settings.websocket_redis_enabled:
        return
    if _broker is not None:
        return
    prefix = settings.redis_prefix.rstrip(":")
    topic = settings.websocket_redis_channel.strip() or WEB_SOCKET_TOPIC
    channel = f"{prefix}:{topic}" if prefix else topic
    broker = RedisWebSocketBroker(
        redis,
        get_websocket_manager(),
        channel=channel,
        instance_id=_instance_id,
    )
    await broker.start()
    _broker = broker


async def close_websocket() -> None:
    global _broker
    broker, _broker = _broker, None
    if broker is not None:
        await broker.close()
    await get_websocket_manager().close_all()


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
    message = encode_websocket_message(data, msg=msg)
    manager = get_websocket_manager()
    sent = sum(
        await asyncio.gather(*(manager.send_to_user(user_id, message) for user_id in targets))
    )
    if cross_instance:
        await _forward(WebSocketDelivery(source=_instance_id, sessionKeys=targets, message=message))
    return sent


async def send_to_all(
    data: object,
    *,
    msg: str = "ok",
    cross_instance: bool = True,
) -> int:
    """发给全部在线连接。"""
    message = encode_websocket_message(data, msg=msg)
    sent = await get_websocket_manager().broadcast(message)
    if cross_instance:
        await _forward(WebSocketDelivery(source=_instance_id, message=message))
    return sent


async def _forward(delivery: WebSocketDelivery) -> None:
    if _broker is not None:
        await _broker.publish(delivery)
