"""固定窗口限流：window 时间内同一个（动作，标识）最多放行 limit 次。

每对（动作，标识）一个计数器，第一次请求创建它并设过期，窗口到点计数器自己消失，
下一次请求又是新窗口的第一次。不需要定时任务清零。

窗口是固定的不是滑动的，所以边界上最多能放过两倍的量：窗口末尾打满 limit 次，
窗口刚翻过又打满 limit 次。防爆破、防刷发码这类场景不在乎这一点，真需要精确整流的地方
（按量计费的下游、配额结算）不要用它，那时该上滑动窗口或令牌桶。

这里只回答"放不放行"，不抛异常，因为它不只服务于 HTTP —— 定时任务和消息消费者
也可能要限自己的调用频率。把限流结果转成 429 是接口层的事，见 app/api/ratelimit.py。

计数与 IO 都建在 counter.incr_with_ttl 上，那里说明了为什么自增和设过期必须是一条命令。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import timedelta

from app.infra.redis.client import PrefixedRedis, get_redis_client
from app.infra.redis.counter import incr_with_ttl

# 计数器都收在这个命名空间下，方便运维单独观察，也让 delete_by_pattern("global:rate:*")
# 有意义。global 开头表示不按租户隔离：登录接口的限流发生在拿到身份之前，同一个 IP 在登录前
# 和登录后要落在同一个计数器上，否则换个时机就能把额度用两遍。
_KEY_NAMESPACE = "global:rate"


@dataclass(frozen=True, slots=True)
class RateLimitDecision:
    """这次请求的裁决结果。"""

    allowed: bool
    # 本窗口内还能再来几次，拦下时是 0
    remaining: int
    # 还要等几秒窗口才翻页，放行时是 0。给 HTTP 的 Retry-After 用。
    retry_after: int


async def check_rate_limit(
    action: str,
    identifier: str,
    *,
    limit: int,
    window: timedelta,
    client: PrefixedRedis | None = None,
) -> RateLimitDecision:
    """记一次请求并判断这次要不要放行。有副作用，被拦下的那次也算进计数。

    action 是限流场景名（"login_ip"），identifier 是限谁（IP、用户 ID、手机号）。
    两个都进 key，所以不同场景之间互不影响，同一场景下不同标识各限各的。

    被拦下的请求也累加计数，于是持续打满的客户端会一直被拦到窗口结束。
    想让它"安静一段时间就放行"应该调大 window，而不是让超限的请求不计数。
    """
    if not action:
        raise ValueError("action 不能为空，空场景名会让所有接口共用一个计数器")
    if not identifier:
        raise ValueError("identifier 不能为空，空标识会让所有调用方共用一个计数器")
    if limit < 1:
        raise ValueError("limit 至少是 1，配成 0 等于把接口关掉，该用开关而不是限流")

    redis = client or get_redis_client()
    key = f"{_KEY_NAMESPACE}:{action}:{identifier}"
    used = await incr_with_ttl(key, ttl=window, client=redis)

    if used <= limit:
        return RateLimitDecision(allowed=True, remaining=limit - used, retry_after=0)
    return RateLimitDecision(allowed=False, remaining=0, retry_after=await _window_left(redis, key))


async def _window_left(redis: PrefixedRedis, key: str) -> int:
    """窗口还剩几秒，向上取整。

    多一次往返，但只发生在已经被拦下的请求上，正常流量该走几条命令还是几条。

    PTTL 返回负数说明计数器在这两条命令之间刚好过期，也就是窗口已经翻页了，
    这时回 1 秒即可。max 顺带兜住了不足 1 秒的余量：回 0 等于告诉客户端立刻重试。
    """
    milliseconds = await redis.pttl(key)
    return max(1, math.ceil(milliseconds / 1000))
