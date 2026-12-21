"""按键名缓存参数值。

口径和 RuoYi 的 `CacheNames.SYS_CONFIG` 一致：key 是参数键名，值是那个参数的键值。代码里按
键名读参数（初始密码、各种开关）是热路径，每次查库不划算。

没配过的键名也缓存成空串。不缓存的话，代码里一个写错的键名会让每次调用都打一次库，而那条
查询永远不会命中——这是缓存穿透最常见的来源。所以 `get` 分得清"没缓存过"（None）和"缓存过，
是空的"（`""`）。

key 不带 `global:` 前缀，所以多租户部署下自动按租户隔离：各租户可以给同一个键名配不同的值，
共用一个 key 会让 A 租户读到 B 租户配的值。
"""

from __future__ import annotations

from datetime import timedelta

from app.infra.redis import PrefixedRedis
from app.modules.config.constants import CACHE_NAMESPACE, CACHE_TTL, INIT_PASSWORD_KEY


class ConfigCache:
    def __init__(self, redis: PrefixedRedis, *, ttl: timedelta = CACHE_TTL) -> None:
        self._redis = redis
        self._ttl = ttl

    async def get(self, config_key: str) -> str | None:
        """读一个键名的缓存。没缓存过返回 None，缓存过但库里没这个参数返回空串。"""
        payload = await self._redis.get_json(self._key(config_key))
        if payload is None:
            return None
        if not isinstance(payload, str):
            # 存进去的一定是字符串，不是就说明这个 key 被别的代码写过。清掉重建，别让读的人去猜。
            await self.evict(config_key)
            return None
        return payload

    async def put(self, config_key: str, config_value: str) -> None:
        await self._redis.set_json(self._key(config_key), config_value, ex=self._ttl)

    async def evict(self, *config_keys: str) -> None:
        """让几个键名的缓存立刻失效。参数改键名时新旧两个 key 都要删。"""
        keys = [self._key(config_key) for config_key in config_keys]
        if keys:
            await self._redis.delete(*keys)

    async def clear(self) -> int:
        """清掉本租户的全部参数缓存，对应 RuoYi 的 `/refreshCache`。

        走 SCAN 逐批删（`delete_by_pattern`），不用 KEYS：参数不多，但这个接口是人手点的，
        没理由为它在生产库上阻塞一次全量扫描。
        """
        return await self._redis.delete_by_pattern(f"{CACHE_NAMESPACE}:*")

    def _key(self, config_key: str) -> str:
        # 清除预置密码的迁移只操作数据库，旧进程留下的值还能在 Redis 里存活 12 小时。
        if config_key == INIT_PASSWORD_KEY:
            return f"{CACHE_NAMESPACE}:v2:{config_key}"
        return f"{CACHE_NAMESPACE}:{config_key}"
