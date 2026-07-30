"""WebSocket 运行时装配及业务调用入口。"""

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

_instance_id = uuid4().hex
_manager = WebSocketConnectionManager()
_broker: RedisWebSocketBroker | None = None


def get_websocket_manager() -> WebSocketConnectionManager:
    return _manager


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
        _manager,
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
    await _manager.close_all()


async def send_message(user_id: int, data: object, *, msg: str = "ok") -> int:
    """只向本进程中指定用户的全部连接发送消息。"""
    message = encode_websocket_message(data, msg=msg)
    return await _manager.send_to_user(user_id, message)


async def publish_message(user_ids: Iterable[int], data: object, *, msg: str = "ok") -> int:
    """向指定用户发布消息，本机立即发送，并同步给其他实例。"""
    message = encode_websocket_message(data, msg=msg)
    targets = list(dict.fromkeys(user_ids))
    sent = sum(
        await asyncio.gather(*(_manager.send_to_user(user_id, message) for user_id in targets))
    )
    if _broker is not None and targets:
        await _broker.publish(
            WebSocketDelivery(source=_instance_id, sessionKeys=targets, message=message)
        )
    return sent


async def publish_all(data: object, *, msg: str = "ok") -> int:
    """向全部在线连接发布消息。"""
    message = encode_websocket_message(data, msg=msg)
    sent = await _manager.broadcast(message)
    if _broker is not None:
        await _broker.publish(WebSocketDelivery(source=_instance_id, message=message))
    return sent
