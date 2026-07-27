"""Redis 设施：客户端本身，以及建在它上面的能力。

    client.py    前缀改写机制 + JSON 存取 + 批量删 + 全局单例
    keyspec.py   每个命令的 key 长在第几个参数上（用到新命令来这里补）
    codec.py     哪些类型可以进 JSON 缓存
    sequence.py  业务单号发号器

按**改动理由**分文件，不是按"一个类一个文件"：`keyspec.py` 和 `codec.py` 是两张会独立
生长的策略表，改它们不需要看懂客户端；而 client.py 里的三个类是同一个机制，拆开只会
让一件事散在三处。

包根只导出**客户端**，`from app.infra.redis import PrefixedRedis` 拿到的永远是连接那一层。
建在 redis 之上的能力各自成模块、各自 import：

    from app.infra.redis import get_redis_client        # 客户端
    from app.infra.redis.sequence import next_serial    # 业务单号发号器

发号器不并进包根命名空间，是因为它是一个**能力**而不是客户端的一部分——
`from app.infra.redis import next_serial` 会让人以为那是 redis 自带的命令。

包名和第三方库 `redis` 同名不会打架：Python 3 默认绝对导入，包内的
`from redis.asyncio import Redis` 拿到的仍然是 redis-py。
"""

from app.infra.redis.client import (
    PrefixedPipeline,
    PrefixedRedis,
    close_redis_client,
    get_redis_client,
    set_redis_client,
)
from app.infra.redis.keyspec import KEY_SPEC, UnmappedCommandError

__all__ = [
    "KEY_SPEC",
    "PrefixedPipeline",
    "PrefixedRedis",
    "UnmappedCommandError",
    "close_redis_client",
    "get_redis_client",
    "set_redis_client",
]
