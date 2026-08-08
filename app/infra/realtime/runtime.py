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
import logging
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
logger = logging.getLogger(__name__)

_instance_id = uuid4().hex
# 本进程的连接注册表。惰性建，见 get_registry。
_registry: ConnectionRegistry | None = None
# 跨实例转发用的订阅端。没开 REALTIME_REDIS_ENABLED 时一直是 None，此时三个发送入口
# 都退化成只发本机。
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


async def start_realtime(redis: PrefixedRedis, *, subscribe: bool = True) -> None:
    """在 lifespan 里起跨实例订阅。两种传输都没开、或者没开 redis 转发时直接返回。

    channel 名要带项目前缀：多个项目共用一台 redis 时，不带前缀会互相收到对方的推送，
    而那种串消息在日志里看起来像"莫名多出来的通知"。

    ``subscribe=False`` 只建发布通道，不订阅。给后台任务进程用（taskiq worker 这类）：
    它要往用户的连接上推消息，但自己不持有任何连接。

    这个开关不能省，因为两个方向都会出问题：

    - 后台进程完全不调本函数，``_broker`` 就是 None，``send_to_*`` 静静地只发本机、
      而本机一条连接都没有 —— 推送不报错也不到达，是最难查的那种故障。
    - 后台进程照常订阅，它会收下每一条跨实例投递指令，然后逐个 user 走一遍
      ``registry.send_to_user`` 全部命中 0 条。不算错，但 worker 越多这份空转越大。
    """
    global _broker
    settings = get_settings()
    if not settings.websocket_enabled and not settings.sse_enabled:
        logger.info("实时推送未启用（WEBSOCKET_ENABLED 和 SSE_ENABLED 都是 false）")
        return
    if not settings.realtime_redis_enabled:
        # 这条一定要打出来：关掉之后多实例部署上别的机器的连接会静默收不到消息，而单机
        # 开发看不出任何区别。
        logger.warning("实时推送跨实例转发已关闭，消息只发本机 instance_id=%s", _instance_id)
        return
    if _broker is not None:
        logger.debug("实时推送跨实例转发已经起过了，跳过")
        return
    prefix = settings.redis_prefix.rstrip(":")

    def qualified(raw: str, fallback: str) -> str:
        topic = raw.strip() or fallback
        return f"{prefix}:{topic}" if prefix else topic

    channel = qualified(settings.realtime_redis_channel, REALTIME_TOPIC)
    broker = RedisRealtimeBroker(
        redis,
        get_registry(),
        channel=channel,
        instance_id=_instance_id,
    )
    # 只有订阅端需要 start()：publish 只用 redis 客户端，不碰 pubsub 句柄和后台任务。
    # 因此发布专用模式下 broker 从不 start，close_realtime 也照样能收（close 对没起过的
    # listener/pubsub 都是空操作）。
    if subscribe:
        await broker.start()
    _broker = broker
    # 频道名带项目前缀，两个项目共用一台 redis 时靠它隔开。启动时打出来，串消息的时候
    # 一眼能看出两个部署是不是订到了同一个频道上。
    # 订阅与否也打出来：发布专用的进程收不到消息是正常的，日志里要能区分这和"订阅挂了"。
    logger.info(
        "实时推送已启动 instance_id=%s 投递频道=%s 模式=%s",
        _instance_id,
        channel,
        "收发" if subscribe else "仅发布",
    )


async def close_realtime() -> None:
    """先停订阅再关连接。顺序反了的话，正在投递的消息会撞上已经关掉的连接。

    必须排在关 redis 客户端之前，见 main.py 的 lifespan。
    """
    global _broker
    broker, _broker = _broker, None
    if broker is not None:
        await broker.close()
    registry = get_registry()
    # 先数再关，关完就是 0 了。这个数能说明发版时踢掉了多少人。
    remaining = await registry.connection_count()
    await registry.close_all()
    logger.info("实时推送已停止 instance_id=%s 关闭连接=%d 条", _instance_id, remaining)


