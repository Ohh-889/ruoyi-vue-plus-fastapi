"""Redis 设施：客户端本身，以及建在它上面的能力。

    client.py    前缀改写机制 + JSON 存取 + 批量删 + 全局单例
    keyspec.py   每个命令的 key 长在第几个参数上（用到新命令来这里补）
    codec.py     哪些类型可以进 JSON 缓存
    decoding.py  读命令返回值的类型收窄（redis-py 的注解不看 decode_responses）
    counter.py   带过期时间的原子计数器（限额、失败锁定）
    ratelimit.py 固定窗口限流
    sequence.py  业务单号发号器

按改动理由分文件：keyspec.py 和 codec.py 是两张会独立生长的策略表，改它们不需要看懂
客户端；client.py 里那几个类是同一个机制，拆开只会让一件事散在几处。

包根只导出客户端，建在 redis 之上的能力各自成模块、各自 import：

    from app.infra.redis import get_redis_client        # 客户端
    from app.infra.redis.counter import incr_with_ttl        # 原子计数器
    from app.infra.redis.ratelimit import check_rate_limit   # 固定窗口限流
    from app.infra.redis.sequence import next_serial         # 业务单号发号器

这些能力不并进包根命名空间，from app.infra.redis import next_serial 会让人以为那是
redis 自带的命令。

分布式锁不在这里，用 redis-py 自带的 `client.lock(...)`：它的加锁走 SET NX PX、解锁走
校验 token 的 Lua，都经过 execute_command，前缀自动生效。它没有 Redisson 那种自动续期，
timeout 要选得比临界区长。

包名和第三方库 `redis` 同名不会打架：Python 3 默认绝对导入，包内的
`from redis.asyncio import Redis` 拿到的仍然是 redis-py。
"""

from app.infra.redis.client import (
    PrefixedPipeline,
    PrefixedPubSub,
    PrefixedRedis,
    close_redis_client,
    get_redis_client,
    set_redis_client,
)
from app.infra.redis.keyspec import KEY_SPEC, UnmappedCommandError

__all__ = [
    "KEY_SPEC",
    "PrefixedPipeline",
    "PrefixedPubSub",
    "PrefixedRedis",
    "UnmappedCommandError",
    "close_redis_client",
    "get_redis_client",
    "set_redis_client",
]
