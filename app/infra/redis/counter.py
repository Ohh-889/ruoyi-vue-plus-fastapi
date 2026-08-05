"""带过期时间的原子计数器，限额、发号、失败锁定都建在它上面。

自增和设置过期必须在一条命令里做完。分两条发出去的话，进程在中间挂掉、或者 PEXPIRE 那次
抖动失败，就会留下一个永不过期的计数器：那个 key 上的限额和锁定再也不会自己解除，只能人工
进 redis 删。

TTL 有两种语义，选哪种取决于计数器在计什么：

- 默认只在计数器创建时设置。适合"本周期内的第几个"这类计数——计数器一定活到周期结束，
  与期间有没有流量无关。
- `renew=True` 每次自增都往后推。适合"最后一次动作之后安静满 N 分钟才解除"这类计数，
  比如登录失败锁定：不续期的话，攻击者卡着窗口边缘就能一直试下去。

两种都带 PTTL < 0 这一档兜底：有人手工建过同名 key 时它没有 TTL，不补上就会永远漏在那里。
"""

from __future__ import annotations

from datetime import timedelta

from app.infra.redis.client import PrefixedRedis, get_redis_client

# 用 EVAL 而不是 EVALSHA：脚本两百来字节，计数也不是热点路径，为省这点带宽引一层脚本缓存
# 不划算。真成瓶颈了再换 register_script。
_INCR_WITH_TTL = """
local ttl = tonumber(ARGV[1])
local renew = ARGV[2] == '1'
local value = redis.call('INCR', KEYS[1])
if ttl > 0 and (renew or value == 1 or redis.call('PTTL', KEYS[1]) < 0) then
    redis.call('PEXPIRE', KEYS[1], ttl)
end
return value
"""


async def incr_with_ttl(
    key: str,
    *,
    ttl: timedelta | None,
    renew: bool = False,
    client: PrefixedRedis | None = None,
) -> int:
    """把 key 上的计数器加一并返回，从 1 开始。

    ttl 传 None 表示不设过期，那样 key 会一直留在 redis 里，请自己想清楚谁来清理。
    renew 决定后续自增要不要把过期时间往后推，两种语义的适用场景见模块说明。

    key 由调用方给全，包括它自己的命名空间——这里不替谁拼前缀，免得两个用途的计数器
    因为共用一个命名空间而互相干扰。全局前缀仍然由客户端统一加。
    """
    if not key:
        raise ValueError("key 不能为空，空 key 会让所有调用方共用同一个计数器")

    redis = client or get_redis_client()
    ttl_ms = int(ttl.total_seconds() * 1000) if ttl is not None else -1
    value = await redis.eval(_INCR_WITH_TTL, 1, key, ttl_ms, "1" if renew else "0")
    return int(value)