async def send_to_user(
    user_id: int,
    data: object,
    *,
    # 消息类型，前端按它分支。命名是 `模块.资源.动作`，由发消息的模块自己定。
    message_type: str,
    # 信封的 msg 字段，失败时前端会直接弹出来。
    msg: str = "ok",
    # 关掉就只发本机。单机开发看不出区别，多实例上别的机器会静默收不到。
    cross_instance: bool = True,
) -> int:
    """发给一个用户的全部在线连接：多设备、多标签页、WebSocket 和 SSE 都算。"""
    return await send_to_users(
        [user_id],
        data,
        message_type=message_type,
        msg=msg,
        cross_instance=cross_instance,
    )


async def send_to_users(
    # 收件人。重复的会被去掉，空的直接返回 0（群发用 send_to_all，不是传空列表）。
    user_ids: Iterable[int],
    data: object,
    *,
    message_type: str,
    msg: str = "ok",
    cross_instance: bool = True,
) -> int:
    """发给这些用户的全部在线连接。

    返回值只统计本机。转发给其他实例走的是 redis pub/sub，至多一次、没有回执，所以别的
    机器上投递了几条这边不知道，也不等。
    """
    # 去重且保序：调用方传了重复 id 时不该收到两条。set 会打乱顺序，投递日志就没法和
    # 调用处对着看了。
    targets = list(dict.fromkeys(user_ids))
    if not targets:
        return 0
    # 只编码一次。这个字符串会原样发给每条连接、也原样进跨实例消息，所以里面那个 msg_id
    # 在所有传输和所有实例上是同一个 —— 前端就靠它去重。
    message = encode_message(message_type, data, msg=msg)
    registry = get_registry()
    sent = sum(
        await asyncio.gather(*(registry.send_to_user(user_id, message) for user_id in targets))
    )
    if cross_instance:
        await _forward(RealtimeDelivery(source=_instance_id, sessionKeys=targets, message=message))
    # "为什么前端没收到"的第一现场：本机命中 0 条就说明这些人的连接不在本进程上，接着去看
    # 别的实例有没有收到那条转发。
    logger.info(
        "定向投递 type=%s users=%s 本机命中=%d 条 跨实例转发=%s",
        message_type,
        targets,
        sent,
        "是" if cross_instance and _broker is not None else "否",
    )
    return sent


async def send_to_all(
    data: object,
    *,
    message_type: str,
    msg: str = "ok",
    # 限定租户。不给是所有租户都收得到，多租户部署里发业务内容必须给。
    tenant_id: str | None = None,
    cross_instance: bool = True,
) -> int:
    """发给全部在线连接。

    ``tenant_id`` 决定"全部"的范围：给了就只发这个租户的在线连接，不给是**所有租户**都收得
    到。多租户部署里发业务内容必须传，否则 A 租户的东西会推到 B 租户的人面前；不传只适用于
    停机维护这类本来就要通知到所有人的运维公告。
    """
    message = encode_message(message_type, data, msg=msg)
    sent = await get_registry().broadcast(message, tenant_id=tenant_id)
    if cross_instance:
        await _forward(RealtimeDelivery(source=_instance_id, message=message, tenantId=tenant_id))
    # tenant_id 是 None 时明确写出"所有租户"，别让人以为是漏打了：那种群发会把内容推给
    # 别的租户的人，日志里必须看得见。
    logger.info(
        "群发 type=%s 租户=%s 本机命中=%d 条 跨实例转发=%s",
        message_type,
        tenant_id or "所有租户",
        sent,
        "是" if cross_instance and _broker is not None else "否",
    )
    return sent


async def _forward(delivery: RealtimeDelivery) -> None:
    """转发投递指令给其他实例。没起 broker 就什么都不做，调用方不用先判断。"""
    if _broker is not None:
        await _broker.publish(delivery)
