"""发号器实现：复用 `app.infra.redis.sequence`。

这层薄适配存在的意义，是让领域层只认 `SerialGenerator` 这个端口，不认 redis：
以后换成数据库序列或雪花 ID，只改这一个文件。
"""

from __future__ import annotations

from app.infra.redis import PrefixedRedis
from app.infra.redis.sequence import Period, next_serial

#: 单号前缀，运营一眼能看出是订单。宽度 6 = 单日 99 万单以内保持定长
_PREFIX = "ORD"
_WIDTH = 6


class RedisSerialGenerator:
    """实现 `domain.ports.SerialGenerator`。"""

    def __init__(self, redis: PrefixedRedis) -> None:
        self._redis = redis

    async def next(self) -> str:
        return await next_serial(_PREFIX, period=Period.DAY, width=_WIDTH, client=self._redis)
