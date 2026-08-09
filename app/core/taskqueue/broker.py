"""taskiq broker 的装配。

用 RedisStreamBroker 而不是 ListQueueBroker：Stream 有消费组和 ack，worker 崩了消息会重投
给别的 worker。List 是 LPUSH/BRPOP，取出后进程挂掉那条就没了 —— 而我们的任务表里那行已经
是 sent 状态，要等卡死回收扫到才能重来，白等一个回收周期。

InMemoryBroker 给测试用：不需要真的起 Redis，任务同步执行。
"""

from __future__ import annotations

from taskiq import AsyncBroker, InMemoryBroker, SimpleRetryMiddleware

from app.config import get_settings


def _build() -> AsyncBroker:
    settings = get_settings()
    if not getattr(settings, "taskqueue_enabled", True):
        return InMemoryBroker()

    from taskiq_redis import RedisAsyncResultBackend, RedisStreamBroker

    return RedisStreamBroker(url=settings.redis_url).with_result_backend(
        RedisAsyncResultBackend(settings.redis_url)
    )


# 即时重试只管偶发失败（网络抖动、MySQL 死锁）：3 次以内、进程内、不落库。
# 持续失败（供应商挂了）由任务表的 attempts + fire_at 接管，能退避到小时级并跨重启。
broker: AsyncBroker = _build().with_middlewares(SimpleRetryMiddleware(default_retry_count=3))
