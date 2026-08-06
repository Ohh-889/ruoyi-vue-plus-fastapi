"""按字典类型缓存字典数据。

前端每开一个页面就要按类型取几次字典，这是本模块最热的读。缓存的口径和 RuoYi 的
`CacheNames.SYS_DICT` 一致：key 是字典类型，值是那个类型下的全部数据。

**查不到的类型也缓存成空列表。** 不缓存的话，前端页面上一个写错的类型名会让每次渲染都打一次
库，而那条查询永远不会命中——这是缓存穿透最常见的来源。所以 `get` 分得清"没缓存过"（None）
和"缓存过，是空的"（`[]`）。

key 不带 `global:` 前缀，所以多租户部署下自动按租户隔离：各租户的字典内容不一样，共用一个 key
会让 A 租户看到 B 租户配的选项。

存的是一层普通的 dict，字典数据长什么样由 `service.py` 说了算——它才是知道该回哪些字段的人。
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from app.infra.redis import PrefixedRedis
from app.modules.dict.constants import CACHE_NAMESPACE, CACHE_TTL


class DictCache:
    def __init__(self, redis: PrefixedRedis, *, ttl: timedelta = CACHE_TTL) -> None:
        self._redis = redis
        self._ttl = ttl

    async def get(self, dict_type: str) -> list[dict[str, Any]] | None:
        """读一个类型的缓存。没缓存过返回 None，缓存过但那个类型下没有数据返回空列表。"""
        payload = await self._redis.get_json(self._key(dict_type))
        if payload is None:
            return None
        if not isinstance(payload, list):
            # 存进去的一定是列表，不是就说明这个 key 被别的代码写过。清掉重建，别让读的人去猜。
            await self.evict(dict_type)
            return None
        return payload

    async def put(self, dict_type: str, rows: list[dict[str, Any]]) -> None:
        await self._redis.set_json(self._key(dict_type), rows, ex=self._ttl)

    async def evict(self, *dict_types: str) -> None:
        """让几个类型的缓存立刻失效。类型改名时新旧两个 key 都要删。"""
        keys = [self._key(dict_type) for dict_type in dict_types]
        if keys:
            await self._redis.delete(*keys)

    async def clear(self) -> int:
        """清掉本租户的全部字典缓存，对应 RuoYi 的 `/refreshCache`。

        走 SCAN 逐批删（`delete_by_pattern`），不用 KEYS：字典 key 不多，但这个接口是人手点的，
        没理由为它在生产库上阻塞一次全量扫描。
        """
        return await self._redis.delete_by_pattern(f"{CACHE_NAMESPACE}:*")

    def _key(self, dict_type: str) -> str:
        return f"{CACHE_NAMESPACE}:{dict_type}"
